from django.contrib import admin
from .models import Profile, FavoriteProduct


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'phone', 'city', 'created_at')
    search_fields = ('user__username', 'user__email', 'phone', 'city')
    list_filter = ('created_at',)


@admin.register(FavoriteProduct)
class FavoriteProductAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'product', 'created_at')
    search_fields = ('user__username', 'product__name')
    list_filter = ('created_at',)
