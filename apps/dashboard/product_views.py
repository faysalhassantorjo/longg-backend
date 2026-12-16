from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.cache import invalidate_storefront_cache
from apps.core.validators import MAX_VARIANT_IMAGES, validate_image_file
from apps.products.models import (
    Discount,
    Product,
    ProductImage,
    ProductVariant,
    ProductVariantSize,
)
from apps.products.serializers import ProductSerializer
from .permissions import HasAnyGroup, IsStaffUser
from .serializers import DashboardProductListSerializer, ProductBulkActionSerializer


def _parse_bool(val):
    if isinstance(val, bool):
        return val
    return str(val).lower() in ('true', '1', 'on', 'yes')


class DashboardProductListAPIView(generics.ListAPIView):
    """List dashboard products with search, category, status, sort filters, and summary stats."""
    serializer_class = DashboardProductListSerializer
    permission_classes = [HasAnyGroup('Moderators', 'Admins')]

    def get_queryset(self):
        qs = Product.objects.select_related(
            'category', 'category__parent', 'collection'
        ).defer('description').prefetch_related(
            'variants', 'variants__images'
        ).order_by('-created_at')

        q = self.request.query_params.get('q', '').strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) |
                Q(slug__icontains=q) |
                Q(tags__icontains=q)
            )

        category_id = self.request.query_params.get('category')
        if category_id:
            qs = qs.filter(category_id=category_id)

        status_param = self.request.query_params.get('status')
        if status_param == 'active':
            qs = qs.filter(is_active=True)
        elif status_param == 'draft':
            qs = qs.filter(is_active=False)
        elif status_param == 'featured':
            qs = qs.filter(is_featured=True)
        elif status_param == 'discount':
            qs = qs.filter(discount__isnull=False)

        sort = self.request.query_params.get('sort', '-created_at')
        if sort in ['created_at', '-created_at', 'name', '-name']:
            qs = qs.order_by(sort)

        return qs

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        stats = Product.objects.aggregate(
            total_count=Count('id'),
            active_count=Count('id', filter=Q(is_active=True)),
            draft_count=Count('id', filter=Q(is_active=False)),
            featured_count=Count('id', filter=Q(is_featured=True)),
            discounted_count=Count('id', filter=Q(discount__isnull=False)),
        )
        response.data['stats'] = stats
        return response


class DashboardProductCreateAPIView(APIView):
    """Staff-only endpoint to create a product with variants, sizes, images, and optional discount."""
    permission_classes = [IsStaffUser]

    def post(self, request):
        name = (request.data.get('name') or '').strip()
        if not name:
            return Response({'detail': 'Product name is required.'}, status=status.HTTP_400_BAD_REQUEST)

        thumbnail = request.FILES.get('thumbnail')
        size_chart = request.FILES.get('size_chart')

        try:
            if thumbnail:
                validate_image_file(thumbnail)
            if size_chart:
                validate_image_file(size_chart)

            idx_check = 0
            while f"variant_type_{idx_check}" in request.data:
                variant_imgs = request.FILES.getlist(f"images_{idx_check}")
                if len(variant_imgs) > MAX_VARIANT_IMAGES:
                    raise ValidationError(f"Variant {idx_check + 1} exceeds maximum of {MAX_VARIANT_IMAGES} images.")
                for img in variant_imgs:
                    validate_image_file(img)
                idx_check += 1
        except ValidationError as ve:
            return Response({'detail': f"File upload error: {ve.message}"}, status=status.HTTP_400_BAD_REQUEST)

        tags_raw = request.data.get('tags', '')
        if isinstance(tags_raw, list):
            tags = [str(t).strip() for t in tags_raw if str(t).strip()]
        else:
            tags = [t.strip() for t in str(tags_raw).split(',') if t.strip()]

        product = Product.objects.create(
            name=name,
            description=request.data.get('description', ''),
            is_active=_parse_bool(request.data.get('is_active', True)),
            in_stock=_parse_bool(request.data.get('in_stock', True)),
            is_featured=_parse_bool(request.data.get('is_featured', False)),
            is_new=_parse_bool(request.data.get('is_new', False)),
            category_id=request.data.get('category') or None,
            collection_id=request.data.get('collection') or None,
            tags=tags,
            thumbnail=thumbnail,
            size_chart=size_chart,
        )

        addon_ids = request.data.getlist('addons') if hasattr(request.data, 'getlist') else request.data.get('addons', [])
        if addon_ids:
            product.addons.set(addon_ids)

        if _parse_bool(request.data.get('enable_discount', False)):
            discount_percent = request.data.get('discount_percent')
            discount_start = request.data.get('discount_start')
            discount_end = request.data.get('discount_end')
            if discount_percent and discount_start and discount_end:
                Discount.objects.create(
                    name=(request.data.get('discount_name') or '').strip() or f"{name} Discount",
                    percent=int(discount_percent),
                    start=discount_start,
                    end=discount_end,
                    product=product,
                )

        idx = 0
        while f"variant_type_{idx}" in request.data:
            variant_type = (request.data.get(f"variant_type_{idx}") or '').strip()
            base_price = request.data.get(f"base_price_{idx}") or 0
            stock = request.data.get(f"stock_{idx}") or 0
            if variant_type:
                variant = ProductVariant.objects.create(
                    product=product,
                    variant_type=variant_type,
                    base_price=base_price,
                    stock=stock,
                )
                if _parse_bool(request.data.get(f"has_sizes_{idx}", False)) and hasattr(request.data, 'getlist'):
                    size_names = request.data.getlist(f"size_name_{idx}")
                    size_stocks = request.data.getlist(f"size_stock_{idx}")
                    total_stock = 0
                    has_valid_size = False
                    for s_name, s_stock in zip(size_names, size_stocks):
                        s_name = s_name.strip()
                        if not s_name:
                            continue
                        stk_val = max(0, int(s_stock)) if s_stock else 0
                        ProductVariantSize.objects.create(variant=variant, size=s_name, stock=stk_val)
                        total_stock += stk_val
                        has_valid_size = True
                    if has_valid_size:
                        variant.stock = total_stock
                        variant.save(update_fields=['stock', 'updated_at'])

                images = request.FILES.getlist(f"images_{idx}")
                try:
                    primary_index = int(request.data.get(f"primary_image_{idx}", 0))
                except (ValueError, TypeError):
                    primary_index = 0
                for i, img in enumerate(images):
                    ProductImage.objects.create(variant=variant, image=img, is_primary=(i == primary_index))
            idx += 1

        invalidate_storefront_cache(
            product_slug=product.slug,
            category_id=product.category_id,
            collection_id=product.collection_id,
        )

        return Response(ProductSerializer(product).data, status=status.HTTP_201_CREATED)


