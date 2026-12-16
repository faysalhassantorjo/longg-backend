from rest_framework import serializers
from apps.category.models import Category, Collection
from apps.products.models import Product


class CoreCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'slug', 'image', 'is_parent', 'parent']


class CoreProductSerializer(serializers.ModelSerializer):
    price = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()
    stock_status = serializers.ReadOnlyField()
    total_stock = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = ['id', 'name', 'slug', 'image', 'price', 'stock_status', 'total_stock']

    def get_price(self, obj):
        try:
            return obj.variants.all()[0].price
        except IndexError:
            return None

    def get_image(self, obj):
        try:
            variant = obj.variants.all()[0]
            image = variant.images.all()[0]
            return image.image.url
        except (IndexError, Exception):
            return obj.thumbnailURL or ""


class CoreCollectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Collection
        fields = ['id', 'name', 'slug', 'image', 'mobile_image', 'hero']


class CategoryProductSerializer(serializers.ModelSerializer):
    products = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ['id', 'name', 'slug', 'image', 'products']

    def get_products(self, obj):
        products = obj.products.filter(is_active=True)[:10]
        return CoreProductSerializer(products, many=True).data


class HomeSerializer(serializers.Serializer):
    collections = CoreCollectionSerializer(many=True)
    categories = CoreCategorySerializer(many=True)
    parent_categories = CoreCategorySerializer(many=True)
    new_arrivals = CoreProductSerializer(many=True)
    featured_products = CoreProductSerializer(many=True)
    categories_with_products = CategoryProductSerializer(many=True)
