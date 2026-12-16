from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator
from django.utils import timezone
from apps.products.models import AddOn, ProductVariant
from decimal import Decimal
import logging

from config.abstract_model import BaseModel

logger = logging.getLogger(__name__)

class Cart(BaseModel):
    """
    Handles both authenticated users and guest sessions.
    Maintains status to allow cart retention and historical audit.
    """
    STATUS_CHOICES = (
        ('active', 'Active'),
        ('used', 'Used'),
        ('expired', 'Expired'),
    )

    MAX_ITEMS = 50  # Maximum unique items in cart

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='carts'
    )
    session_key = models.CharField(max_length=40, null=True, blank=True, db_index=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='active',
        db_index=True
    )
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['session_key', 'status']),
            models.Index(fields=['expires_at']),
        ]

    def __str__(self):
        return f"Cart ({self.user or self.session_key}) - {self.status}"

    def is_expired(self):
        return bool(self.expires_at and timezone.now() > self.expires_at)

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timezone.timedelta(days=7)
        super().save(*args, **kwargs)

    @classmethod
    def merge_guest_cart(cls, session_key, user):
        """
        Merge guest cart items into authenticated user's active cart.
        """
        if not session_key or not user or not user.is_authenticated:
            return None

        guest_cart = cls.objects.filter(session_key=session_key, status='active').first()
        if not guest_cart:
            return None

        user_cart = cls.objects.filter(user=user, status='active').order_by('-created_at').first()
        if not user_cart:
            guest_cart.user = user
            guest_cart.session_key = None
            guest_cart.save(update_fields=['user', 'session_key', 'updated_at'])
            return guest_cart

        # If guest cart is the same as user cart, nothing to merge
        if guest_cart.id == user_cart.id:
            return user_cart

        # Move items from guest cart to user cart using bulk operations.
        # Merge key ignores NULL vs '' differences by normalizing to ''.
        user_items = list(user_cart.items.prefetch_related('cart_item_addons').all())
        user_item_map = {
            (ui.product_variant_id, ui.selected_size or '', ui.customization_note or ''): ui
            for ui in user_items
        }

        items_to_update = []
        items_to_move = []
        guest_item_ids_to_delete = []

        for item in guest_cart.items.select_related('product_variant').prefetch_related('cart_item_addons').all():
            key = (item.product_variant_id, item.selected_size or '', item.customization_note or '')
            existing = user_item_map.get(key)
            if existing:
                new_qty = min(existing.quantity + item.quantity, 10)
                if new_qty != existing.quantity:
                    existing.quantity = new_qty
                    items_to_update.append(existing)
                # Merge add-ons: move guest add-ons the user doesn't already have,
                # hard-delete exact duplicates so no orphan rows remain.
                existing_addon_keys = {
                    (a.addon_id, a.addon_size or '') for a in existing.cart_item_addons.all()
                }
                for guest_addon in item.cart_item_addons.all():
                    addon_key = (guest_addon.addon_id, guest_addon.addon_size or '')
                    if addon_key in existing_addon_keys:
                        guest_addon.hard_delete()
                    else:
                        guest_addon.cart_item = existing
                        guest_addon.save(update_fields=['cart_item', 'updated_at'])
                        existing_addon_keys.add(addon_key)
                guest_item_ids_to_delete.append(item.id)
            else:
                item.cart = user_cart
                item.selected_size = item.selected_size or ''
                item.customization_note = item.customization_note or ''
                items_to_move.append(item)
                user_item_map[key] = item

        if guest_item_ids_to_delete:
            guest_cart.items.filter(id__in=guest_item_ids_to_delete).delete()

        if items_to_update:
            CartItem.objects.bulk_update(items_to_update, ['quantity', 'updated_at'])

        if items_to_move:
            CartItem.objects.bulk_update(
                items_to_move, ['cart', 'selected_size', 'customization_note', 'updated_at']
            )

        # Delete empty guest cart
        guest_cart.delete()
        user_cart.clear_items_cache()
        return user_cart

    @classmethod
    def get_active_cart(cls, request):
        """Retrieve or create the active cart for current user or session, merging guest cart if applicable."""
        if not request.session.session_key:
            request.session.create()
        session_key = request.session.session_key

        if request.user.is_authenticated:
            if session_key:
                cls.merge_guest_cart(session_key, request.user)

            cart = cls.objects.filter(user=request.user, status='active').order_by('-created_at').first()
            if not cart:
                cart = cls.objects.create(user=request.user, status='active')
        else:
            cart = cls.objects.filter(session_key=session_key, status='active').order_by('-created_at').first()
            if not cart:
                cart = cls.objects.create(session_key=session_key, status='active')

        # An expired cart must not be served as active; retire it and start fresh.
        if cart.is_expired():
            cart.status = 'expired'
            cart.save(update_fields=['status', 'updated_at'])
            if request.user.is_authenticated:
                cart = cls.objects.create(user=request.user, status='active')
            else:
                cart = cls.objects.create(session_key=session_key, status='active')
        return cart

    def get_items(self):
        """Return cart items, utilizing prefetch cache if present, otherwise caching locally."""
        if hasattr(self, '_prefetched_objects_cache') and 'items' in self._prefetched_objects_cache:
            return self.items.all()
        if not hasattr(self, '_cached_items') or self._cached_items is None:
            self._cached_items = list(
                self.items.select_related('product_variant').prefetch_related('addons').all()
            )
        return self._cached_items

    def clear_items_cache(self):
        self._cached_items = None

    @property
    def total_price(self):
        """Returns the total price of all items in the cart including addons."""
        return sum(item.total_price for item in self.get_items())

    @property
    def total_items_count(self):
        """Returns total quantity of items (sum of quantities)."""
        return sum(item.quantity for item in self.get_items())

    @property
    def distinct_items_count(self):
        """Returns the number of unique lines in the cart."""
        return len(self.get_items())

    @property
    def cart_summary(self):
        """Cache cart summary in a single query."""
        items = self.get_items()
        return {
            'total_price': sum(item.total_price for item in items),
            'total_items_count': sum(item.quantity for item in items),
            'distinct_items_count': len(items)
        }


