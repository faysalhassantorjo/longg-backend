from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.html import format_html, mark_safe
from nested_admin import NestedStackedInline, NestedModelAdmin, NestedTabularInline
from .models import Order, OrderItem, OrderItemAddOn, DeliveryCharge, ShippingAddress, OrderStatusHistory


# -----------------------------------------------------------------------------
# Level 3: Order Item Add-Ons
# -----------------------------------------------------------------------------
class OrderItemAddOnInline(NestedStackedInline):
    model = OrderItemAddOn
    extra = 1
    can_delete = False
    readonly_fields = ("addon_name", "addon_price", "addon_size")
    fields = ("addon_name", "addon_price", "addon_size")
    classes = ['collapse']


# -----------------------------------------------------------------------------
# Level 2: Order Items
# -----------------------------------------------------------------------------
class OrderItemInline(NestedStackedInline):
    model = OrderItem
    extra = 0
    can_delete = False
    inlines = [OrderItemAddOnInline]
    readonly_fields = (
        "product_image_thumbnail",
        "product_name",
        "product_price",
        "product_size",
        "quantity",
        "customization_note",
        "item_total_display",
    )
    fields = (
        "product_image_thumbnail",
        "product_name",
        "product_price",
        "product_size",
        "quantity",
        "customization_note",
        "item_total_display"
    )

    @admin.display(description="Variant Image")
    def product_image_thumbnail(self, obj):
        if obj.product_variant:
            primary_img = obj.product_variant.images.filter(is_primary=True).first()
            if not primary_img:
                primary_img = obj.product_variant.images.first()

            if primary_img and primary_img.image:
                return format_html('<img src="{}" style="width: 80px; height: auto; border-radius: 4px;" />', primary_img.image.url)
        return "No Image"

    @admin.display(description="Line Total")
    def item_total_display(self, obj):
        return f"{obj.item_total_price} ৳"

    def has_add_permission(self, request, obj=None):
        return False


# -----------------------------------------------------------------------------
# Level 1.5: Shipping Address Inline
# -----------------------------------------------------------------------------
class ShippingAddressInline(NestedStackedInline):
    model = ShippingAddress
    can_delete = False
    extra = 0
    fields = ("name", "phone", "email", "division", "district", "upazila", "area", "instructions", "location", "delivery_charge")


class OrderStatusHistoryInline(NestedTabularInline):
    model = OrderStatusHistory
    extra = 0
    can_delete = False
    readonly_fields = ("from_status", "to_status", "changed_by", "changed_at", "notes")
    classes = ['collapse']


# -----------------------------------------------------------------------------
# Level 1: Orders (Master Admin)
# -----------------------------------------------------------------------------
class OrderAdminForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        if self.instance and self.instance.pk:
            try:
                old_status = Order.objects.get(pk=self.instance.pk).status
            except Order.DoesNotExist:
                old_status = None
            new_status = cleaned.get('status')
            if old_status and new_status and new_status != old_status:
                allowed = Order.ALLOWED_TRANSITIONS.get(old_status, set())
                if new_status not in allowed:
                    raise forms.ValidationError(
                        f"Invalid status transition: {old_status} → {new_status}."
                    )
        return cleaned


