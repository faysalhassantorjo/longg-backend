from django.urls import path
from .views import (
    CheckoutAPIView,
    CheckoutSummaryAPIView,
    DeliveryChargeListAPIView,
    OrderDetailAPIView,
    UserOrderListAPIView,
)

urlpatterns = [
    path('', UserOrderListAPIView.as_view(), name='api-user-orders'),
    path('checkout/', CheckoutAPIView.as_view(), name='api-checkout'),
    path('checkout-summary/', CheckoutSummaryAPIView.as_view(), name='api-checkout-summary'),
    path('delivery-charges/', DeliveryChargeListAPIView.as_view(), name='api-delivery-charges'),
    path('<str:order_id>/', OrderDetailAPIView.as_view(), name='api-order-detail'),
]
