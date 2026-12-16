from rest_framework import serializers
from .models import Cart, CartItem, CartItemAddOn


class CartItemAddOnSerializer(serializers.ModelSerializer):
    addon_name = serializers.CharField(source='addon.name', read_only=True)
    addon_price = serializers.DecimalField(source='addon.price', max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = CartItemAddOn
        fields = ['id', 'addon', 'addon_name', 'addon_price', 'addon_size', 'price_at_addition']


class CartItemSerializer(serializers.ModelSerializer):
    cart_item_addons = CartItemAddOnSerializer(many=True, read_only=True)
    product_name = serializers.CharField(source='product_variant.product.name', read_only=True)
    unit_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    total_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = CartItem
        fields = [
            'id', 'product_variant', 'product_name', 'selected_size',
            'quantity', 'customization_note', 'unit_price', 'total_price',
            'cart_item_addons'
        ]


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)
    total_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    total_items_count = serializers.IntegerField(read_only=True)
    distinct_items_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Cart
        fields = [
            'id', 'user', 'status', 'expires_at',
            'total_price', 'total_items_count', 'distinct_items_count',
            'items', 'created_at'
        ]
