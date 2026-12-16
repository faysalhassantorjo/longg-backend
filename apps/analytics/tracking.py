"""
Simple, scalable Redis event tracking for Product Views and Cart Events.
Requests write only to Redis (zero database queries on user traffic).
Celery Beat flushes aggregated daily metrics into PostgreSQL once a day.
"""

import os
import logging
from datetime import datetime, date
import redis
from django.conf import settings
from django.utils import timezone

from apps.products.models import Product
from .models import DailyProductView, DailyCartEvent

logger = logging.getLogger(__name__)

# Redis TTL for temporary tracking keys (3 days)
REDIS_KEY_TTL = 60 * 60 * 24 * 3


_redis_client = None


def get_redis_client():
    """Return a shared Redis client for tracking (connection-pooled)."""
    global _redis_client
    if not getattr(settings, "USE_REDIS", False):
        return None
    if _redis_client is not None:
        return _redis_client
    try:
        _redis_client = redis.Redis(
            host=os.getenv('REDIS_HOST', 'redis'),
            port=int(os.getenv('REDIS_PORT', 6379)),
            db=int(os.getenv('REDIS_ANALYTICS_DB', 2)),
            decode_responses=True,
            socket_connect_timeout=2
        )
        return _redis_client
    except Exception as e:
        logger.warning(f"Redis connection error: {e}")
        return None


def get_visitor_id(request):
    """Simple visitor identifier: User ID > Session Key > IP."""
    if not request:
        return 'anon'
    if getattr(request, 'user', None) and request.user.is_authenticated:
        return f"u:{request.user.id}"
    if hasattr(request, 'session') and request.session.session_key:
        return f"s:{request.session.session_key}"
    return f"ip:{request.META.get('REMOTE_ADDR', '127.0.0.1')}"


def track_product_view(request, slug):
    """
    Record a product view in Redis using the product slug.
    Zero database queries to easily handle high traffic.
    """
    try:
        r = get_redis_client()
        if not r:
            return

        slug_str = slug.slug if hasattr(slug, 'slug') else str(slug)
        today = timezone.now().date().isoformat()
        visitor_id = get_visitor_id(request)

        # 1. Unique visitor set
        unique_key = f"pv:unique:{slug_str}:{today}"
        r.sadd(unique_key, visitor_id)
        r.expire(unique_key, REDIS_KEY_TTL)

        # 2. Total views counter
        total_key = f"pv:total:{slug_str}:{today}"
        r.incr(total_key)
        r.expire(total_key, REDIS_KEY_TTL)

        # 3. Active slugs for today and dates set
        slugs_key = f"pv:slugs:{today}"
        r.sadd(slugs_key, slug_str)
        r.expire(slugs_key, REDIS_KEY_TTL)
        r.sadd("pv:dates", today)

    except Exception as e:
        logger.warning(f"Error tracking product view: {e}")


def track_cart_event(request, cart, event_type, product_variant=None, quantity=1):
    """
    Record a cart event in Redis.
    Zero database queries.
    """
    try:
        r = get_redis_client()
        if not r:
            return

        today = timezone.now().date().isoformat()
        variant_id = getattr(product_variant, 'id', product_variant) or 0
        visitor_id = get_visitor_id(request)
        qty = max(1, int(quantity or 1))

        # 1. Unique visitor set
        unique_key = f"cart:unique:{event_type}:{variant_id}:{today}"
        r.sadd(unique_key, visitor_id)
        r.expire(unique_key, REDIS_KEY_TTL)

        # 2. Total events counter
        total_key = f"cart:total:{event_type}:{variant_id}:{today}"
        r.incr(total_key)
        r.expire(total_key, REDIS_KEY_TTL)

        # 3. Total quantity counter
        qty_key = f"cart:qty:{event_type}:{variant_id}:{today}"
        r.incrby(qty_key, qty)
        r.expire(qty_key, REDIS_KEY_TTL)

        # 4. Active items for today and dates set
        items_key = f"cart:items:{today}"
        r.sadd(items_key, f"{event_type}:{variant_id}")
        r.expire(items_key, REDIS_KEY_TTL)
        r.sadd("cart:dates", today)

    except Exception as e:
        logger.warning(f"Error tracking cart event: {e}")


def sync_analytics_from_redis(target_date=None):
    """
    Sync Redis buffered analytics into PostgreSQL DailyProductView and DailyCartEvent tables.
    Runs via Celery Beat once a day (or on-demand).
    """
    r = get_redis_client()
    if not r:
        return {'product_views': 0, 'cart_events': 0}

    # Determine dates to sync
    if target_date:
        dates = [target_date.strftime('%Y-%m-%d') if isinstance(target_date, (datetime, date)) else str(target_date)]
    else:
        pv_dates = r.smembers("pv:dates") or set()
        cart_dates = r.smembers("cart:dates") or set()
        dates = sorted(list(pv_dates.union(cart_dates)))

    pv_synced = 0
    cart_synced = 0

    for d_str in dates:
        try:
            parsed_date = datetime.strptime(d_str, '%Y-%m-%d').date()
        except ValueError:
            continue

        # 1. Sync Product Views by slug
        slugs = r.smembers(f"pv:slugs:{d_str}") or set()
        for slug_str in slugs:
            try:
                product = Product.objects.filter(slug=slug_str).first()
                if not product and slug_str.isdigit():
                    product = Product.objects.filter(id=int(slug_str)).first()

                if not product:
                    continue

                total_views = int(r.get(f"pv:total:{slug_str}:{d_str}") or 0)
                unique_visitors = int(r.scard(f"pv:unique:{slug_str}:{d_str}") or 0)
                if total_views == 0 and unique_visitors > 0:
                    total_views = unique_visitors

                DailyProductView.objects.update_or_create(
                    product=product,
                    date=parsed_date,
                    defaults={
                        'total_views': total_views,
                        'unique_visitors': unique_visitors,
                    }
                )
                pv_synced += 1
            except Exception as e:
                logger.error(f"Error syncing product view for {slug_str}: {e}")

        # 2. Sync Cart Events
        cart_items = r.smembers(f"cart:items:{d_str}") or set()
        for item_key in cart_items:
            try:
                if ":" not in item_key:
                    continue
                event_type, vid_str = item_key.split(":", 1)
                vid = int(vid_str) if vid_str and vid_str != '0' else None

                total_events = int(r.get(f"cart:total:{event_type}:{vid_str}:{d_str}") or 0)
                unique_visitors = int(r.scard(f"cart:unique:{event_type}:{vid_str}:{d_str}") or 0)
                total_qty = int(r.get(f"cart:qty:{event_type}:{vid_str}:{d_str}") or 0)

                DailyCartEvent.objects.update_or_create(
                    product_variant_id=vid,
                    event_type=event_type,
                    date=parsed_date,
                    defaults={
                        'total_events': total_events,
                        'unique_visitors': unique_visitors,
                        'total_quantity': total_qty,
                    }
                )
                cart_synced += 1
            except Exception as e:
                logger.error(f"Error syncing cart event for {item_key}: {e}")

    logger.info(f"Analytics synced: {pv_synced} product views, {cart_synced} cart events across {len(dates)} dates.")
    return {'product_views': pv_synced, 'cart_events': cart_synced}
