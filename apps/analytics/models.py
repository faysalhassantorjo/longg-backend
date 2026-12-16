from django.db import models
from django.conf import settings
from config.abstract_model import BaseModel


class ProductViewEvent(BaseModel):
    """
    Track product detail page views.
    Uses session_key for guest users and user for authenticated users.
    """
    product = models.ForeignKey(
        'products.Product',
        on_delete=models.CASCADE,
        related_name='view_events'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='product_views'
    )
    session_key = models.CharField(max_length=40, null=True, blank=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['product', 'created_at']),
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['session_key', 'created_at']),
            models.Index(fields=['created_at']),
        ]
        verbose_name = 'Product View Event'
        verbose_name_plural = 'Product View Events'

    def __str__(self):
        return f"View of {self.product.name} by {self.user or self.session_key}"


class CartEvent(BaseModel):
    """
    Track cart-related events (add, remove, update).
    """
    EVENT_TYPE_CHOICES = (
        ('add', 'Add to Cart'),
        ('remove', 'Remove from Cart'),
        ('update', 'Update Quantity'),
        ('clear', 'Clear Cart'),
    )

    cart = models.ForeignKey(
        'cart.Cart',
        on_delete=models.CASCADE,
        related_name='events',
        null=True,
        blank=True
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cart_events'
    )
    session_key = models.CharField(max_length=40, null=True, blank=True, db_index=True)
    event_type = models.CharField(max_length=20, choices=EVENT_TYPE_CHOICES)
    product_variant = models.ForeignKey(
        'products.ProductVariant',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cart_events'
    )
    quantity = models.PositiveIntegerField(default=0)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['event_type', 'created_at']),
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['session_key', 'created_at']),
            models.Index(fields=['created_at']),
        ]
        verbose_name = 'Cart Event'
        verbose_name_plural = 'Cart Events'

    def __str__(self):
        return f"{self.get_event_type_display()} - {self.product_variant or 'Cart'}"


class DailyProductView(BaseModel):
    """
    Daily aggregated product view statistics synced from Redis.
    One row per product per date, preventing unscalable database row explosions.
    """
    product = models.ForeignKey(
        'products.Product',
        on_delete=models.CASCADE,
        related_name='daily_views'
    )
    date = models.DateField(db_index=True)
    total_views = models.PositiveIntegerField(default=0)
    unique_visitors = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ('product', 'date')
        indexes = [
            models.Index(fields=['product', 'date']),
            models.Index(fields=['date']),
        ]
        ordering = ['-date']
        verbose_name = 'Daily Product View'
        verbose_name_plural = 'Daily Product Views'

    def __str__(self):
        return f"{self.product.name} - {self.date}: {self.total_views} views ({self.unique_visitors} unique)"


class DailyCartEvent(BaseModel):
    """
    Daily aggregated cart statistics synced from Redis.
    One row per product variant, event type, and date.
    """
    EVENT_TYPE_CHOICES = CartEvent.EVENT_TYPE_CHOICES

    product_variant = models.ForeignKey(
        'products.ProductVariant',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='daily_cart_events'
    )
    event_type = models.CharField(max_length=20, choices=EVENT_TYPE_CHOICES, db_index=True)
    date = models.DateField(db_index=True)
    total_events = models.PositiveIntegerField(default=0)
    unique_visitors = models.PositiveIntegerField(default=0)
    total_quantity = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ('product_variant', 'event_type', 'date')
        indexes = [
            models.Index(fields=['event_type', 'date']),
            models.Index(fields=['product_variant', 'date']),
            models.Index(fields=['date']),
        ]
        ordering = ['-date']
        verbose_name = 'Daily Cart Event'
        verbose_name_plural = 'Daily Cart Events'

    def __str__(self):
        return f"{self.event_type} - {self.product_variant} - {self.date}: {self.total_events} events"
