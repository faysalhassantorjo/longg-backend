from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from rest_framework import serializers

from apps.order.models import Order
from apps.order.serializers import OrderSerializer
from apps.products.models import Product
from apps.products.serializers import ProductBasicSerializer

User = get_user_model()


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ['id', 'name', 'codename', 'content_type']
        read_only_fields = ['id', 'content_type']


class GroupSerializer(serializers.ModelSerializer):
    permissions = PermissionSerializer(many=True, read_only=True)
    permission_ids = serializers.PrimaryKeyRelatedField(
        queryset=Permission.objects.all(),
        many=True,
        write_only=True,
        required=False,
        source='permissions',
    )
    user_count = serializers.IntegerField(source='user_set.count', read_only=True)

    class Meta:
        model = Group
        fields = ['id', 'name', 'permissions', 'permission_ids', 'user_count']

    def validate_name(self, value):
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError('Group name is required.')
        qs = Group.objects.filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('A group with this name already exists.')
        return value


class UserGroupSerializer(serializers.ModelSerializer):
    groups = GroupSerializer(many=True, read_only=True)

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'is_staff', 'groups']


class AssignGroupSerializer(serializers.Serializer):
    groups = serializers.PrimaryKeyRelatedField(
        queryset=Group.objects.all(),
        many=True,
        required=True,
    )


class DashboardOrderListSerializer(OrderSerializer):
    class Meta(OrderSerializer.Meta):
        fields = OrderSerializer.Meta.fields


class OrderStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Order.ORDER_STATUS)


class DashboardProductListSerializer(ProductBasicSerializer):
    is_active = serializers.BooleanField(read_only=True)
    in_stock = serializers.BooleanField(read_only=True)
    is_featured = serializers.BooleanField(read_only=True)
    category_name = serializers.CharField(source='category.name', read_only=True, default=None)

    class Meta(ProductBasicSerializer.Meta):
        fields = ProductBasicSerializer.Meta.fields + [
            'is_active', 'in_stock', 'is_featured', 'category', 'category_name', 'created_at'
        ]


class ProductBulkActionSerializer(serializers.Serializer):
    ACTION_CHOICES = ('in_stock', 'out_stock', 'activate', 'deactivate', 'bulk_delete')
    product_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
    action = serializers.ChoiceField(choices=ACTION_CHOICES)


class SoftDeleteBulkActionSerializer(serializers.Serializer):
    MODEL_CHOICES = ('order', 'product', 'cart')
    ACTION_CHOICES = ('restore', 'hard_delete')
    model_type = serializers.ChoiceField(choices=MODEL_CHOICES)
    selected_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
    action = serializers.ChoiceField(choices=ACTION_CHOICES)
