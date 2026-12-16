from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.views import APIView
from rest_framework.response import Response

from apps.category.models import Category, Collection
from apps.products.models import Product
from .cache import safe_cache_get, safe_cache_set
from .services import get_home_data
from .serializers import (
    HomeSerializer,
    CoreProductSerializer,
    CoreCategorySerializer,
)


class HomeAPIView(APIView):
    """Storefront homepage data with Redis caching."""

    def get(self, request):
        cached = safe_cache_get('home_api')
        if cached:
            return Response(cached, status=status.HTTP_200_OK)

        data = get_home_data()
        serializer = HomeSerializer(data)
        safe_cache_set('home_api', serializer.data, 60 * 20)
        return Response(serializer.data, status=status.HTTP_200_OK)


class ProductSearchAPIView(generics.ListAPIView):
    """Search active products by name, category, collection, or tags."""
    serializer_class = CoreProductSerializer

    def get_queryset(self):
        query = self.request.query_params.get('q', '').strip()
        if not query:
            return Product.objects.none()
        return Product.objects.filter(is_active=True).filter(
            Q(name__icontains=query)
            | Q(category__name__icontains=query)
            | Q(collection__name__icontains=query)
            | Q(tags__icontains=query)
        ).prefetch_related('variants__images').distinct()


class CollectionProductsAPIView(generics.ListAPIView):
    """List paginated products belonging to a collection."""
    serializer_class = CoreProductSerializer

    def get_queryset(self):
        collection = get_object_or_404(Collection, id=self.kwargs['pk'])
        return collection.products.filter(is_active=True).prefetch_related('variants__images').order_by('-created_at')


class ChildCategoryListAPIView(generics.ListAPIView):
    """List child categories of a parent category."""
    serializer_class = CoreCategorySerializer

    def get_queryset(self):
        parent = get_object_or_404(Category, id=self.kwargs['pk'])
        return parent.children.all().order_by('-created_at')


class CategoryProductsAPIView(generics.ListAPIView):
    """List paginated products belonging to a category."""
    serializer_class = CoreProductSerializer

    def get_queryset(self):
        category = get_object_or_404(Category, id=self.kwargs['pk'])
        return category.products.filter(is_active=True).prefetch_related('variants__images').order_by('-created_at')
