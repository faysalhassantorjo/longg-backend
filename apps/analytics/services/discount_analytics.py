"""
Discount analytics service.
Provides insights into discount campaign performance, active/upcoming promotions,
and discount impact on sales.
"""

from decimal import Decimal
from django.db.models import Count, Sum, F, Q
from django.utils import timezone

from apps.products.models import Discount, ProductVariant
from apps.order.models import Order, OrderItem
from ..utils.date_filters import DateRange


class DiscountAnalyticsService:
    """Service for discount campaign analysis and promo performance."""

    @staticmethod
    def get_discount_analytics(date_range: DateRange = None):
        """
        Get promotional and discount campaign performance metrics.
        """
        today = timezone.now().date()
        all_discounts = Discount.objects.select_related('product').all()

        active_discounts = all_discounts.filter(start__lte=today, end__gte=today)
        upcoming_discounts = all_discounts.filter(start__gt=today)
        expired_discounts = all_discounts.filter(end__lt=today)

        # Sales analysis for discounted products
        orders = Order.objects.exclude(status='cancelled')
        if date_range:
            orders = orders.filter(**date_range.get_filter_kwargs())

        discounted_product_ids = active_discounts.filter(product__isnull=False).values_list('product_id', flat=True)

        discounted_items = OrderItem.objects.filter(
            order__in=orders,
            product_variant__product_id__in=discounted_product_ids
        )

        discounted_sales_units = discounted_items.aggregate(total=Sum('quantity'))['total'] or 0
        discounted_sales_revenue = discounted_items.aggregate(
            total=Sum(F('quantity') * F('product_price'))
        )['total'] or 0

        # Detail list for active campaigns
        campaign_details = []
        for d in active_discounts:
            campaign_details.append({
                'id': d.id,
                'name': d.name,
                'percent': d.percent,
                'product_name': d.product.name if d.product else 'Global/Storewide',
                'start_date': d.start,
                'end_date': d.end,
                'is_active': d.is_active,
            })

        return {
            'active_count': active_discounts.count(),
            'upcoming_count': upcoming_discounts.count(),
            'expired_count': expired_discounts.count(),
            'campaigns': campaign_details,
            'discounted_sales_units': discounted_sales_units,
            'discounted_sales_revenue': float(discounted_sales_revenue),
        }
