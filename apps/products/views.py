import logging
from django.db.models import Prefetch, Q
from rest_framework import generics, status
from rest_framework.response import Response

from apps.core.cache import safe_cache_get, safe_cache_set
from .models import Product, ProductVariant, AddOn
from .serializers import ProductBasicSerializer, ProductSerializer, AddOnSerializer

logger = logging.getLogger(__name__)


class ProductListAPIView(generics.ListAPIView):
    """List active products with optional search, category, collection, and featured filters."""
    serializer_class = ProductBasicSerializer

    def get_queryset(self):
        qs = Product.objects.filter(is_active=True).select_related(
            'category', 'collection'
        ).prefetch_related(
            'discount',
            Prefetch('variants', queryset=ProductVariant.objects.prefetch_related('images', 'sizes'))
        ).order_by('-created_at')

        q = self.request.query_params.get('q', '').strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) |
                Q(category__name__icontains=q) |
                Q(collection__name__icontains=q) |
                Q(tags__icontains=q)
            ).distinct()

        category_id = self.request.query_params.get('category')
        if category_id:
            qs = qs.filter(category_id=category_id)

        collection_id = self.request.query_params.get('collection')
        if collection_id:
            qs = qs.filter(collection_id=collection_id)

        featured = self.request.query_params.get('featured')
        if featured and featured.lower() in ('true', '1'):
            qs = qs.filter(is_featured=True)

        return qs


class ProductDetailsAPIView(generics.RetrieveAPIView):
    """Retrieve full product details by slug with Redis caching, view tracking, and favorite state."""
    serializer_class = ProductSerializer
    lookup_field = 'slug'

    def get_queryset(self):
        return Product.objects.filter(is_active=True).select_related(
            'category', 'collection'
        ).prefetch_related(
            'discount',
            'addons',
            Prefetch('variants', queryset=ProductVariant.objects.prefetch_related('images', 'sizes'))
        )

    def retrieve(self, request, *args, **kwargs):
        slug = kwargs.get(self.lookup_field)
        try:
            from apps.analytics.tracking import track_product_view
            track_product_view(request, slug)
        except Exception as e:
            logger.warning(f"Product view tracking error: {e}")

        is_favorited = False
        if request.user.is_authenticated:
            try:
                from apps.user_auth.models import FavoriteProduct
                is_favorited = FavoriteProduct.objects.filter(
                    user=request.user, product__slug=slug
                ).exists()
            except Exception:
                pass

        cache_key = f"product_{slug}"
        cached_data = safe_cache_get(cache_key)
        if cached_data:
            return Response({
                "product": cached_data,
                "is_favorited": is_favorited,
            }, status=status.HTTP_200_OK)

        instance = self.get_object()
        serializer = self.get_serializer(instance)
        safe_cache_set(cache_key, serializer.data, 60 * 20)

        return Response({
            "product": serializer.data,
            "is_favorited": is_favorited,
        }, status=status.HTTP_200_OK)


class AddOnListAPIView(generics.ListAPIView):
    """List active product add-ons."""
    queryset = AddOn.objects.filter(is_active=True).order_by('name')
    serializer_class = AddOnSerializer
