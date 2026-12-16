from django.urls import path
from .views import (
    CartAPIView,
    CreateCartAPIView,
    AddItemToCartAPIView,
    CartItemDetailAPIView,
    CartClearAPIView,
)

urlpatterns = [
    path('', CartAPIView.as_view(), name='api-cart'),
    path('create/', CreateCartAPIView.as_view(), name='api-create-cart'),
    path('add-item/', AddItemToCartAPIView.as_view(), name='api-add-item'),
    path('items/<int:pk>/', CartItemDetailAPIView.as_view(), name='api-cart-item-detail'),
    path('clear/', CartClearAPIView.as_view(), name='api-cart-clear'),
]
