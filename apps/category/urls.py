from django.urls import path
from .views import (
    CategoryListCreateAPIView,
    CategoryDetailAPIView,
    CollectionListCreateAPIView,
    CollectionDetailAPIView,
)

urlpatterns = [
    path('', CategoryListCreateAPIView.as_view(), name='category-list-create'),
    path('<int:pk>/', CategoryDetailAPIView.as_view(), name='category-detail'),
    path('collections/', CollectionListCreateAPIView.as_view(), name='collection-list-create'),
    path('collections/<int:pk>/', CollectionDetailAPIView.as_view(), name='collection-detail'),
]
