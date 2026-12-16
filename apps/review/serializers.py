from rest_framework import serializers
from .models import ReviewPost, ReviewMedia
from apps.products.models import Product, ProductVariant, ProductImage
from django.contrib.auth import get_user_model
from django.utils import timezone
from .services import get_visitor_id
import re


User = get_user_model()

class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ['imageURL']

class ProductSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()
    class Meta:
        model = Product
        fields = ['name', 'slug', 'image','price']
    
    def get_image(self, obj):

        variants = getattr(obj, 'prefetched_variants', None)

        if not variants:
            return ""
        

        images = getattr(variants[0], 'primary_images', [])
        
        if images:
            return images[0].imageURL
        
        return ""
        
    def get_price(self, obj):
        variants = getattr(obj, 'prefetched_variants',None)
        if not variants:
            return ""
        price = variants[0].price
        return price
        
class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['username']

class ReviewMediaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReviewMedia
        fields = [ 'media_type','file']

class ReviewListSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()
    product = ProductSerializer()
    media = serializers.SerializerMethodField()
    created_at = serializers.SerializerMethodField()
    liked = serializers.SerializerMethodField()
    class Meta:
        model = ReviewPost
        fields = [
            'id',
            'user',
            'product',
            'review',
            'media',
            'user_type',
            'post_type',
            'order_id',
            'likes_count',
            'created_at',
            'liked',
            'media_source',
            'youtube_video_url'
        ]

    def get_youtube_video_id(self, url):
        """Extract YouTube video ID from various URL formats including Shorts"""
        if not url:
            return None

        patterns = [
            r'(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/)([^&\n?]+)',
            r'youtube\.com\/watch\?.*v=([^&\n?]+)',
            r'youtube\.com\/shorts\/([^&\n?]+)',  # YouTube Shorts
        ]

        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)

        return None
    
    def get_created_at(self, obj):
        return obj.created_at.strftime("%d %b %Y")

    def get_user(self, obj):
        return {
            'id': obj.user.id,
            'user_type': obj.user_type,
            "username": obj.user.username
        }
    
    def get_media(self, obj):
        if obj.media_source == 'youtube' and obj.youtube_video_url:
            # Return YouTube URL as a video media item with video ID
            video_id = self.get_youtube_video_id(obj.youtube_video_url)
            return {
                'media_list': [{
                    'media_type': 'youtube',
                    'file': obj.youtube_video_url,
                    'youtube_video_id': video_id
                }],
                'media_count': 1,
            }

        qs = obj.media.all()
        media = ReviewMediaSerializer(qs, many=True).data
        media_count = len(media)
        return {
            'media_list': media,
            'media_count': media_count,
        }
        
    def get_liked(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            return obj.likes.filter(user=request.user).exists()
        elif request:
            visitor_id = get_visitor_id(request)
            return obj.likes.filter(fingerprint=visitor_id).exists()
        else:
            return False
            