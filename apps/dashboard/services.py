"""
Dashboard Services Module
Contains all business logic for dashboard and analytics.
Separated from views for better code organization and testability.
"""

import os
import calendar
import json
import logging
from datetime import timedelta, datetime
from decimal import Decimal

import redis
from dateutil.relativedelta import relativedelta
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.core.paginator import Paginator

from apps.order.models import Order
from apps.products.models import ProductVariant, Product
from apps.cart.models import Cart
from django.contrib.auth import get_user_model

User = get_user_model()
logger = logging.getLogger(__name__)

# --- Configuration Constants ---
TOP_PRODUCTS_CACHE_KEY = "top_selling_products"
TOP_PRODUCTS_CACHE_TTL = 60 * 15  # 15 minutes
DASHBOARD_STATS_CACHE_KEY = "dashboard_stats_summary"
DASHBOARD_STATS_CACHE_TTL = 60 * 5  # 5 minutes
LAST_7_DAYS_CACHE_KEY = "dashboard_last_7_days"
LAST_7_DAYS_CACHE_TTL = 60 * 5  # 5 minutes
ANALYTICS_CACHE_TTL = 60 * 5  # 5 minutes
REVENUE_STATUSES = ["confirmed", "processing", "delivered"]

# Initialize Redis client with connection pooling (only when Redis is enabled)
USE_REDIS = os.getenv("USE_REDIS", "").lower() in ("true", "1", "yes")
if USE_REDIS:
    try:
        redis_pool = redis.ConnectionPool(
            host=os.getenv("REDIS_HOST", "redis"),
            port=int(os.getenv("REDIS_PORT", 6379)),
            db=int(os.getenv("REDIS_CACHE_DB", 3)),
            socket_connect_timeout=2,
            socket_timeout=2,
            max_connections=20,
            decode_responses=True
        )
        redis_client = redis.Redis(connection_pool=redis_pool)
    except Exception as e:
        logger.warning(f"Redis connection failed: {e}")
        redis_client = None
else:
    redis_client = None


def invalidate_dashboard_cache():
    """
    Invalidate dashboard cached metrics and analytics when orders change.
    """
    if redis_client is None:
        return
    try:
        keys = [
            TOP_PRODUCTS_CACHE_KEY,
            DASHBOARD_STATS_CACHE_KEY,
            LAST_7_DAYS_CACHE_KEY,
        ]
        for key in keys:
            redis_client.delete(key)
        for key in redis_client.scan_iter("analytics_*"):
            redis_client.delete(key)
    except Exception as e:
        logger.warning(f"Error invalidating dashboard cache: {e}")


class RevenueService:
    """Service for revenue-related calculations."""

    @staticmethod
    def calculate_revenue(order_qs):
        """
        Calculate total revenue from order queryset.
        Returns Decimal sum of total_payable_amount for revenue-generating orders.
        """
        result = order_qs.filter(status__in=REVENUE_STATUSES).aggregate(
            total_revenue=Sum("total_payable_amount")
        )
        return result["total_revenue"] or Decimal("0.00")


