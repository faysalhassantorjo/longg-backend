from django.urls import path
from .views import (
    HomeAPIView,
    ProductSearchAPIView,
    CollectionProductsAPIView,
    ChildCategoryListAPIView,
    CategoryProductsAPIView,
)

urlpatterns = [
    path('', HomeAPIView.as_view(), name='api-home'),
    path('search/', ProductSearchAPIView.as_view(), name='api-search'),
    path('collections/<int:pk>/products/', CollectionProductsAPIView.as_view(), name='api-collection-products'),
    path('categories/<int:pk>/children/', ChildCategoryListAPIView.as_view(), name='api-child-categories'),
    path('categories/<int:pk>/products/', CategoryProductsAPIView.as_view(), name='api-category-products'),
]
