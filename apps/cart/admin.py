from django.contrib import admin
from nested_admin import NestedStackedInline, NestedTabularInline, NestedModelAdmin
from .models import Cart, CartItem, CartItemAddOn

class CartItemAddOnInline(NestedStackedInline):
    """
    Allows editing Add-ons directly inside the Cart Item.
    """
    model = CartItemAddOn
    extra = 1

    # fields = ('addon', 'addon_size')
    # Using raw_id_fields if your AddOn list becomes very large
    autocomplete_fields = ['addon']

class CartItemInline(NestedStackedInline):
    """
    Allows editing Cart Items directly inside the Cart.
    """
    model = CartItem
    extra = 0
    inlines = [CartItemAddOnInline]
    fields = (
        'product_variant', 
        'selected_size', 
        'quantity', 
        'customization_note',
        'get_unit_price',
        'get_total_price'
    )
    readonly_fields = ('get_unit_price', 'get_total_price')
    autocomplete_fields = ['product_variant']

    @admin.display(description='Unit Price')
    def get_unit_price(self, obj):
        return obj.unit_price

    @admin.display(description='Total Price')
    def get_total_price(self, obj):
        return obj.total_price

@admin.register(Cart)
class CartAdmin(NestedModelAdmin):
    """
    The main Admin interface for Carts.
    """
    list_display = ('id', 'user', 'session_key', 'total_items_count', 'total_price', 'created_at')
    list_filter = ('created_at', 'updated_at')
    search_fields = ('user__email', 'user__username', 'session_key')
    inlines = [CartItemInline]
    readonly_fields = ('created_at', 'updated_at', 'total_price_display')

    fieldsets = (
        ('Identification', {
            'fields': (('user', 'session_key'),)
        }),
        ('Totals', {
            'fields': ('total_price_display',),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    @admin.display(description='Grand Total')
    def total_price_display(self, obj):
        return f"${obj.total_price}"

    def total_price(self, obj):
        return obj.total_price
    total_price.short_description = 'Total Price'

# Register AddOn in products admin to enable autocomplete if not done already
# admin.site.register(AddOn)