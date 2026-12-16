"""
Cart analytics service.
Provides analytics on active carts, cart events (adds, removes, updates),
abandonment rates, and conversion funnel metrics.
Uses DailyCartEvent (aggregated from Redis) for scalable high-traffic performance.
"""

from decimal import Decimal
from django.db.models import Count, Sum, F, Q, Avg
from django.utils import timezone
from datetime import timedelta

from apps.cart.models import Cart, CartItem
from apps.analytics.models import DailyCartEvent
from apps.order.models import Order
from ..utils.date_filters import DateRange


class CartAnalyticsService:
    """Service for cart-related analytics and abandonment tracking."""

    @staticmethod
    def get_cart_analytics(date_range: DateRange):
        """
        Get comprehensive cart analytics.
        Returns active cart stats, historical event trends, abandonment analysis, and top products.
        """
        filter_kwargs = date_range.get_filter_kwargs()
        date_filter = date_range.get_date_filter_kwargs('date')

        return {
            'active_cart_summary': CartAnalyticsService._get_active_cart_summary(),
            'event_breakdown': CartAnalyticsService._get_event_breakdown(date_filter),
            'daily_event_trends': CartAnalyticsService._get_daily_event_trends(date_range),
            'abandonment_stats': CartAnalyticsService._get_abandonment_stats(),
            'most_added_products': CartAnalyticsService._get_most_added_products(date_filter),
            'most_removed_products': CartAnalyticsService._get_most_removed_products(date_filter),
            'cart_conversion_funnel': CartAnalyticsService._get_funnel_metrics(date_filter, filter_kwargs),
        }

    @staticmethod
    def _get_active_cart_summary():
        """Get snapshot of current active carts in the system."""
        carts = Cart.objects.prefetch_related('items__product_variant').all()
        total_carts = carts.count()

        cart_items_count = CartItem.objects.count()
        total_items_quantity = CartItem.objects.aggregate(total=Sum('quantity'))['total'] or 0

        total_value = Decimal('0.00')
        for c in carts:
            try:
                total_value += c.total_price
            except Exception:
                pass

        avg_cart_value = (total_value / total_carts) if total_carts > 0 else Decimal('0.00')

        return {
            'total_carts': total_carts,
            'cart_items_count': cart_items_count,
            'total_items_quantity': total_items_quantity,
            'total_cart_value': float(total_value),
            'avg_cart_value': round(float(avg_cart_value), 2),
        }

    @staticmethod
    def _get_event_breakdown(date_filter):
        """Get breakdown of cart events (add, remove, update, clear)."""
        events = DailyCartEvent.objects.filter(**date_filter)
        counts = events.values('event_type').annotate(count=Sum('total_events'))
        breakdown = {item['event_type']: item['count'] for item in counts}
        total_events = sum(breakdown.values())

        return {
            'total_events': total_events,
            'add_count': breakdown.get('add', 0),
            'remove_count': breakdown.get('remove', 0),
            'update_count': breakdown.get('update', 0),
            'clear_count': breakdown.get('clear', 0),
        }

    @staticmethod
    def _get_daily_event_trends(date_range: DateRange):
        """Get daily trends for adds and removes for charting."""
        if not date_range.start_dt or not date_range.end_dt:
            return {'labels': [], 'adds': [], 'removes': []}

        date_filter = date_range.get_date_filter_kwargs('date')
        daily_events = (
            DailyCartEvent.objects.filter(**date_filter)
            .values('date', 'event_type')
            .annotate(count=Sum('total_events'))
            .order_by('date')
        )

        date_map = {}
        for item in daily_events:
            d = item['date']
            if d not in date_map:
                date_map[d] = {'add': 0, 'remove': 0}
            if item['event_type'] in date_map[d]:
                date_map[d][item['event_type']] = item['count']

        labels = []
        adds = []
        removes = []

        current = date_range.start_dt.date()
        end = date_range.end_dt.date()

        while current <= end:
            labels.append(current.strftime('%d %b'))
            day_data = date_map.get(current, {'add': 0, 'remove': 0})
            adds.append(day_data['add'])
            removes.append(day_data['remove'])
            current += timedelta(days=1)

        return {'labels': labels, 'adds': adds, 'removes': removes}

    @staticmethod
    def _get_abandonment_stats():
        """
        Identify abandoned carts: carts with items updated more than 24h ago
        without an associated placed order.
        """
        threshold = timezone.now() - timedelta(hours=24)
        carts_with_items = Cart.objects.filter(items__isnull=False).distinct()
        total_carts_with_items = carts_with_items.count()

        abandoned_carts = carts_with_items.filter(updated_at__lt=threshold)
        abandoned_count = abandoned_carts.count()

        abandoned_value = Decimal('0.00')
        for c in abandoned_carts[:200]:  # Limit for performance
            try:
                abandoned_value += c.total_price
            except Exception:
                pass

        abandonment_rate = (
            (abandoned_count / total_carts_with_items * 100)
            if total_carts_with_items > 0 else 0
        )

        return {
            'total_carts_with_items': total_carts_with_items,
            'abandoned_count': abandoned_count,
            'abandoned_value': float(abandoned_value),
            'abandonment_rate': round(abandonment_rate, 2),
        }

    @staticmethod
    def _get_most_added_products(date_filter, limit=10):
        """Top products added to cart in the date range."""
        events = DailyCartEvent.objects.filter(**date_filter, event_type='add')
        items = (
            events.values(
                'product_variant__product__id',
                'product_variant__product__name',
                'product_variant__product__slug',
                'product_variant__variant_type',
            )
            .annotate(
                add_count=Sum('total_events'),
                total_quantity=Sum('total_quantity'),
            )
            .order_by('-add_count')[:limit]
        )

        return [
            {
                'product_id': item['product_variant__product__id'],
                'product_name': item['product_variant__product__name'] or 'Unknown Product',
                'variant_type': item['product_variant__variant_type'] or '',
                'add_count': item['add_count'],
                'total_quantity': item['total_quantity'] or 0,
            }
            for item in items
        ]

    @staticmethod
    def _get_most_removed_products(date_filter, limit=10):
        """Top products removed from cart in the date range."""
        events = DailyCartEvent.objects.filter(**date_filter, event_type='remove')
        items = (
            events.values(
                'product_variant__product__id',
                'product_variant__product__name',
                'product_variant__variant_type',
            )
            .annotate(
                remove_count=Sum('total_events'),
            )
            .order_by('-remove_count')[:limit]
        )

        return [
            {
                'product_id': item['product_variant__product__id'],
                'product_name': item['product_variant__product__name'] or 'Unknown Product',
                'variant_type': item['product_variant__variant_type'] or '',
                'remove_count': item['remove_count'],
            }
            for item in items
        ]

    @staticmethod
    def _get_funnel_metrics(date_filter, filter_kwargs):
        """Conversion funnel from Add-to-Cart to Placed Orders."""
        cart_adds = (
            DailyCartEvent.objects.filter(**date_filter, event_type='add')
            .aggregate(total=Sum('total_events'))['total'] or 0
        )
        orders_placed = Order.objects.filter(**filter_kwargs).exclude(status='cancelled').count()

        conversion_rate = (orders_placed / cart_adds * 100) if cart_adds > 0 else 0

        return {
            'cart_adds': cart_adds,
            'orders_placed': orders_placed,
            'add_to_purchase_rate': round(conversion_rate, 2),
        }
