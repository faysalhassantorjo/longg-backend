from django.urls import path
from .views import (
    AnalyticsOverviewAPIView,
    CartAnalyticsAPIView,
    CustomerAnalyticsAPIView,
    InventoryAnalyticsAPIView,
    OrderAnalyticsAPIView,
    ProductAnalyticsAPIView,
)

urlpatterns = [
    path('', AnalyticsOverviewAPIView.as_view(), name='api-analytics-overview'),
    path('orders/', OrderAnalyticsAPIView.as_view(), name='api-analytics-orders'),
    path('products/', ProductAnalyticsAPIView.as_view(), name='api-analytics-products'),
    path('carts/', CartAnalyticsAPIView.as_view(), name='api-analytics-carts'),
    path('customers/', CustomerAnalyticsAPIView.as_view(), name='api-analytics-customers'),
    path('inventory/', InventoryAnalyticsAPIView.as_view(), name='api-analytics-inventory'),
]
