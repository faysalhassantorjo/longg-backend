from django.urls import path
from .views import (
    ProductReviewListAPIView,
    ReviewCreateAPIView,
    ReviewDetailAPIView,
    ReviewLikeToggleAPIView,
    ReviewListAPIView,
    ReviewProductSearchAPIView,
)

urlpatterns = [
    path('', ReviewListAPIView.as_view(), name='api-review-list'),
    path('create/', ReviewCreateAPIView.as_view(), name='api-review-create'),
    path('like/', ReviewLikeToggleAPIView.as_view(), name='api-review-like'),
    path('product-search/', ReviewProductSearchAPIView.as_view(), name='api-review-product-search'),
    path('products/<slug:slug>/', ProductReviewListAPIView.as_view(), name='api-product-reviews'),
    path('<int:pk>/', ReviewDetailAPIView.as_view(), name='api-review-detail'),
]
