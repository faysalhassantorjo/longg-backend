"""
Customer analytics service.
Provides insights into customer acquisition, repeat purchasing behavior,
Customer Lifetime Value (LTV), and geographic distribution.
"""

from decimal import Decimal
from django.db.models import Count, Sum, F, Q, Avg
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.contrib.auth import get_user_model
from datetime import timedelta

from apps.order.models import Order
from apps.user_auth.models import Profile
from ..utils.date_filters import DateRange

User = get_user_model()


class CustomerAnalyticsService:
    """Service for customer behavior and retention analytics."""

    @staticmethod
    def get_customer_analytics(date_range: DateRange):
        """
        Get complete customer metrics for the selected date range.
        """
        filter_kwargs = date_range.get_filter_kwargs()

        return {
            'overview': CustomerAnalyticsService._get_customer_overview(filter_kwargs),
            'registration_trend': CustomerAnalyticsService._get_registration_trend(date_range),
            'repeat_behavior': CustomerAnalyticsService._get_repeat_purchase_metrics(),
            'top_customers': CustomerAnalyticsService._get_top_customers(),
            'location_distribution': CustomerAnalyticsService._get_location_distribution(),
            'order_type_distribution': CustomerAnalyticsService._get_order_type_distribution(filter_kwargs),
        }

    @staticmethod
    def _get_customer_overview(filter_kwargs):
        """High-level customer counts and period acquisitions."""
        total_customers = User.objects.filter(is_staff=False).count()

        reg_start = filter_kwargs.get('created_at__gte')
        reg_end = filter_kwargs.get('created_at__lte')

        reg_query = Q(is_staff=False)
        if reg_start:
            reg_query &= Q(date_joined__gte=reg_start)
        if reg_end:
            reg_query &= Q(date_joined__lte=reg_end)

        new_customers = User.objects.filter(reg_query).count()

        # Customers who placed orders in this period
        orders_in_period = Order.objects.filter(**filter_kwargs).exclude(status='cancelled')
        active_ordering_customers = orders_in_period.filter(user__isnull=False).values('user').distinct().count()

        # Average order value across all orders
        avg_spend = orders_in_period.aggregate(avg=Avg('total_payable_amount'))['avg'] or 0

        return {
            'total_customers': total_customers,
            'new_customers': new_customers,
            'active_ordering_customers': active_ordering_customers,
            'avg_spend_per_order': round(float(avg_spend), 2),
        }

    @staticmethod
    def _get_registration_trend(date_range: DateRange):
        """Daily customer registration trends for charts."""
        if not date_range.start_dt or not date_range.end_dt:
            return {'labels': [], 'data': []}

        registrations = (
            User.objects.filter(
                is_staff=False,
                date_joined__gte=date_range.start_dt,
                date_joined__lte=date_range.end_dt
            )
            .annotate(date=TruncDate('date_joined'))
            .values('date')
            .annotate(count=Count('id'))
            .order_by('date')
        )

        date_map = {item['date']: item['count'] for item in registrations}
        labels = []
        data = []

        current = date_range.start_dt.date()
        end = date_range.end_dt.date()

        while current <= end:
            labels.append(current.strftime('%d %b'))
            data.append(date_map.get(current, 0))
            current += timedelta(days=1)

        return {'labels': labels, 'data': data}

    @staticmethod
    def _get_repeat_purchase_metrics():
        """Customer retention: one-time buyers vs repeat buyers."""
        valid_orders = Order.objects.exclude(status='cancelled').filter(user__isnull=False)

        user_order_counts = (
            valid_orders.values('user')
            .annotate(order_count=Count('id'))
        )

        total_ordering_users = user_order_counts.count()
        repeat_customers = sum(1 for item in user_order_counts if item['order_count'] > 1)
        one_time_customers = total_ordering_users - repeat_customers

        repeat_rate = (repeat_customers / total_ordering_users * 100) if total_ordering_users > 0 else 0

        return {
            'total_ordering_users': total_ordering_users,
            'one_time_customers': one_time_customers,
            'repeat_customers': repeat_customers,
            'repeat_rate': round(repeat_rate, 2),
        }

    @staticmethod
    def _get_top_customers(limit=10):
        """Top customers by total lifetime spend."""
        top_buyers = (
            Order.objects.exclude(status='cancelled')
            .filter(user__isnull=False)
            .values('user__id', 'user__username', 'user__first_name', 'user__last_name', 'user__email', 'user__date_joined')
            .annotate(
                total_orders=Count('id'),
                total_spent=Sum('total_payable_amount'),
                avg_order=Avg('total_payable_amount'),
            )
            .order_by('-total_spent')[:limit]
        )

        results = []
        for b in top_buyers:
            full_name = f"{b['user__first_name']} {b['user__last_name']}".strip() or b['user__username']
            results.append({
                'user_id': b['user__id'],
                'username': b['user__username'],
                'full_name': full_name,
                'email': b['user__email'],
                'total_orders': b['total_orders'],
                'total_spent': float(b['total_spent'] or 0),
                'avg_order': round(float(b['avg_order'] or 0), 2),
                'date_joined': b['user__date_joined'],
            })
        return results

    @staticmethod
    def _get_location_distribution(limit=8):
        """Top cities / locations from user profiles."""
        profiles = (
            Profile.objects.exclude(city__isnull=True)
            .exclude(city__exact='')
            .values('city')
            .annotate(count=Count('id'))
            .order_by('-count')[:limit]
        )

        return [
            {
                'city': p['city'].strip().title(),
                'count': p['count'],
            }
            for p in profiles
        ]

    @staticmethod
    def _get_order_type_distribution(filter_kwargs):
        """Distribution of orders placed by authenticated users vs guests."""
        orders = Order.objects.filter(**filter_kwargs)
        total_orders = orders.count()

        authenticated_count = orders.filter(user__isnull=False).count()
        guest_count = orders.filter(user__isnull=True).count()

        return {
            'total_orders': total_orders,
            'authenticated_count': authenticated_count,
            'guest_count': guest_count,
            'authenticated_percent': round((authenticated_count / total_orders * 100), 2) if total_orders > 0 else 0,
            'guest_percent': round((guest_count / total_orders * 100), 2) if total_orders > 0 else 0,
        }
