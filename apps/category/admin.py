from django.contrib import admin
from .models import Category, Collection


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'parent')
    prepopulated_fields = {'slug': ('name',)}


@admin.register(Collection)
class CollectionAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'hero', 'start_date', 'end_date')
    list_filter = ('hero', 'start_date', 'end_date')
    search_fields = ('name',)
    prepopulated_fields = {'slug': ('name',)}
    date_hierarchy = 'start_date'

    fieldsets = (
        (None, {
            'fields': ('name', 'slug', 'hero', 'image', 'mobile_image')
        }),
        ('Date Range', {
            'fields': ('start_date', 'end_date'),
            'classes': ('collapse',),
        }),
    )