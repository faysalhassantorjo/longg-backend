"""
Inventory analytics service.
Provides stock level monitoring, inventory valuation, low stock alerts,
out-of-stock tracking, and inventory turnover insights.
"""

from decimal import Decimal
from django.db.models import Count, Sum, F, Q, Avg
from django.utils import timezone

from apps.products.models import Product, ProductVariant
from apps.order.models import Order, OrderItem
from ..utils.date_filters import DateRange


class InventoryAnalyticsService:
    """Service for inventory and stock management analytics."""

    LOW_STOCK_THRESHOLD = 5

    @staticmethod
    def get_inventory_analytics(date_range: DateRange = None):
        """
        Get complete inventory status and velocity analysis.
        """
        return {
            'overview': InventoryAnalyticsService._get_stock_overview(),
            'low_stock_variants': InventoryAnalyticsService._get_low_stock_variants(),
            'out_of_stock_variants': InventoryAnalyticsService._get_out_of_stock_variants(),
            'stock_by_category': InventoryAnalyticsService._get_stock_by_category(),
            'fast_moving': InventoryAnalyticsService._get_fast_moving_products(date_range),
            'stagnant_inventory': InventoryAnalyticsService._get_stagnant_inventory(date_range),
        }

    @staticmethod
    def _get_stock_overview():
        """General stock health, unit counts, and inventory valuation."""
        total_products = Product.objects.count()
        active_products = Product.objects.filter(is_active=True).count()
        total_variants = ProductVariant.objects.count()

        # Units and valuation
        variants = ProductVariant.objects.all()
        total_units = variants.aggregate(total=Sum('stock'))['total'] or 0
        total_valuation = variants.aggregate(
            val=Sum(F('stock') * F('base_price'))
        )['val'] or 0

        # Out of stock and low stock counts
        out_of_stock_count = ProductVariant.objects.filter(stock=0).count()
        low_stock_count = ProductVariant.objects.filter(
            stock__gt=0, stock__lte=InventoryAnalyticsService.LOW_STOCK_THRESHOLD
        ).count()
        healthy_stock_count = ProductVariant.objects.filter(
            stock__gt=InventoryAnalyticsService.LOW_STOCK_THRESHOLD
        ).count()

        return {
            'total_products': total_products,
            'active_products': active_products,
            'total_variants': total_variants,
            'total_units': total_units,
            'total_valuation': float(total_valuation),
            'out_of_stock_count': out_of_stock_count,
            'low_stock_count': low_stock_count,
            'healthy_stock_count': healthy_stock_count,
        }

    @staticmethod
    def _get_low_stock_variants(limit=15):
        """Variants running low on stock (stock <= 5 and > 0)."""
        variants = (
            ProductVariant.objects.filter(
                stock__gt=0,
                stock__lte=InventoryAnalyticsService.LOW_STOCK_THRESHOLD
            )
            .select_related('product', 'product__category')
            .order_by('stock')[:limit]
        )

        return [
            {
                'id': v.id,
                'product_name': v.product.name,
                'slug': v.product.slug,
                'variant_type': v.variant_type,
                'category': v.product.category.name if v.product.category else 'Uncategorized',
                'stock': v.stock,
                'base_price': v.base_price,
                'thumbnail_url': v.product.thumbnailURL,
            }
            for v in variants
        ]

    @staticmethod
    def _get_out_of_stock_variants(limit=15):
        """Variants completely out of stock."""
        variants = (
            ProductVariant.objects.filter(stock=0)
            .select_related('product', 'product__category')
            .order_by('product__name')[:limit]
        )

        return [
            {
                'id': v.id,
                'product_name': v.product.name,
                'slug': v.product.slug,
                'variant_type': v.variant_type,
                'category': v.product.category.name if v.product.category else 'Uncategorized',
                'base_price': v.base_price,
                'thumbnail_url': v.product.thumbnailURL,
            }
            for v in variants
        ]

    @staticmethod
    def _get_stock_by_category():
        """Aggregated stock units and valuation grouped by category."""
        categories = (
            ProductVariant.objects.filter(product__category__isnull=False)
            .values('product__category__name')
            .annotate(
                total_units=Sum('stock'),
                total_value=Sum(F('stock') * F('base_price')),
                variant_count=Count('id')
            )
            .order_by('-total_value')
        )

        return [
            {
                'category_name': c['product__category__name'],
                'total_units': c['total_units'] or 0,
                'total_value': float(c['total_value'] or 0),
                'variant_count': c['variant_count'],
            }
            for c in categories
        ]

    @staticmethod
    def _get_fast_moving_products(date_range: DateRange = None, limit=10):
        """Products selling fast in the given date range."""
        orders = Order.objects.exclude(status='cancelled')
        if date_range:
            orders = orders.filter(**date_range.get_filter_kwargs())

        items = (
            OrderItem.objects.filter(order__in=orders, product_variant__isnull=False)
            .values('product_variant__id', 'product_variant__product__name', 'product_variant__variant_type')
            .annotate(
                sold_units=Sum('quantity'),
                current_stock=F('product_variant__stock'),
            )
            .order_by('-sold_units')[:limit]
        )

        return [
            {
                'variant_id': item['product_variant__id'],
                'product_name': item['product_variant__product__name'],
                'variant_type': item['product_variant__variant_type'],
                'sold_units': item['sold_units'],
                'current_stock': item['current_stock'],
            }
            for item in items
        ]

    @staticmethod
    def _get_stagnant_inventory(date_range: DateRange = None, limit=10):
        """Variants with positive stock that had zero sales in the given date range."""
        orders = Order.objects.exclude(status='cancelled')
        if date_range:
            orders = orders.filter(**date_range.get_filter_kwargs())

        sold_variant_ids = (
            OrderItem.objects.filter(order__in=orders, product_variant__isnull=False)
            .values_list('product_variant_id', flat=True)
            .distinct()
        )

        stagnant = (
            ProductVariant.objects.filter(stock__gt=5)
            .exclude(id__in=sold_variant_ids)
            .select_related('product')
            .order_by('-stock')[:limit]
        )

        return [
            {
                'variant_id': v.id,
                'product_name': v.product.name,
                'variant_type': v.variant_type,
                'stock': v.stock,
                'base_price': v.base_price,
                'total_tied_value': v.stock * v.base_price,
            }
            for v in stagnant
        ]
