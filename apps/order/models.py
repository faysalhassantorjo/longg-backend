from decimal import Decimal
import secrets
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from apps.products.models import AddOn, ProductVariant
from config.abstract_model import BaseModel


def generate_order_id():
    """Generate a more secure and unique order ID using secrets module."""
    return f"{secrets.token_hex(6).upper()}"


class Order(BaseModel):
    ORDER_STATUS = (
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('processing', 'Processing'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled'),
    )

    MIN_ORDER_VALUE = Decimal('100.00')

    PAYMENT_METHOD_CHOICES = (
        ('cod', 'Cash on Delivery'),
        ('bkash', 'bKash'),
        ('sslcommerz', 'SSLCommerz'),
        ('card', 'Card'),
    )
    PAYMENT_STATUS_CHOICES = (
        ('unpaid', 'Unpaid'),
        ('paid', 'Paid'),
        ('refunded', 'Refunded'),
        ('failed', 'Failed'),
    )

    # Allowed status transitions. Same-status saves are always permitted.
    ALLOWED_TRANSITIONS = {
        'pending': {'confirmed', 'processing', 'cancelled'},
        'confirmed': {'processing', 'delivered', 'cancelled'},
        'processing': {'delivered', 'cancelled'},
        'delivered': {'cancelled'},
        'cancelled': {'pending'},
    }

    order_id = models.CharField(max_length=20, default=generate_order_id, unique=True)

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    session_key = models.CharField(max_length=40, null=True, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=ORDER_STATUS, default='pending')

    # Stored fields for performance - calculated on save
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text="Total price of items only")
    total_payable_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text="Grand total including delivery charge")

    # Additional fields for order management
    notes = models.TextField(blank=True, help_text="Internal admin notes")
    order_notes = models.TextField(blank=True, help_text="Customer delivery notes / instructions")
    source = models.CharField(max_length=20, default='web', help_text="Order source (web, mobile, admin)")
    coupon_code = models.CharField(max_length=50, null=True, blank=True)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='cod')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='unpaid')
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_orders'
    )

    @property
    def order_total(self):
        """Total price of items only. Returns stored value or calculates if not set."""
        if self.total_amount:
            return self.total_amount
        return sum(item.item_total_price for item in self.items.all())

    @property
    def total_payable(self):
        """Grand total including delivery charge. Returns stored value or calculates if not set."""
        if self.total_payable_amount:
            return self.total_payable_amount
        charge = Decimal('0.00')
        if hasattr(self, 'shipping_address'):
            charge = self.shipping_address.delivery_charge
        return self.order_total + charge

    @property
    def items_count(self):
        """Total count of distinct line items in the order."""
        return self.items.count()

    def calculate_totals(self):
        """Calculate and return totals without saving."""
        if hasattr(self, '_prefetched_objects_cache') and 'items' in self._prefetched_objects_cache:
            items = self.items.all()
        else:
            items = self.items.prefetch_related('addons').all()
        items_total = sum(item.item_total_price for item in items)
        delivery_charge = Decimal('0.00')
        if hasattr(self, 'shipping_address'):
            delivery_charge = self.shipping_address.delivery_charge
        return items_total, items_total + delivery_charge

    def clean(self):
        super().clean()
        if self.total_payable_amount and self.total_payable_amount < self.MIN_ORDER_VALUE:
            raise ValidationError(f"Minimum order value is {self.MIN_ORDER_VALUE} ৳")

    def save(self, *args, **kwargs):
        """Calculate and store totals and track status changes on save."""
        is_new = self.pk is None
        old_status = None
        if not is_new:
            try:
                old_status = Order.objects.get(pk=self.pk).status
            except Order.DoesNotExist:
                pass

        # Calculate totals if order already exists in DB and has items
        if self.pk and (self.items.exists() or OrderItem.objects.filter(order=self).exists()):
            items_total, grand_total = self.calculate_totals()
            self.total_amount = items_total
            self.total_payable_amount = grand_total

        if self.total_payable_amount and self.total_payable_amount < self.MIN_ORDER_VALUE:
            raise ValidationError(f"Minimum order value is {self.MIN_ORDER_VALUE} ৳")

        # Validate status transitions BEFORE persisting anything.
        if old_status and old_status != self.status:
            allowed = self.ALLOWED_TRANSITIONS.get(old_status, set())
            if self.status not in allowed:
                raise ValidationError(
                    f"Invalid order status transition: {old_status} → {self.status}."
                )

        super().save(*args, **kwargs)

        # Audit trail tracking & stock sync
        if is_new:
            OrderStatusHistory.objects.create(
                order=self,
                from_status=None,
                to_status=self.status,
                changed_by=getattr(self, '_changed_by_user', None),
                notes="Order placed"
            )
        elif old_status and old_status != self.status:
            OrderStatusHistory.objects.create(
                order=self,
                from_status=old_status,
                to_status=self.status,
                changed_by=getattr(self, '_changed_by_user', None)
            )

            # Stock replenishment when order is cancelled
            if old_status != 'cancelled' and self.status == 'cancelled':
                for item in self.items.all():
                    if item.product_variant:
                        if item.product_size and item.product_variant.sizes.filter(size=item.product_size).exists():
                            s_obj = item.product_variant.sizes.filter(size=item.product_size).first()
                            s_obj.stock += item.quantity
                            s_obj.save(update_fields=['stock', 'updated_at'])
                        else:
                            item.product_variant.stock += item.quantity
                            item.product_variant.save(update_fields=['stock', 'updated_at'])
            # Stock deduction if cancelled order is reinstated
            elif old_status == 'cancelled' and self.status != 'cancelled':
                for item in self.items.all():
                    if item.product_variant:
                        if item.product_size and item.product_variant.sizes.filter(size=item.product_size).exists():
                            s_obj = item.product_variant.sizes.filter(size=item.product_size).first()
                            s_obj.stock = max(0, s_obj.stock - item.quantity)
                            s_obj.save(update_fields=['stock', 'updated_at'])
                        else:
                            item.product_variant.stock = max(0, item.product_variant.stock - item.quantity)
                            item.product_variant.save(update_fields=['stock', 'updated_at'])

    def __str__(self):
        return f"Order {self.order_id} - {self.status}"

    class Meta:
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['order_id']),
            models.Index(fields=['session_key']),
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['user', 'status']),
            models.Index(fields=['user', 'status', 'created_at']),
        ]


