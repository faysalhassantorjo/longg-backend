"""
Delivery analytics service.
Provides insights into delivery locations, shipping charges, regional distributions,
and fulfillment performance.
"""

from decimal import Decimal
from django.db.models import Count, Sum, F, Q, Avg

from apps.order.models import Order, ShippingAddress, DeliveryCharge
from ..utils.date_filters import DateRange


class DeliveryAnalyticsService:
    """Service for logistics and delivery metrics."""

    @staticmethod
    def get_delivery_analytics(date_range: DateRange):
        """
        Get complete delivery analytics for the selected date range.
        """
        filter_kwargs = date_range.get_filter_kwargs()
        orders = Order.objects.filter(**filter_kwargs)

        return {
            'overview': DeliveryAnalyticsService._get_delivery_overview(orders),
            'zone_breakdown': DeliveryAnalyticsService._get_zone_breakdown(orders),
            'top_districts': DeliveryAnalyticsService._get_top_districts(orders),
            'top_divisions': DeliveryAnalyticsService._get_top_divisions(orders),
        }

    @staticmethod
    def _get_delivery_overview(orders):
        """High level delivery KPIs."""
        total_orders = orders.count()
        delivered_orders = orders.filter(status='delivered').count()
        cancelled_orders = orders.filter(status='cancelled').count()
        in_transit = orders.filter(status__in=['processing', 'confirmed']).count()

        delivery_rate = (delivered_orders / total_orders * 100) if total_orders > 0 else 0

        # Shipping charges collected
        charges_data = (
            ShippingAddress.objects.filter(order__in=orders.exclude(status='cancelled'))
            .aggregate(
                total_charge=Sum('delivery_charge'),
                avg_charge=Avg('delivery_charge')
            )
        )

        return {
            'total_orders': total_orders,
            'delivered_orders': delivered_orders,
            'cancelled_orders': cancelled_orders,
            'in_transit_orders': in_transit,
            'delivery_rate': round(delivery_rate, 2),
            'total_shipping_revenue': float(charges_data['total_charge'] or 0),
            'avg_shipping_charge': round(float(charges_data['avg_charge'] or 0), 2),
        }

    @staticmethod
    def _get_zone_breakdown(orders):
        """Breakdown of Inside Dhaka vs Outside Dhaka."""
        addresses = (
            ShippingAddress.objects.filter(order__in=orders.exclude(status='cancelled'))
            .values('location')
            .annotate(
                order_count=Count('id'),
                total_order_value=Sum('order__total_payable_amount'),
                total_delivery_charges=Sum('delivery_charge'),
            )
        )

        results = []
        for item in addresses:
            loc = item['location'] or 'inside_dhaka'
            display_name = 'Inside Dhaka' if 'inside' in loc.lower() else 'Outside Dhaka'
            results.append({
                'location': loc,
                'display_name': display_name,
                'order_count': item['order_count'],
                'total_order_value': float(item['total_order_value'] or 0),
                'total_delivery_charges': float(item['total_delivery_charges'] or 0),
            })
        return results

    @staticmethod
    def _get_top_districts(orders, limit=10):
        """Top districts by order volume."""
        districts = (
            ShippingAddress.objects.filter(
                order__in=orders.exclude(status='cancelled'),
                district__isnull=False
            )
            .exclude(district__exact='')
            .values('district')
            .annotate(
                order_count=Count('id'),
                total_value=Sum('order__total_payable_amount')
            )
            .order_by('-order_count')[:limit]
        )

        return [
            {
                'district': d['district'].title(),
                'order_count': d['order_count'],
                'total_value': float(d['total_value'] or 0),
            }
            for d in districts
        ]

    @staticmethod
    def _get_top_divisions(orders):
        """Division distribution."""
        divisions = (
            ShippingAddress.objects.filter(
                order__in=orders.exclude(status='cancelled'),
                division__isnull=False
            )
            .exclude(division__exact='')
            .values('division')
            .annotate(
                order_count=Count('id'),
                total_value=Sum('order__total_payable_amount')
            )
            .order_by('-order_count')
        )

        return [
            {
                'division': d['division'].title(),
                'order_count': d['order_count'],
                'total_value': float(d['total_value'] or 0),
            }
            for d in divisions
        ]