class DateRangeService:
    """Service for date range filtering and calculations."""

    @staticmethod
    def get_orders_by_date_range(date_range, start_date=None, end_date=None):
        """
        Filter orders based on date range parameters.
        Returns tuple of (orders_queryset, display_value).
        """
        now = timezone.now()

        if start_date and end_date:
            try:
                start_date_parsed = datetime.strptime(start_date, "%Y-%m-%d").date()
                end_date_parsed = datetime.strptime(end_date, "%Y-%m-%d").date()
                orders = Order.objects.filter(
                    created_at__date__range=[start_date_parsed, end_date_parsed]
                )
                display_value = f"{start_date_parsed.strftime('%d %b %Y')} – {end_date_parsed.strftime('%d %b %Y')}"
            except ValueError:
                orders = Order.objects.none()
                display_value = "Invalid date range"

        elif date_range == "today":
            orders = Order.objects.filter(created_at__date=now.date())
            display_value = now.date().strftime("%d %b %Y")

        elif date_range == "this_week":
            start_week = (now - timedelta(days=now.weekday())).date()
            end_week = start_week + timedelta(days=6)
            orders = Order.objects.filter(created_at__date__range=[start_week, end_week])
            display_value = f"{start_week.strftime('%d %b')} – {end_week.strftime('%d %b %Y')}"

        elif date_range == "prev_week":
            start_week = (now - timedelta(days=now.weekday())).date()
            prev_start = start_week - timedelta(days=7)
            prev_end = start_week - timedelta(days=1)
            orders = Order.objects.filter(created_at__date__range=[prev_start, prev_end])
            display_value = f"{prev_start.strftime('%d %b')} – {prev_end.strftime('%d %b %Y')}"

        elif date_range == "this_month":
            start_of_month = now.date().replace(day=1)
            orders = Order.objects.filter(
                created_at__date__gte=start_of_month,
                created_at__date__lte=now.date()
            )
            display_value = now.strftime("%B %Y")

        elif date_range == "prev_month":
            prev_month_date = now - relativedelta(months=1)
            start_of_prev_month = prev_month_date.date().replace(day=1)
            _, last_day = calendar.monthrange(prev_month_date.year, prev_month_date.month)
            end_of_prev_month = prev_month_date.date().replace(day=last_day)
            orders = Order.objects.filter(
                created_at__date__range=[start_of_prev_month, end_of_prev_month]
            )
            display_value = prev_month_date.strftime("%B %Y")

        elif date_range == "this_year":
            start_of_year = now.date().replace(month=1, day=1)
            orders = Order.objects.filter(
                created_at__date__gte=start_of_year,
                created_at__date__lte=now.date()
            )
            display_value = str(now.year)

        else:
            orders = Order.objects.all()
            display_value = "All Time"

        return orders, display_value

    @staticmethod
    def get_last_7_days_data():
        """
        Get sales and cancelled data for the last 7 days with Redis caching.
        Returns dict with chart labels, sales data, and cancelled data.
        """
        if redis_client is not None:
            try:
                cached_data = redis_client.get(LAST_7_DAYS_CACHE_KEY)
                if cached_data is not None:
                    return json.loads(cached_data)
            except Exception as e:
                logger.warning(f"Redis unavailable for get_last_7_days_data: {e}")

        today = timezone.now().date()
        start_date = today - timedelta(days=6)

        sales_qs = (
            Order.objects.filter(
                created_at__date__range=(start_date, today)
            )
            .annotate(day=TruncDate('created_at'))
            .values('day')
            .annotate(
                sales=Sum(
                    'total_amount',
                    filter=Q(status__in=['delivered', 'confirmed']),
                ),
                cancelled_amount=Sum(
                    'total_payable_amount',
                    filter=Q(status='cancelled'),
                ),
            )
            .order_by('day')
        )

        data_by_date = {item['day']: item for item in sales_qs}

        chart_labels = []
        sales_data = []
        cancelled_data = []

        for i in range(7):
            day = start_date + timedelta(days=i)
            item = data_by_date.get(day, {})

            chart_labels.append(day.strftime('%d %b'))
            sales_data.append(float(item.get('sales') or 0))
            cancelled_data.append(float(item.get('cancelled_amount') or 0))

        result = {
            'chart_labels': chart_labels,
            'sales_data': sales_data,
            'cancelled_data': cancelled_data,
        }

        if redis_client is not None:
            try:
                redis_client.setex(
                    LAST_7_DAYS_CACHE_KEY,
                    LAST_7_DAYS_CACHE_TTL,
                    json.dumps(result)
                )
            except Exception as e:
                logger.warning(f"Failed to cache get_last_7_days_data: {e}")

        return result


class ProductService:
    """Service for product-related analytics."""

    @staticmethod
    def get_top_selling_products():
        """
        Get top selling product variants with Redis caching.
        Returns dict with popular_variants list.
        """
        if redis_client is not None:
            try:
                cached_data = redis_client.get(TOP_PRODUCTS_CACHE_KEY)
                if cached_data is not None:
                    return {"popular_variants": json.loads(cached_data)}
            except Exception as e:
                logger.warning(f"Redis unavailable for top_selling_products: {e}")

        popular_variants = (
            ProductVariant.objects
            .select_related("product", "product__category")
            .annotate(
                total_sold=Sum(
                    "orderitem__quantity",
                    filter=Q(orderitem__order__status__in=REVENUE_STATUSES),
                )
            )
            .filter(total_sold__gt=0)
            .order_by("-total_sold")[:10]
        )

        serialized_data = []
        for variant in popular_variants:
            serialized_data.append({
                "id": variant.id,
                "product": {
                    "id": variant.product.id,
                    "name": variant.product.name,
                    "category": variant.product.category.name if variant.product.category else "Uncategorized",
                    "thumbnailURL": variant.product.thumbnailURL,
                    "in_stock": variant.product.in_stock,
                },
                "base_price": float(variant.base_price),
                "total_sold": variant.total_sold or 0,
            })

        # Fallback: show recent active variants if no sales data
        if not serialized_data:
            fallback_variants = (
                ProductVariant.objects
                .select_related("product", "product__category")
                .filter(product__is_active=True)
                .order_by("-created_at")[:5]
            )
            for variant in fallback_variants:
                serialized_data.append({
                    "id": variant.id,
                    "product": {
                        "id": variant.product.id,
                        "name": variant.product.name,
                        "category": variant.product.category.name if variant.product.category else "Uncategorized",
                        "thumbnailURL": variant.product.thumbnailURL,
                        "in_stock": variant.product.in_stock,
                    },
                    "base_price": float(variant.base_price),
                    "total_sold": 0,
                })

        # Cache the results
        if redis_client is not None and serialized_data:
            try:
                redis_client.setex(
                    TOP_PRODUCTS_CACHE_KEY,
                    TOP_PRODUCTS_CACHE_TTL,
                    json.dumps(serialized_data)
                )
            except Exception as e:
                logger.warning(f"Failed to cache top_selling_products: {e}")

        return {"popular_variants": serialized_data}


