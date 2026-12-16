from django.urls import path
from .views import ProductListAPIView, ProductDetailsAPIView, AddOnListAPIView

urlpatterns = [
    path('', ProductListAPIView.as_view(), name='product-list'),
    path('addons/', AddOnListAPIView.as_view(), name='addon-list'),
    path('<slug:slug>/', ProductDetailsAPIView.as_view(), name='product-detail'),
]