class DashboardProductUpdateAPIView(APIView):
    """Staff-only endpoint to update a product, its variants, sizes, images, and discount."""
    permission_classes = [IsStaffUser]

    def patch(self, request, slug):
        product = get_object_or_404(Product, slug=slug)

        thumbnail = request.FILES.get('thumbnail')
        size_chart = request.FILES.get('size_chart')
        try:
            if thumbnail:
                validate_image_file(thumbnail)
                product.thumbnail = thumbnail
            if size_chart:
                validate_image_file(size_chart)
                product.size_chart = size_chart
        except ValidationError as ve:
            return Response({'detail': f"File upload error: {ve.message}"}, status=status.HTTP_400_BAD_REQUEST)

        for field in ('name', 'description'):
            if field in request.data:
                setattr(product, field, request.data[field])
        for bool_field in ('is_active', 'in_stock', 'is_featured', 'is_new'):
            if bool_field in request.data:
                setattr(product, bool_field, _parse_bool(request.data[bool_field]))
        if 'category' in request.data:
            product.category_id = request.data.get('category') or None
        if 'collection' in request.data:
            product.collection_id = request.data.get('collection') or None
        if 'tags' in request.data:
            tags_raw = request.data.get('tags', '')
            if isinstance(tags_raw, list):
                product.tags = [str(t).strip() for t in tags_raw if str(t).strip()]
            else:
                product.tags = [t.strip() for t in str(tags_raw).split(',') if t.strip()]

        product.save()

        if 'addons' in request.data:
            addon_ids = request.data.getlist('addons') if hasattr(request.data, 'getlist') else request.data.get('addons', [])
            product.addons.set(addon_ids)

        if _parse_bool(request.data.get('delete_discount', False)):
            if hasattr(product, 'discount'):
                product.discount.delete()
        elif _parse_bool(request.data.get('enable_discount', False)):
            discount_percent = request.data.get('discount_percent')
            discount_start = request.data.get('discount_start')
            discount_end = request.data.get('discount_end')
            if discount_percent and discount_start and discount_end:
                discount_name = (request.data.get('discount_name') or '').strip() or f"{product.name} Discount"
                if hasattr(product, 'discount'):
                    product.discount.name = discount_name
                    product.discount.percent = int(discount_percent)
                    product.discount.start = discount_start
                    product.discount.end = discount_end
                    product.discount.save()
                else:
                    Discount.objects.create(
                        name=discount_name,
                        percent=int(discount_percent),
                        start=discount_start,
                        end=discount_end,
                        product=product,
                    )

        invalidate_storefront_cache(
            product_slug=product.slug,
            category_id=product.category_id,
            collection_id=product.collection_id,
        )
        return Response(ProductSerializer(product).data, status=status.HTTP_200_OK)


class DashboardProductDestroyAPIView(generics.DestroyAPIView):
    """Staff-only soft-delete product endpoint."""
    queryset = Product.objects.all()
    permission_classes = [IsStaffUser]


class DashboardProductBulkActionAPIView(APIView):
    """Staff-only bulk actions for products (in_stock, out_stock, activate, deactivate, bulk_delete)."""
    permission_classes = [IsStaffUser]

    def post(self, request):
        serializer = ProductBulkActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        product_ids = serializer.validated_data['product_ids']
        action = serializer.validated_data['action']
        products = Product.objects.filter(pk__in=product_ids)
        count = products.count()

        if action == 'in_stock':
            products.update(in_stock=True)
            invalidate_storefront_cache()
        elif action == 'out_stock':
            products.update(in_stock=False)
            invalidate_storefront_cache()
        elif action == 'activate':
            products.update(is_active=True)
            invalidate_storefront_cache()
        elif action == 'deactivate':
            products.update(is_active=False)
            invalidate_storefront_cache()
        elif action == 'bulk_delete':
            for p in products:
                p.delete()

        return Response({'status': 'success', 'count': count, 'action': action}, status=status.HTTP_200_OK)