class OrderStatusHistory(BaseModel):
    """Track all status changes for audit trail and analytics."""
    order = models.ForeignKey(Order, related_name='status_history', on_delete=models.CASCADE)
    from_status = models.CharField(max_length=20, null=True, blank=True)
    to_status = models.CharField(max_length=20)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='status_changes'
    )
    changed_at = models.DateTimeField(auto_now=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-changed_at']
        indexes = [
            models.Index(fields=['order', 'changed_at']),
            models.Index(fields=['to_status', 'changed_at']),
        ]

    def __str__(self):
        return f"{self.order.order_id}: {self.from_status or 'New'} → {self.to_status}"


class OrderItem(BaseModel):
    order = models.ForeignKey(Order, related_name='items', on_delete=models.CASCADE)
    product_variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    product_name = models.CharField(max_length=255)
    product_price = models.DecimalField(max_digits=10, decimal_places=2)
    product_size = models.CharField(max_length=50, null=True, blank=True)
    customization_note = models.TextField(null=True, blank=True)
    quantity = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"

    @property
    def item_total_price(self):
        addons_total = sum(
            addon.addon_price for addon in self.addons.all()
        )
        return (self.product_price + addons_total) * self.quantity


class OrderItemAddOn(BaseModel):
    order_item = models.ForeignKey(
        OrderItem,
        related_name='addons',
        on_delete=models.CASCADE
    )
    addon = models.ForeignKey(
        AddOn,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    addon_name = models.CharField(max_length=255)
    addon_price = models.DecimalField(max_digits=10, decimal_places=2)
    addon_size = models.CharField(max_length=10, null=True, blank=True)

    def __str__(self):
        return self.addon_name


class DeliveryCharge(BaseModel):
    LOCATION_CHOICES = (
        ('inside_dhaka', 'Inside Dhaka'),
        ('outside_dhaka', 'Outside Dhaka'),
    )
    location = models.CharField(max_length=20, choices=LOCATION_CHOICES, unique=True)
    charge = models.DecimalField(max_digits=10, decimal_places=2, default=80)

    def __str__(self):
        return f"{self.get_location_display()}: {self.charge} ৳"


class ShippingAddress(BaseModel):
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name='shipping_address')
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=15)
    email = models.EmailField(null=True, blank=True)
    division = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    upazila = models.CharField(max_length=100)
    area = models.TextField()
    location = models.CharField(max_length=20, default='inside_dhaka')
    delivery_charge = models.DecimalField(max_digits=10, decimal_places=2, default=80)
    instructions = models.TextField(blank=True, null=True, help_text="Special delivery instructions")

    def __str__(self):
        return f"Address for Order {self.order.order_id}"