class DashboardStatsService:
    """Service for dashboard statistics."""

    @staticmethod
    def get_dashboard_stats():
        """
        Get comprehensive dashboard statistics with Redis caching.
        Returns dict with all dashboard metrics.
        """
        stats_data = None
        if redis_client is not None:
            try:
                cached_stats = redis_client.get(DASHBOARD_STATS_CACHE_KEY)
                if cached_stats is not None:
                    stats_data = json.loads(cached_stats)
            except Exception as e:
                logger.warning(f"Redis unavailable for dashboard_stats: {e}")

        if stats_data is None:
            now = timezone.now()
            today = now.date()
            yesterday = today - timedelta(days=1)
            last_week_start = today - timedelta(days=7)
            last_week_end = today - timedelta(days=1)

            # Combined Order aggregate query
            order_stats = Order.objects.aggregate(
                todays_orders_count=Count('id', filter=Q(created_at__date=today)),
                todays_revenue=Sum('total_payable_amount', filter=Q(
                    created_at__date=today,
                    status__in=REVENUE_STATUSES
                )),
                pending_count=Count('id', filter=Q(status="pending")),
                yesterday_revenue=Sum('total_payable_amount', filter=Q(
                    created_at__date=yesterday,
                    status__in=REVENUE_STATUSES
                )),
                last_week_revenue=Sum('total_payable_amount', filter=Q(
                    created_at__date__range=[last_week_start, last_week_end],
                    status__in=REVENUE_STATUSES
                ))
            )

            revenue = order_stats['todays_revenue'] or Decimal('0.00')
            yesterday_revenue = order_stats['yesterday_revenue'] or Decimal('0.00')
            last_week_revenue = order_stats['last_week_revenue'] or Decimal('0.00')
            total_orders = order_stats['todays_orders_count'] or 0
            pending_count = order_stats['pending_count'] or 0

            logger.info(f"Today's revenue: {revenue}, orders: {total_orders}")

            # User statistics
            user_stats = User.objects.aggregate(
                total_customers=Count('id', filter=Q(is_staff=False))
            )

            # Product statistics
            product_stats = Product.objects.aggregate(
                active_products=Count('id', filter=Q(is_active=True)),
                out_of_stock_products=Count('id', filter=Q(in_stock=False, is_active=True)),
                featured_products=Count('id', filter=Q(is_featured=True, is_active=True)),
                discounted_products=Count('id', filter=Q(
                    is_active=True,
                    discount__isnull=False,
                    discount__start__lte=today,
                    discount__end__gte=today
                ))
            )

            # Calculate revenue growth
            revenue_growth = 0
            if yesterday_revenue > 0:
                revenue_growth = float(((revenue - yesterday_revenue) / yesterday_revenue) * 100)

            stats_data = {
                "total_orders": total_orders,
                "revenue": float(revenue),
                "pending_count": pending_count,
                "total_customers": user_stats['total_customers'],
                "active_products": product_stats['active_products'],
                "out_of_stock_products": product_stats['out_of_stock_products'],
                "featured_products": product_stats['featured_products'],
                "discounted_products": product_stats['discounted_products'],
                "last_week_revenue": float(last_week_revenue),
                "yesterday_revenue": float(yesterday_revenue),
                "revenue_growth": revenue_growth,
            }

            if redis_client is not None:
                try:
                    redis_client.setex(
                        DASHBOARD_STATS_CACHE_KEY,
                        DASHBOARD_STATS_CACHE_TTL,
                        json.dumps(stats_data)
                    )
                except Exception as e:
                    logger.warning(f"Failed to cache dashboard_stats: {e}")

        # Recent orders (fetched with optimal relationships)
        recent_orders = (
            Order.objects
            .select_related("shipping_address", "user")
            .prefetch_related("items__product_variant__product")
            .order_by("-created_at")[:10]
        )

        return {
            **stats_data,
            "recent_orders": recent_orders,
        }


