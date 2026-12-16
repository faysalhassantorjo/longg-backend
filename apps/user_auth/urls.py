from django.urls import path
from apps.review.views import WriteOrderReviewAPIView
from .views import (
    LoginAPIView,
    RegisterAPIView,
    LogoutAPIView,
    ProfileAPIView,
    FavoriteListAPIView,
    ToggleFavoriteAPIView,
)

urlpatterns = [
    path('login/', LoginAPIView.as_view(), name='api-login'),
    path('register/', RegisterAPIView.as_view(), name='api-register'),
    path('logout/', LogoutAPIView.as_view(), name='api-logout'),
    path('profile/', ProfileAPIView.as_view(), name='api-profile'),
    path('favorites/', FavoriteListAPIView.as_view(), name='api-favorites'),
    path('favorites/toggle/<int:product_id>/', ToggleFavoriteAPIView.as_view(), name='api-toggle-favorite'),
    path('reviews/write/<int:order_id>/', WriteOrderReviewAPIView.as_view(), name='api-write-review'),
]
