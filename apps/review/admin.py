from django.contrib import admin
from .models import ReviewPost, ReviewMedia, ReviewLike

@admin.register(ReviewPost)
class ReviewPostAdmin(admin.ModelAdmin):
    list_display = ['id', 'user', 'product', 'post_type', 'user_type', 'media_source', 'likes_count', 'created_at']
    list_filter = ['post_type', 'user_type', 'media_source', 'created_at']
    search_fields = ['user__username', 'product__name', 'review']
    readonly_fields = ['likes_count', 'created_at', 'updated_at']
    fieldsets = (
        ('Basic Information', {
            'fields': ('user', 'product', 'user_type', 'post_type')
        }),
        ('Content', {
            'fields': ('review',)
        }),
        ('Media', {
            'fields': ('media_source', 'youtube_video_url')
        }),
        ('Order Information', {
            'fields': ('order_item', 'order_id')
        }),
        ('Metadata', {
            'fields': ('likes_count', 'created_at', 'updated_at', 'deleted_at', 'deleted_by'),
            'classes': ('collapse',)
        }),
    )

@admin.register(ReviewMedia)
class ReviewMediaAdmin(admin.ModelAdmin):
    list_display = ['id', 'review', 'media_type', 'created_at']
    list_filter = ['media_type', 'created_at']
    search_fields = ['review__review']

@admin.register(ReviewLike)
class ReviewLikeAdmin(admin.ModelAdmin):
    list_display = ['id', 'review', 'user', 'fingerprint', 'created_at']
    list_filter = ['created_at']
    search_fields = ['user__username', 'review__review']