class CartItem(BaseModel):
    """
    Represents a specific product variant in the cart.
    """
    cart = models.ForeignKey(Cart, related_name='items', on_delete=models.CASCADE)
    product_variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        related_name='cart_entries',
        null=True,
        blank=True
    )
    selected_size = models.CharField(max_length=20, null=True, blank=True, default='')
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    customization_note = models.TextField(null=True, blank=True, default='')
    unit_price_at_addition = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    addons = models.ManyToManyField(AddOn, through='CartItemAddOn', blank=True)

    class Meta:
        ordering = ['-id']
        indexes = [
            models.Index(fields=['cart', 'product_variant']),
        ]
        constraints = [
            # Prevents duplicate cart lines for the same variant/size/note.
            # NULLs are distinct in SQL unique indexes, so code paths normalize
            # selected_size/customization_note to '' before saving.
            models.UniqueConstraint(
                fields=['cart', 'product_variant', 'selected_size', 'customization_note'],
                name='uniq_cart_item_line',
            ),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.product_variant}"

    def save(self, *args, **kwargs):
        if self.product_variant and self.unit_price_at_addition is None:
            self.unit_price_at_addition = self.product_variant.price
        super().save(*args, **kwargs)

    @property
    def unit_price(self):
        """The price of the variant plus all selected add-ons."""
        variant_price = Decimal(self.product_variant.price) if self.product_variant else Decimal('0.00')
        addons_total = sum(Decimal(item_addon.price) for item_addon in self.addons.all())
        return variant_price + addons_total

    @property
    def product_price(self):
        return self.product_variant.price if self.product_variant else Decimal('0.00')

    @property
    def total_price(self):
        """Total price for this line item (unit price * quantity)."""
        return self.unit_price * self.quantity


class CartItemAddOn(BaseModel):
    """
    Intermediate model to allow specific metadata for an addon in a cart.
    """
    cart_item = models.ForeignKey(
        CartItem,
        on_delete=models.CASCADE,
        related_name='cart_item_addons'
    )
    addon = models.ForeignKey(AddOn, on_delete=models.CASCADE)
    addon_size = models.CharField(max_length=20, null=True, blank=True)
    price_at_addition = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Add-on price snapshot taken when added to the cart."
    )

    def __str__(self):
        return f"{self.addon.name} for {self.cart_item}"
