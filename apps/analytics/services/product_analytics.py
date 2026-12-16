"""
Product analytics service.
Provides insights into product views, sales performance, conversion rates, and category distribution.
Uses DailyProductView (aggregated from Redis) for scalable high-traffic performance.
"""

from decimal import Decimal
from django.db.models import Count, Sum, F, Q, Avg
from django.utils import timezone

from apps.products.models import Product, ProductVariant
from apps.order.models import Order, OrderItem
from apps.category.models import Category, Collection
from apps.analytics.models import DailyProductView
from ..utils.date_filters import DateRange


class ProductAnalyticsService:
    """Service for product-related analytics."""

    @staticmethod
    def get_product_analytics(date_range: DateRange):
        """
        Get comprehensive product analytics for the specified date range.
        Returns dictionary of all product analytics metrics and datasets.
        """
        filter_kwargs = date_range.get_filter_kwargs()
        date_filter = date_range.get_date_filter_kwargs('date')
        valid_orders = Order.objects.filter(**filter_kwargs).exclude(status='cancelled')

        return {
            'views_summary': ProductAnalyticsService._get_views_summary(date_filter),
            'daily_views_trend': ProductAnalyticsService._get_daily_views_trend(date_range),
            'top_viewed': ProductAnalyticsService._get_top_viewed(date_filter),
            'top_selling_quantity': ProductAnalyticsService._get_top_selling_by_quantity(valid_orders),
            'top_selling_revenue': ProductAnalyticsService._get_top_selling_by_revenue(valid_orders),
            'category_performance': ProductAnalyticsService._get_category_performance(valid_orders, date_filter),
            'conversion_rates': ProductAnalyticsService._get_conversion_rates(valid_orders, date_filter),
            'low_performing': ProductAnalyticsService._get_low_performing_products(valid_orders),
        }

    @staticmethod
    def _get_views_summary(date_filter):
        """Calculate high-level view metrics from DailyProductView."""
        views = DailyProductView.objects.filter(**date_filter)
        agg = views.aggregate(
            total_views=Sum('total_views'),
            unique_visitors=Sum('unique_visitors')
        )
        total_views = agg['total_views'] or 0
        unique_visitors = agg['unique_visitors'] or 0
        viewed_products_count = views.values('product').distinct().count()

        return {
            'total_views': total_views,
            'unique_sessions': unique_visitors,
            'unique_users': unique_visitors,
            'viewed_products_count': viewed_products_count,
        }

    @staticmethod
    def _get_daily_views_trend(date_range: DateRange):
        """Get daily product view trend data for charts."""
        if not date_range.start_dt or not date_range.end_dt:
            return {'labels': [], 'data': []}

        date_filter = date_range.get_date_filter_kwargs('date')
        daily_views = (
            DailyProductView.objects.filter(**date_filter)
            .values('date')
            .annotate(count=Sum('total_views'))
            .order_by('date')
        )

        date_map = {item['date']: item['count'] for item in daily_views}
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
    def _get_top_viewed(date_filter, limit=10):
        """Get the most viewed products in the date range."""
        views = DailyProductView.objects.filter(**date_filter)
        top_views = (
            views.values(
                'product__id',
                'product__name',
                'product__slug',
                'product__category__name',
                'product__thumbnail',
            )
            .annotate(view_count=Sum('total_views'))
            .order_by('-view_count')[:limit]
        )

        results = []
        for item in top_views:
            thumbnail_url = f"/media/{item['product__thumbnail']}" if item['product__thumbnail'] else ""
            results.append({
                'id': item['product__id'],
                'name': item['product__name'],
                'slug': item['product__slug'],
                'category': item['product__category__name'] or 'Uncategorized',
                'thumbnail_url': thumbnail_url,
                'view_count': item['view_count'],
            })
        return results

    @staticmethod
    def _get_top_selling_by_quantity(orders, limit=10):
        """Get top selling products by units sold."""
        items = (
            OrderItem.objects.filter(order__in=orders)
            .values('product_name')
            .annotate(
                units_sold=Sum('quantity'),
                revenue=Sum(F('quantity') * F('product_price')),
                order_count=Count('order', distinct=True),
            )
            .order_by('-units_sold')[:limit]
        )

        return [
            {
                'product_name': item['product_name'],
                'units_sold': item['units_sold'] or 0,
                'revenue': float(item['revenue'] or 0),
                'order_count': item['order_count'],
            }
            for item in items
        ]

    @staticmethod
    def _get_top_selling_by_revenue(orders, limit=10):
        """Get top selling products by revenue."""
        items = (
            OrderItem.objects.filter(order__in=orders)
            .values('product_name')
            .annotate(
                units_sold=Sum('quantity'),
                revenue=Sum(F('quantity') * F('product_price')),
                order_count=Count('order', distinct=True),
            )
            .order_by('-revenue')[:limit]
        )

        return [
            {
                'product_name': item['product_name'],
                'units_sold': item['units_sold'] or 0,
                'revenue': float(item['revenue'] or 0),
                'order_count': item['order_count'],
            }
            for item in items
        ]

    @staticmethod
    def _get_category_performance(orders, date_filter):
        """Analyze sales and views performance across categories."""
        # Sales per category via product_variant -> product -> category
        category_sales = (
            OrderItem.objects.filter(order__in=orders, product_variant__isnull=False)
            .values('product_variant__product__category__name')
            .annotate(
                units_sold=Sum('quantity'),
                revenue=Sum(F('quantity') * F('product_price')),
            )
            .order_by('-revenue')
        )

        # Views per category
        category_views = (
            DailyProductView.objects.filter(**date_filter, product__category__isnull=False)
            .values('product__category__name')
            .annotate(views=Sum('total_views'))
        )
        views_dict = {item['product__category__name']: item['views'] for item in category_views}

        results = []
        for cat in category_sales:
            cat_name = cat['product_variant__product__category__name'] or 'Uncategorized'
            results.append({
                'category_name': cat_name,
                'units_sold': cat['units_sold'] or 0,
                'revenue': float(cat['revenue'] or 0),
                'views': views_dict.get(cat_name, 0),
            })
        return results

    @staticmethod
    def _get_conversion_rates(orders, date_filter, limit=10):
        """Calculate view-to-order conversion rates for top products."""
        # Product orders count
        product_orders = (
            OrderItem.objects.filter(order__in=orders, product_variant__isnull=False)
            .values('product_variant__product__id', 'product_variant__product__name')
            .annotate(orders_count=Count('order', distinct=True), units_sold=Sum('quantity'))
        )

        product_views = (
            DailyProductView.objects.filter(**date_filter)
            .values('product__id')
            .annotate(view_count=Sum('total_views'))
        )
        views_map = {item['product__id']: item['view_count'] for item in product_views}

        conversion_list = []
        for p in product_orders:
            p_id = p['product_variant__product__id']
            p_name = p['product_variant__product__name']
            views = views_map.get(p_id, 0)
            orders_cnt = p['orders_count']
            rate = (orders_cnt / views * 100) if views > 0 else 0
            conversion_list.append({
                'product_id': p_id,
                'product_name': p_name,
                'views': views,
                'orders_count': orders_cnt,
                'units_sold': p['units_sold'],
                'conversion_rate': round(rate, 2),
            })

        conversion_list.sort(key=lambda x: (x['conversion_rate'], x['orders_count']), reverse=True)
        return conversion_list[:limit]

    @staticmethod
    def _get_low_performing_products(orders, limit=10):
        """Find active products with zero or minimal sales in the period."""
        sold_product_ids = (
            OrderItem.objects.filter(order__in=orders, product_variant__isnull=False)
            .values_list('product_variant__product_id', flat=True)
            .distinct()
        )

        unsold_products = (
            Product.objects.filter(is_active=True)
            .exclude(id__in=sold_product_ids)
            .select_related('category')
            .values('id', 'name', 'slug', 'category__name', 'thumbnail')[:limit]
        )

        return [
            {
                'id': item['id'],
                'name': item['name'],
                'slug': item['slug'],
                'category': item['category__name'] or 'Uncategorized',
                'thumbnail_url': f"/media/{item['thumbnail']}" if item['thumbnail'] else "",
                'units_sold': 0,
            }
            for item in unsold_products
        ]
