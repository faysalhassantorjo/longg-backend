"""
Order analytics service.
Provides detailed order metrics, status distribution, and trends.
"""

from django.db.models import Count, Q, Sum, Avg, Case, When, F
from django.db.models.functions import TruncDate
from django.utils import timezone
from decimal import Decimal

from apps.order.models import Order
from ..utils.date_filters import DateRange


class OrderAnalyticsService:
    """Service for order-related analytics."""

    REVENUE_STATUSES = ['confirmed', 'processing', 'delivered']

    @staticmethod
    def get_order_analytics(date_range: DateRange):
        """
        Get comprehensive order analytics for the date range.
        Returns dict with all order metrics.
        """
        filter_kwargs = date_range.get_filter_kwargs()
        orders = Order.objects.filter(**filter_kwargs)

        return {
            'status_distribution': OrderAnalyticsService._get_status_distribution(orders),
            'daily_trends': OrderAnalyticsService._get_daily_trends(orders, date_range),
            'revenue_trends': OrderAnalyticsService._get_revenue_trends(orders, date_range),
            'status_value_trends': OrderAnalyticsService._get_status_value_trends(orders, date_range),
            'additional_metrics': OrderAnalyticsService._get_additional_metrics(orders),
            'top_products': OrderAnalyticsService._get_top_products(orders),
            'delivery_location_breakdown': OrderAnalyticsService._get_delivery_breakdown(orders),
        }

    @staticmethod
    def _get_status_distribution(orders):
        """Get order status distribution for pie chart."""
        status_counts = orders.values('status').annotate(
            count=Count('id')
        ).order_by('status')

        total = orders.count()

        return [
            {
                'status': item['status'],
                'label': item['status'].capitalize(),
                'count': item['count'],
                'percentage': (item['count'] / total * 100) if total > 0 else 0,
            }
            for item in status_counts
        ]

    @staticmethod
    def _get_daily_trends(orders, date_range):
        """Get daily order count trends."""
        if not date_range.start_dt or not date_range.end_dt:
            return {'labels': [], 'data': []}

        daily_orders = (
            orders
            .annotate(date=TruncDate('created_at'))
            .values('date')
            .annotate(count=Count('id'))
            .order_by('date')
        )

        # Fill missing dates with 0
        date_map = {item['date']: item['count'] for item in daily_orders}
        labels = []
        data = []

        current = date_range.start_dt.date()
        end = date_range.end_dt.date()

        while current <= end:
            labels.append(current.strftime('%d %b'))
            data.append(date_map.get(current, 0))
            current += timezone.timedelta(days=1)

        return {'labels': labels, 'data': data}

    @staticmethod
    def _get_revenue_trends(orders, date_range):
        """Get daily revenue trends."""
        if not date_range.start_dt or not date_range.end_dt:
            return {'labels': [], 'revenue': [], 'delivered_revenue': []}

        daily_revenue = (
            orders
            .annotate(date=TruncDate('created_at'))
            .values('date')
            .annotate(
                total_revenue=Sum('total_payable_amount'),
                delivered_revenue=Sum(
                    'total_payable_amount',
                    filter=Q(status='delivered')
                )
            )
            .order_by('date')
        )

        date_map = {item['date']: item for item in daily_revenue}
        labels = []
        revenue_data = []
        delivered_data = []

        current = date_range.start_dt.date()
        end = date_range.end_dt.date()

        while current <= end:
            item = date_map.get(current, {})
            labels.append(current.strftime('%d %b'))
            revenue_data.append(float(item.get('total_revenue') or 0))
            delivered_data.append(float(item.get('delivered_revenue') or 0))
            current += timezone.timedelta(days=1)

        return {
            'labels': labels,
            'revenue': revenue_data,
            'delivered_revenue': delivered_data,
        }

    @staticmethod
    def _get_status_value_trends(orders, date_range):
        """Get daily order value grouped by current status."""
        if not date_range.start_dt or not date_range.end_dt:
            return {'labels': [], 'datasets': {}}

        daily_status_value = (
            orders
            .annotate(date=TruncDate('created_at'))
            .values('date', 'status')
            .annotate(
                total_value=Sum('total_payable_amount')
            )
            .order_by('date', 'status')
        )

        # Organize by status
        status_map = {}
        for item in daily_status_value:
            status = item['status']
            if status not in status_map:
                status_map[status] = {}
            status_map[status][item['date']] = float(item['total_value'] or 0)

        # Fill dates for each status
        labels = []
        datasets = {}

        current = date_range.start_dt.date()
        end = date_range.end_dt.date()

        while current <= end:
            labels.append(current.strftime('%d %b'))
            current += timezone.timedelta(days=1)

        for status in status_map:
            data = []
            for label_date in [date_range.start_dt.date() + timezone.timedelta(days=i)
                               for i in range(len(labels))]:
                data.append(status_map[status].get(label_date, 0))
            datasets[status] = data

        return {'labels': labels, 'datasets': datasets}

    @staticmethod
    def _get_additional_metrics(orders):
        """Get additional order metrics."""
        total = orders.count()

        if total == 0:
            return {
                'avg_order_value': 0,
                'cancellation_rate': 0,
                'delivery_rate': 0,
                'avg_items_per_order': 0,
            }

        avg_order_value = orders.aggregate(
            avg=Avg('total_payable_amount')
        )['avg'] or 0

        cancelled = orders.filter(status='cancelled').count()
        delivered = orders.filter(status='delivered').count()

        cancellation_rate = (cancelled / total * 100)
        delivery_rate = (delivered / total * 100)

        # Average items per order
        from apps.order.models import OrderItem
        total_items = OrderItem.objects.filter(
            order__in=orders
        ).aggregate(total=Sum('quantity'))['total'] or 0

        avg_items_per_order = (total_items / total) if total > 0 else 0

        return {
            'avg_order_value': float(avg_order_value),
            'cancellation_rate': round(cancellation_rate, 2),
            'delivery_rate': round(delivery_rate, 2),
            'avg_items_per_order': round(avg_items_per_order, 2),
        }

    @staticmethod
    def _get_top_products(orders, limit=10):
        """Get best-selling products by quantity and value."""
        from apps.order.models import OrderItem

        # Exclude cancelled orders
        valid_orders = orders.exclude(status='cancelled')

        # By quantity
        top_by_quantity = (
            OrderItem.objects
            .filter(order__in=valid_orders)
            .values('product_name')
            .annotate(
                total_quantity=Sum('quantity'),
                total_value=Sum(F('quantity') * F('product_price'))
            )
            .order_by('-total_quantity')[:limit]
        )

        # By value
        top_by_value = (
            OrderItem.objects
            .filter(order__in=valid_orders)
            .values('product_name')
            .annotate(
                total_quantity=Sum('quantity'),
                total_value=Sum(F('quantity') * F('product_price'))
            )
            .order_by('-total_value')[:limit]
        )

        return {
            'by_quantity': list(top_by_quantity),
            'by_value': list(top_by_value),
        }

    @staticmethod
    def _get_delivery_breakdown(orders):
        """Get order breakdown by delivery location."""
        from apps.order.models import ShippingAddress

        orders_with_address = orders.filter(
            shipping_address__isnull=False
        ).select_related('shipping_address')

        breakdown = orders_with_address.values(
            'shipping_address__location'
        ).annotate(
            count=Count('id'),
            total_value=Sum('total_payable_amount')
        )

        return list(breakdown)
