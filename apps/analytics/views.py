from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.dashboard.permissions import HasDashboardPermission
from .services import (
    CartAnalyticsService,
    CustomerAnalyticsService,
    DeliveryAnalyticsService,
    DiscountAnalyticsService,
    InventoryAnalyticsService,
    OrderAnalyticsService,
    OverviewService,
    ProductAnalyticsService,
)
from .utils.date_filters import DateRange, get_date_range_from_request


class BaseAnalyticsAPIView(APIView):
    permission_classes = [HasDashboardPermission('view_analytics')]

    def get_date_context(self, request):
        date_range = get_date_range_from_request(request)
        meta = {
            'current_range': date_range.range_type,
            'start_date': date_range.start_date or '',
            'end_date': date_range.end_date or '',
            'date_range_display': date_range.get_display_value(),
            'range_choices': DateRange.RANGE_CHOICES,
        }
        return date_range, meta


class AnalyticsOverviewAPIView(BaseAnalyticsAPIView):
    """Overview analytics dashboard: revenue, orders, products, carts, and customer KPIs."""

    def get(self, request):
        date_range, meta = self.get_date_context(request)
        overview_data = OverviewService.get_overview_data(date_range)
        order_analytics = OrderAnalyticsService.get_order_analytics(date_range)
        return Response({
            'meta': meta,
            'overview': overview_data,
            'order_analytics': order_analytics,
        }, status=status.HTTP_200_OK)


class OrderAnalyticsAPIView(BaseAnalyticsAPIView):
    """Detailed order analytics: status trends, daily volume, revenue, and delivery locations."""

    def get(self, request):
        date_range, meta = self.get_date_context(request)
        data = OrderAnalyticsService.get_order_analytics(date_range)
        delivery_data = DeliveryAnalyticsService.get_delivery_analytics(date_range)
        return Response({
            'meta': meta,
            'data': data,
            'delivery_data': delivery_data,
        }, status=status.HTTP_200_OK)


class ProductAnalyticsAPIView(BaseAnalyticsAPIView):
    """Product analytics: page views, sales velocity, conversion rates, and category performance."""

    def get(self, request):
        date_range, meta = self.get_date_context(request)
        data = ProductAnalyticsService.get_product_analytics(date_range)
        return Response({
            'meta': meta,
            'data': data,
        }, status=status.HTTP_200_OK)


class CartAnalyticsAPIView(BaseAnalyticsAPIView):
    """Cart analytics: active carts, abandonments, add/remove events, and conversion funnel."""

    def get(self, request):
        date_range, meta = self.get_date_context(request)
        data = CartAnalyticsService.get_cart_analytics(date_range)
        return Response({
            'meta': meta,
            'data': data,
        }, status=status.HTTP_200_OK)


class CustomerAnalyticsAPIView(BaseAnalyticsAPIView):
    """Customer analytics: acquisitions, repeat purchase rates, lifetime spend, and location map."""

    def get(self, request):
        date_range, meta = self.get_date_context(request)
        data = CustomerAnalyticsService.get_customer_analytics(date_range)
        return Response({
            'meta': meta,
            'data': data,
        }, status=status.HTTP_200_OK)


class InventoryAnalyticsAPIView(BaseAnalyticsAPIView):
    """Inventory & discount analytics: stock levels, valuation, low stock alerts, and velocity."""

    def get(self, request):
        date_range, meta = self.get_date_context(request)
        data = InventoryAnalyticsService.get_inventory_analytics(date_range)
        discount_data = DiscountAnalyticsService.get_discount_analytics(date_range)
        return Response({
            'meta': meta,
            'data': data,
            'discount_data': discount_data,
        }, status=status.HTTP_200_OK)
