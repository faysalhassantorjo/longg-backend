"""
Overview dashboard service.
Aggregates key metrics from all areas for the main dashboard.
"""

from django.db.models import Count, Q, Sum, Avg
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.contrib.auth import get_user_model

from apps.order.models import Order
from apps.products.models import Product, ProductVariant
from apps.cart.models import Cart, CartItem
from apps.analytics.models import DailyProductView, DailyCartEvent
from ..utils.date_filters import DateRange

User = get_user_model()


class OverviewService:
    """Service for overview dashboard KPIs."""

    @staticmethod
    def get_overview_data(date_range: DateRange):
        """
        Get comprehensive overview metrics for the date range.
        Returns dict with all KPIs.
        """
        filter_kwargs = date_range.get_filter_kwargs()
        previous_range = date_range.get_previous_period()

        # Order metrics
        orders = Order.objects.filter(**filter_kwargs)
        order_stats = OverviewService._get_order_stats(orders, previous_range)

        # Product metrics
        product_stats = OverviewService._get_product_stats()

        # Customer metrics
        customer_stats = OverviewService._get_customer_stats(filter_kwargs, previous_range)

        # Cart metrics
        cart_stats = OverviewService._get_cart_stats()

        # Product view metrics
        date_filter = date_range.get_date_filter_kwargs('date')
        view_stats = OverviewService._get_view_stats(date_filter)

        return {
            **order_stats,
            **product_stats,
            **customer_stats,
            **cart_stats,
            **view_stats,
            'date_range_display': date_range.get_display_value(),
        }

    @staticmethod
    def _get_order_stats(orders, previous_range):
        """Calculate order-related statistics."""
        total_orders = orders.count()
        total_value = orders.aggregate(
            total=Sum('total_payable_amount')
        )['total'] or 0

        # Status counts
        status_counts = orders.values('status').annotate(
            count=Count('id')
        ).order_by('status')

        status_breakdown = {item['status']: item['count'] for item in status_counts}

        # Delivered value
        delivered_value = orders.filter(status='delivered').aggregate(
            total=Sum('total_payable_amount')
        )['total'] or 0

        # Average order value
        avg_order_value = orders.aggregate(
            avg=Avg('total_payable_amount')
        )['avg'] or 0

        # Previous period comparison
        if previous_range:
            prev_orders = Order.objects.filter(**previous_range.get_filter_kwargs())
            prev_total = prev_orders.count()
            prev_value = prev_orders.aggregate(
                total=Sum('total_payable_amount')
            )['total'] or 0

            order_growth = ((total_orders - prev_total) / prev_total * 100) if prev_total > 0 else 0
            value_growth = ((total_value - prev_value) / prev_value * 100) if prev_value > 0 else 0
        else:
            order_growth = 0
            value_growth = 0

        return {
            'total_orders': total_orders,
            'total_order_value': total_value,
            'delivered_value': delivered_value,
            'avg_order_value': avg_order_value,
            'pending_orders': status_breakdown.get('pending', 0),
            'confirmed_orders': status_breakdown.get('confirmed', 0),
            'processing_orders': status_breakdown.get('processing', 0),
            'delivered_orders': status_breakdown.get('delivered', 0),
            'cancelled_orders': status_breakdown.get('cancelled', 0),
            'order_growth': order_growth,
            'value_growth': value_growth,
        }

    @staticmethod
    def _get_product_stats():
        """Calculate product-related statistics."""
        total_products = Product.objects.count()
        active_products = Product.objects.filter(is_active=True).count()
        out_of_stock = Product.objects.filter(in_stock=False, is_active=True).count()

        # Low stock variants (threshold: 5)
        low_stock_variants = ProductVariant.objects.filter(stock__lt=5, stock__gt=0).count()

        return {
            'total_products': total_products,
            'active_products': active_products,
            'out_of_stock_products': out_of_stock,
            'low_stock_variants': low_stock_variants,
        }

    @staticmethod
    def _get_customer_stats(filter_kwargs, previous_range):
        """Calculate customer-related statistics."""
        total_customers = User.objects.filter(is_staff=False).count()

        # New customers in period
        new_customers = User.objects.filter(
            is_staff=False,
            date_joined__gte=filter_kwargs.get('created_at__gte', timezone.now() - timezone.timedelta(days=30))
        ).count() if filter_kwargs.get('created_at__gte') else 0

        # Customers who ordered in period
        ordering_customers = Order.objects.filter(
            **filter_kwargs,
            user__isnull=False
        ).values('user').distinct().count()

        # Previous period comparison
        if previous_range:
            prev_filter = previous_range.get_filter_kwargs()
            prev_new = User.objects.filter(
                is_staff=False,
                date_joined__gte=prev_filter.get('created_at__gte')
            ).count() if prev_filter.get('created_at__gte') else 0
            customer_growth = ((new_customers - prev_new) / prev_new * 100) if prev_new > 0 else 0
        else:
            customer_growth = 0

        return {
            'total_customers': total_customers,
            'new_customers': new_customers,
            'ordering_customers': ordering_customers,
            'customer_growth': customer_growth,
        }

    @staticmethod
    def _get_cart_stats():
        """Calculate cart-related statistics."""
        current_carts = Cart.objects.count()
        cart_items = CartItem.objects.count()
        total_cart_value = 0
        for cart in Cart.objects.prefetch_related('items__product_variant'):
            try:
                total_cart_value += float(cart.total_price)
            except Exception:
                pass

        # Most added products (from daily cart events)
        most_added = (
            DailyCartEvent.objects.filter(event_type='add')
            .values('product_variant__product__name')
            .annotate(count=Sum('total_events'))
            .order_by('-count')[:5]
        )

        return {
            'current_carts': current_carts,
            'cart_items': cart_items,
            'total_cart_value': total_cart_value,
            'most_added_products': list(most_added),
        }

    @staticmethod
    def _get_view_stats(date_filter):
        """Calculate product view statistics."""
        views = DailyProductView.objects.filter(**date_filter)
        total_views = views.aggregate(total=Sum('total_views'))['total'] or 0

        # Most viewed products
        most_viewed = views.values('product__name', 'product__thumbnail').annotate(
            count=Sum('total_views')
        ).order_by('-count')[:5]

        formatted_views = [
            {
                'product__name': item['product__name'],
                'product__thumbnailURL': f"/media/{item['product__thumbnail']}" if item['product__thumbnail'] else "",
                'count': item['count']
            }
            for item in most_viewed
        ]

        return {
            'total_views': total_views,
            'most_viewed_products': formatted_views,
        }