class AnalyticsService:
    """Service for analytics page data."""

    @staticmethod
    def get_analytics_data(date_range, start_date=None, end_date=None):
        """
        Get analytics data for the specified date range with Redis caching.
        Returns dict with all analytics metrics.
        """
        cache_key = f"analytics_{date_range}_{start_date}_{end_date}"
        if redis_client is not None:
            try:
                cached_data = redis_client.get(cache_key)
                if cached_data is not None:
                    return json.loads(cached_data)
            except Exception as e:
                logger.warning(f"Redis unavailable for get_analytics_data: {e}")

        orders, data_range_value = DateRangeService.get_orders_by_date_range(
            date_range, start_date, end_date
        )

        revenue = RevenueService.calculate_revenue(orders)

        # Status breakdown
        status_counts = {
            "pending": orders.filter(status="pending").count(),
            "confirmed": orders.filter(status="confirmed").count(),
            "processing": orders.filter(status="processing").count(),
            "delivered": orders.filter(status="delivered").count(),
            "cancelled": orders.filter(status="cancelled").count(),
        }

        status_breakdown = [
            {"label": "Pending", "count": status_counts["pending"], "color": "#c28219"},
            {"label": "Confirmed", "count": status_counts["confirmed"], "color": "#0369a1"},
            {"label": "Processing", "count": status_counts["processing"], "color": "#7e22ce"},
            {"label": "Delivered", "count": status_counts["delivered"], "color": "#2b9e62"},
            {"label": "Cancelled", "count": status_counts["cancelled"], "color": "#d93838"},
        ]

        # Cancelled orders amount
        cancelled_orders_amount = (
            orders.filter(status="cancelled")
            .aggregate(total_revenue=Sum("total_payable_amount"))["total_revenue"]
            or Decimal("0.00")
        )

        # Timeline data
        order_data = (
            orders.filter(status__in=REVENUE_STATUSES)
            .values("created_at__date")
            .annotate(total_orders=Count("id"), total_revenue=Sum("total_payable_amount"))
            .order_by("created_at__date")
        )

        labels = [item["created_at__date"].strftime("%d %b") for item in order_data]
        revenues = [float(item["total_revenue"] or 0) for item in order_data]

        # Find max sales day
        max_sales_day = None
        max_sales_amount = 0
        if order_data:
            for item in order_data:
                if item["total_revenue"] and item["total_revenue"] > max_sales_amount:
                    max_sales_amount = item["total_revenue"]
                    max_sales_day = item["created_at__date"].strftime("%d %b %Y")

        # Default data if no results
        if not labels:
            now = timezone.now()
            labels = [now.strftime("%d %b")]
            revenues = [0.0]

        result = {
            "total_orders": orders.count(),
            "revenue": float(revenue),
            "status_breakdown": status_breakdown,
            "order_status_label": [s["label"] for s in status_breakdown],
            "order_status_count": [s["count"] for s in status_breakdown],
            "order_status_colors": [s["color"] for s in status_breakdown],
            "labels": labels,
            "revenues": revenues,
            "date_range": date_range,
            "data_range_value": data_range_value,
            "cancelled_orders_amount": float(cancelled_orders_amount),
            "pending_count": status_counts["pending"],
            "max_sales_day": max_sales_day,
            "max_sales_amount": float(max_sales_amount),
            "start_date": start_date or "",
            "end_date": end_date or "",
        }

        if redis_client is not None:
            try:
                redis_client.setex(
                    cache_key,
                    ANALYTICS_CACHE_TTL,
                    json.dumps(result)
                )
            except Exception as e:
                logger.warning(f"Failed to cache analytics_data: {e}")

        return result


class SoftDeleteService:
    """Service for soft-deleted objects management."""

    MODEL_MAP = {
        "order": Order,
        "product": Product,
        "cart": Cart,
    }

    @staticmethod
    def get_soft_deleted_objects(model_type, page_number=1, per_page=15):
        """
        Get paginated soft-deleted objects for the specified model type.
        Returns Paginator object.
        """
        model = SoftDeleteService.MODEL_MAP.get(model_type, Order)
        queryset = model.all_objects.dead()
        return Paginator(queryset, per_page).get_page(page_number)

    @staticmethod
    def perform_bulk_action(model_type, selected_ids, action):
        """
        Perform bulk restore or hard delete on soft-deleted objects.
        Returns (success: bool, count: int, message: str).
        """
        model = SoftDeleteService.MODEL_MAP.get(model_type)

        if not model or not selected_ids:
            return False, 0, "No objects selected or invalid model type"

        # Security: only affect soft-deleted objects
        qs = model.all_objects.dead().filter(pk__in=selected_ids)
        count = qs.count()

        if count == 0:
            return False, 0, "Selected objects not found or already active"

        if action == "restore":
            qs.restore()
            return True, count, f"{count} {model_type}(s) restored successfully"
        elif action == "hard_delete":
            qs.hard_delete()
            return True, count, f"{count} {model_type}(s) permanently deleted"
        else:
            return False, 0, "Invalid action"
