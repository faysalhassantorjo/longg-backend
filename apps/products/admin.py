from django.contrib import admin
from django.utils.html import format_html
from .models import Product, ProductVariant, ProductVariantSize, Discount, ProductImage, AddOn, ProductPriceHistory
import nested_admin

# --- INLINES ---

class ProductImageInline(nested_admin.NestedStackedInline):
    model = ProductImage
    extra = 0
    readonly_fields = ('image_preview',)

    def image_preview(self, obj):
        if obj.image:
            return format_html('<img src="{}" style="width: 50px; height: auto; border-radius: 5px;" />', obj.image.url)
        return "No Image"


class DiscountInline(nested_admin.NestedStackedInline):
    model = Discount
    extra = 0  # Only show if a discount exists
    can_delete = True


class AddOnInline(nested_admin.NestedStackedInline):
    model = AddOn
    extra = 1


class ProductPriceHistoryInline(nested_admin.NestedStackedInline):
    model = ProductPriceHistory
    extra = 0
    can_delete = False
    readonly_fields = ('old_price', 'new_price', 'changed_by', 'changed_at')
    classes = ['collapse']


class ProductVariantSizeInline(nested_admin.NestedTabularInline):
    model = ProductVariantSize
    extra = 1
    fields = ('size', 'stock')


class ProductVariantInline(nested_admin.NestedStackedInline):
    model = ProductVariant
    extra = 0
    inlines = [ProductVariantSizeInline, ProductImageInline, ProductPriceHistoryInline]


# --- MAIN ADMIN MODELS ---

@admin.register(Product)
class ProductAdmin(nested_admin.NestedModelAdmin):
    list_display = ('product_image', 'name', 'category', 'collection', 'in_stock', 'variant_count', 'total_stock', 'created_at')
    list_filter = ('in_stock', 'category', 'collection')
    readonly_fields = ('created_at',)
    search_fields = ('name', 'description')
    prepopulated_fields = {'slug': ('name',)}
    inlines = [ProductVariantInline, DiscountInline]

    fieldsets = (
        ('Product Information', {
            'fields': ('name', 'slug', 'description', 'is_active', 'is_featured', 'in_stock', 'is_new',
                       'category', 'collection', 'addons', 'size_chart', "thumbnail", 'tags', 'created_at')
        }),
    )

    def variant_count(self, obj):
        return obj.variants.count()
    variant_count.short_description = "Variants"

    def product_image(self, obj):
        variant = obj.variants.first()
        if variant and variant.images.first():
            image = variant.images.last().image.url
            return format_html(
                '<img src="{}" width="auto" height="50" style="border-radius:5px;"  />',
                image
            )
        return "No Image"

    def total_stock(self, obj):
        from django.db.models import Sum
        return obj.variants.aggregate(Sum('stock'))['stock__sum'] or 0


@admin.register(ProductVariant)
class ProductVariantAdmin(nested_admin.NestedModelAdmin):
    list_display = ('product', 'variant_type', 'base_price', 'get_final_price', 'stock', 'discount_status')
    list_editable = ('base_price', 'stock')
    inlines = [ProductVariantSizeInline, ProductImageInline, ProductPriceHistoryInline]
    search_fields = ('product__name', 'variant_type')

    def save_model(self, request, obj, form, change):
        obj._changed_by_user = request.user
        super().save_model(request, obj, form, change)

    def get_final_price(self, obj):
        return f"{obj.price} ৳"
    get_final_price.short_description = "Price After Discount"

    def discount_status(self, obj):
        if hasattr(obj.product, 'discount') and obj.product.discount and obj.product.discount.is_active:
            return format_html('<b style="color: green;">{}% Off</b>', obj.product.discount.percent)
        return "No Active Discount"


@admin.register(AddOn)
class AddOnAdmin(nested_admin.NestedModelAdmin):
    list_display = ('name', 'price', 'is_active')
    list_editable = ('price', 'is_active')


@admin.register(ProductPriceHistory)
class ProductPriceHistoryAdmin(admin.ModelAdmin):
    list_display = ('variant', 'old_price', 'new_price', 'changed_by', 'changed_at')
    list_filter = ('changed_at',)
    search_fields = ('variant__product__name', 'variant__variant_type')
    readonly_fields = ('variant', 'old_price', 'new_price', 'changed_by', 'changed_at')