@admin.register(Order)
class OrderAdmin(NestedModelAdmin):
    form = OrderAdminForm
    list_display = (
        "order_id",
        "customer_info",
        "colored_status",
        "items_summary",
        "total_payable_display",
        "created_at",
    )
    list_filter = ("status", "source", "created_at", "shipping_address__location")
    search_fields = ("order_id", "uuid", "shipping_address__phone", "shipping_address__name", "user__username")
    ordering = ("-created_at",)

    readonly_fields = ("order_id", "created_at", "updated_at", "total_payable_display", "total_amount")
    fieldsets = (
        ("Order Status", {
            "fields": ("order_id", "status", "source", "total_payable_display", "total_amount", "notes", "order_notes", "created_at", "updated_at"),
            "description": "Order lifecycle and status tracking."
        }),
        ("Customer Context", {
            "fields": ("user", "session_key", "created_by"),
            "classes": ("collapse",),
        }),
    )

    inlines = [OrderItemInline, ShippingAddressInline, OrderStatusHistoryInline]

    def save_model(self, request, obj, form, change):
        obj._changed_by_user = request.user
        super().save_model(request, obj, form, change)

    @admin.display(description="Customer")
    def customer_info(self, obj):
        try:
            addr = obj.shipping_address
            return format_html("<b>{}</b><br><small>{}</small>", addr.name, addr.phone)
        except (ShippingAddress.DoesNotExist, AttributeError):
            return obj.user.username if obj.user else "Guest"

    @admin.display(description="Status")
    def colored_status(self, obj):
        colors = {
            "pending": "#f39c12",
            "processing": "#9b59b6",
            "confirmed": "#2ecc71",
            "delivered": "#27ae60",
            "cancelled": "#e74c3c",
        }
        color = colors.get(obj.status, "black")
        return format_html(
            '<span style="background: {}; color: white; padding: 3px 10px; border-radius: 12px; font-weight: bold; font-size: 10px; text-transform: uppercase;">{}</span>',
            color, obj.status
        )

    @admin.display(description="Payable")
    def total_payable_display(self, obj):
        return f"{obj.total_payable} ৳"

    @admin.display(description="Items")
    def items_summary(self, obj):
        items = obj.items.all()
        if not items:
            return "Empty Order"

        lines = []
        for item in items:
            lines.append(format_html("• <b>{}</b> x {}", item.product_name, item.quantity))
            for addon in item.addons.all():
                lines.append(format_html("&nbsp;&nbsp;&nbsp;<small>+ {} ({} ৳)</small>", addon.addon_name, addon.addon_price))

        return mark_safe("<br>".join(lines))

    actions = ["mark_processing", "mark_confirmed", "mark_delivered", "mark_cancelled"]

    def _apply_status(self, request, queryset, new_status, label):
        updated, failed = 0, 0
        for order in queryset:
            order._changed_by_user = request.user
            order.status = new_status
            try:
                with transaction.atomic():
                    order.save()
                updated += 1
            except ValidationError as e:
                failed += 1
                self.message_user(
                    request,
                    f"Order {order.order_id}: {'; '.join(e.messages)}",
                    level=messages.ERROR,
                )
        if updated:
            self.message_user(request, f"{updated} order(s) marked as {label}.", level=messages.SUCCESS)
        if failed:
            self.message_user(request, f"{failed} order(s) could not be updated (invalid transition).", level=messages.WARNING)

    @admin.action(description="Mark as Processing")
    def mark_processing(self, request, queryset):
        self._apply_status(request, queryset, "processing", "processing")

    @admin.action(description="Mark as Confirmed")
    def mark_confirmed(self, request, queryset):
        self._apply_status(request, queryset, "confirmed", "confirmed")

    @admin.action(description="Mark as Delivered")
    def mark_delivered(self, request, queryset):
        self._apply_status(request, queryset, "delivered", "delivered")

    @admin.action(description="Mark as Cancelled")
    def mark_cancelled(self, request, queryset):
        self._apply_status(request, queryset, "cancelled", "cancelled")


@admin.register(OrderStatusHistory)
class OrderStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("order", "from_status", "to_status", "changed_by", "changed_at", "notes")
    list_filter = ("to_status", "changed_at")
    search_fields = ("order__order_id", "changed_by__username", "notes")
    readonly_fields = ("order", "from_status", "to_status", "changed_by", "changed_at", "notes")


@admin.register(DeliveryCharge)
class DeliveryChargeAdmin(admin.ModelAdmin):
    list_display = ("location", "charge")
    list_editable = ("charge",)
