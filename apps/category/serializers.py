from rest_framework import serializers
from .models import Category, Collection


class CategorySerializer(serializers.ModelSerializer):
    image_url = serializers.ReadOnlyField(source='imageURL')

    class Meta:
        model = Category
        fields = ['id', 'name', 'slug', 'is_parent', 'parent', 'image', 'image_url', 'size_chart', 'created_at']


class CollectionSerializer(serializers.ModelSerializer):
    image_url = serializers.ReadOnlyField(source='imageURL')
    mobile_image_url = serializers.ReadOnlyField(source='mobileimageURL')

    class Meta:
        model = Collection
        fields = ['id', 'name', 'slug', 'hero', 'image', 'image_url', 'mobile_image', 'mobile_image_url', 'start_date', 'end_date', 'created_at']
