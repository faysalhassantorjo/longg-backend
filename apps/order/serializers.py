import re
from django.core.validators import EmailValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from .models import Order, OrderItem, OrderItemAddOn, OrderStatusHistory, DeliveryCharge, ShippingAddress


class DeliveryChargeSerializer(serializers.ModelSerializer):
    location_display = serializers.CharField(source='get_location_display', read_only=True)

    class Meta:
        model = DeliveryCharge
        fields = ['id', 'location', 'location_display', 'charge']


class ShippingAddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShippingAddress
        fields = [
            'id', 'name', 'phone', 'email', 'division',
            'district', 'upazila', 'area', 'location',
            'delivery_charge', 'instructions'
        ]


class CheckoutInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    phone = serializers.CharField(max_length=15)
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    division = serializers.CharField(required=False, allow_blank=True, max_length=100, default='')
    district = serializers.CharField(required=False, allow_blank=True, max_length=100, default='')
    upazila = serializers.CharField(required=False, allow_blank=True, max_length=100, default='')
    area = serializers.CharField()
    instructions = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    delivery_zone = serializers.CharField(required=False, allow_blank=True, default='')
    payment_method = serializers.ChoiceField(
        choices=Order.PAYMENT_METHOD_CHOICES, default='cod', required=False
    )

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError('Full name must be at least 2 characters long.')
        return value

    def validate_phone(self, value):
        value = value.strip()
        if not re.match(r'^01[3-9]\d{8}$', value):
            raise serializers.ValidationError('Invalid Bangladesh phone number. Format must be 01XXXXXXXXX (11 digits).')
        return value

    def validate_email(self, value):
        if value:
            value = value.strip()
            try:
                EmailValidator()(value)
            except DjangoValidationError:
                raise serializers.ValidationError('Invalid email address format.')
        return value

    def validate_area(self, value):
        value = value.strip()
        if len(value) < 5:
            raise serializers.ValidationError('Please provide a complete delivery address (at least 5 characters).')
        return value


class OrderItemAddOnSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItemAddOn
        fields = ['id', 'addon', 'addon_name', 'addon_price', 'addon_size']


class OrderItemSerializer(serializers.ModelSerializer):
    addons = OrderItemAddOnSerializer(many=True, read_only=True)
    item_total_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = [
            'id', 'product_variant', 'product_name', 'product_price',
            'product_size', 'customization_note', 'quantity',
            'item_total_price', 'addons'
        ]


class OrderStatusHistorySerializer(serializers.ModelSerializer):
    changed_by_username = serializers.CharField(source='changed_by.username', read_only=True, default=None)

    class Meta:
        model = OrderStatusHistory
        fields = ['id', 'from_status', 'to_status', 'changed_by_username', 'changed_at', 'notes']


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    shipping_address = ShippingAddressSerializer(read_only=True)
    status_history = OrderStatusHistorySerializer(many=True, read_only=True)
    order_total = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    total_payable = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    items_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'uuid', 'order_id', 'user', 'status',
            'total_amount', 'total_payable_amount', 'order_total', 'total_payable',
            'items_count', 'notes', 'order_notes', 'source', 'coupon_code',
            'payment_method', 'payment_status',
            'shipping_address', 'items', 'status_history', 'created_at', 'updated_at'
        ]
