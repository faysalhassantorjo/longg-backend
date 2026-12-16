from rest_framework import serializers
from .models import Product, ProductVariant, ProductVariantSize, ProductImage, Discount, AddOn


class AddOnSerializer(serializers.ModelSerializer):
    class Meta:
        model = AddOn
        fields = '__all__'


class ProductImageSerializer(serializers.ModelSerializer):
    image_url = serializers.ReadOnlyField(source='imageURL')

    class Meta:
        model = ProductImage
        fields = ['id', 'variant', 'image', 'image_url', 'is_primary']


class ProductVariantSizeSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductVariantSize
        fields = ['id', 'size', 'stock', 'stock_status']


class ProductVariantSerializer(serializers.ModelSerializer):
    images = ProductImageSerializer(many=True, read_only=True)
    sizes = ProductVariantSizeSerializer(many=True, read_only=True)
    has_sizes = serializers.SerializerMethodField()

    def get_has_sizes(self, obj):
        return any(not s.deleted_at for s in obj.sizes.all()) if hasattr(obj, 'sizes') else False

    class Meta:
        model = ProductVariant
        fields = [
            'id', 'variant_type', 'base_price', 'price', 'stock',
            'stock_status', 'has_sizes', 'sizes', 'images', 'get_variant_type_display'
        ]


class DiscountSerializer(serializers.ModelSerializer):
    class Meta:
        model = Discount
        fields = ['id', 'name', 'percent', 'start', 'end', 'is_active']


class ProductBasicSerializer(serializers.ModelSerializer):
    variants = ProductVariantSerializer(many=True, read_only=True)
    display_image = serializers.SerializerMethodField()
    display_price = serializers.SerializerMethodField()
    stock_status = serializers.ReadOnlyField()
    total_stock = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = ['id', 'name', 'slug', 'variants', 'display_image', 'display_price', 'stock_status', 'total_stock']

    def get_display_image(self, obj):
        try:
            return obj.thumbnailURL
        except Exception:
            return ""

    def get_display_price(self, obj):
        try:
            return obj.variants.all()[0].price
        except IndexError:
            return None


class ProductSerializer(serializers.ModelSerializer):
    variants = ProductVariantSerializer(many=True, read_only=True)
    discount = DiscountSerializer(read_only=True)
    addons = AddOnSerializer(many=True, read_only=True)
    related_products = serializers.SerializerMethodField()
    display_image = serializers.SerializerMethodField()
    stock_status = serializers.ReadOnlyField()
    total_stock = serializers.ReadOnlyField()
    get_size_chart = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = [
            'id', 'variants', 'discount', 'addons', 'name', 'slug',
            'description', 'tags', 'is_active', 'in_stock', 'is_featured', 'is_new',
            'get_size_chart', 'category', 'collection', 'related_products',
            'display_image', 'stock_status', 'total_stock', 'created_at'
        ]

    def get_display_image(self, obj):
        for variant in obj.variants.all():
            for image in variant.images.all():
                return image.imageURL
        return obj.thumbnailURL or ""

    def get_related_products(self, obj):
        if not obj.tags:
            return []
        from django.conf import settings
        from django.db.models import Q
        qs = Product.objects.filter(is_active=True).exclude(id=obj.id)
        if 'postgresql' in settings.DATABASES['default']['ENGINE']:
            qs = qs.filter(tags__overlap=obj.tags)
        else:
            tag_query = Q()
            for tag in obj.tags:
                tag_query |= Q(tags__icontains=tag)
            qs = qs.filter(tag_query)
        related_products = qs.prefetch_related('variants')[:4]
        return ProductBasicSerializer(related_products, many=True).data
