import os
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.conf import settings
from decimal import Decimal

from apps.category.models import Category, Collection
from config.abstract_model import BaseModel
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from ckeditor_uploader.fields import RichTextUploadingField

IS_POSTGRES = 'postgresql' in settings.DATABASES['default']['ENGINE']


class AddOn(BaseModel):
    name = models.CharField(max_length=255)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    is_active = models.BooleanField(default=True)
    image = models.ImageField(upload_to='product_addons/', null=True, blank=True)

    def __str__(self):
        return self.name

    @property
    def imageURL(self):
        try:
            return self.image.url
        except (ValueError, AttributeError):
            return ""


class Product(BaseModel):
    name = models.CharField(max_length=255, db_index=True)
    slug = models.SlugField(unique=True, blank=True, null=True)
    description = RichTextUploadingField(blank=True, null=True)

    is_active = models.BooleanField(default=True, db_index=True)
    in_stock = models.BooleanField(default=True, db_index=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    is_new = models.BooleanField(default=False, null=True, blank=True)

    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products"
    )

    collection = models.ForeignKey(
        Collection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products"
    )

    size_chart = models.ImageField(
        upload_to='product_size_charts/',
        null=True,
        blank=True
    )

    addons = models.ManyToManyField(
        AddOn,
        blank=True,
        related_name="product_variants"
    )

    tags = (
        ArrayField(
            models.CharField(max_length=100),
            blank=True,
            default=list
        )
        if IS_POSTGRES
        else models.JSONField(blank=True, default=list)
    )
    thumbnail = models.ImageField(
        upload_to='product_thumbnails/',
        null=True,
        blank=True
    )

    @property
    def get_size_chart(self):
        try:
            if self.size_chart:
                return self.size_chart.url
            else:
                return self.category.size_chart.url if self.category and self.category.size_chart else None
        except (ValueError, AttributeError):
            return ""

    @property
    def thumbnailURL(self):
        try:
            return self.thumbnail.url
        except (ValueError, AttributeError):
            return ""

    def update_in_stock_flag(self):
        """Update in_stock flag based on variant stock."""
        if not self.pk:
            return
        has_stock = self.variants.filter(stock__gt=0).exists()
        if self.in_stock != has_stock:
            self.in_stock = has_stock
            Product.objects.filter(pk=self.pk).update(in_stock=has_stock)

    @property
    def total_stock(self):
        """Total stock across all variants."""
        if hasattr(self, '_annotated_total_stock'):
            return self._annotated_total_stock
        if not self.pk:
            return 0
        from django.db.models import Sum
        if hasattr(self, '_prefetched_objects_cache') and 'variants' in self._prefetched_objects_cache:
            return sum(v.stock for v in self.variants.all() if not getattr(v, 'deleted_at', None))
        return self.variants.filter(deleted_at__isnull=True).aggregate(total=Sum('stock'))['total'] or 0

    @property
    def stock_status(self):
        """
        Stock availability status:
        - 'out_of_stock': total_stock == 0 or not in_stock
        - 'low_stock': 0 < total_stock < 5
        - 'in_stock': total_stock >= 5
        """
        stk = self.total_stock
        if stk == 0 or not self.in_stock:
            return 'out_of_stock'
        elif stk < 5:
            return 'low_stock'
        return 'in_stock'

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)
        self.update_in_stock_flag()

    def __str__(self):
        return self.name

    class Meta:
        indexes = [
            models.Index(fields=['is_active', 'is_featured']),
            models.Index(fields=['is_active', 'created_at']),
            models.Index(fields=['slug']),
            models.Index(fields=['category']),
            models.Index(fields=['is_active', 'category', 'created_at']),
            models.Index(fields=['is_featured', 'is_active', 'created_at']),
        ] + ([GinIndex(fields=['tags'], name='idx_product_tags_gin')] if IS_POSTGRES else [])


class ProductVariant(BaseModel):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="variants"
    )
    variant_type = models.CharField(max_length=20, default="single")
    base_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    stock = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ('product', 'variant_type')
        indexes = [
            models.Index(fields=['product', 'variant_type']),
        ]

    def __str__(self):
        return f"{self.product.name} ({self.variant_type})"

    @property
    def price(self):
        base = Decimal(str(self.base_price)) if self.base_price is not None else Decimal('0.00')
        if hasattr(self.product, 'discount') and self.product.discount and self.product.discount.is_active:
            discount_multiplier = Decimal(str(1 - self.product.discount.percent / 100))
            discounted_price = base * discount_multiplier
            return discounted_price.quantize(Decimal('0.01'))

        return base.quantize(Decimal('0.01'))

    @property
    def get_variant_type_display(self):
        return f'{self.variant_type.capitalize()}'

    @property
    def has_sizes(self):
        # `sizes` uses the default manager which already excludes soft-deleted rows;
        # prefetch_related('sizes') makes this free when the relation is prefetched.
        return self.sizes.exists() if self.pk else False

    @property
    def stock_status(self):
        """
        Stock status for variant:
        - 'out_of_stock': stock == 0
        - 'low_stock': 0 < stock < 5
        - 'in_stock': stock >= 5
        """
        if self.stock == 0:
            return 'out_of_stock'
        elif self.stock < 5:
            return 'low_stock'
        return 'in_stock'

    def sync_stock_from_sizes(self):
        """If variant has sizes, calculate and update variant.stock as sum of size stocks."""
        if not self.pk:
            return self.stock
        size_qs = self.sizes.filter(deleted_at__isnull=True)
        if size_qs.exists():
            from django.db.models import Sum
            total = size_qs.aggregate(total=Sum('stock'))['total'] or 0
            if self.stock != total:
                self.stock = total
                ProductVariant.objects.filter(pk=self.pk).update(stock=total, updated_at=timezone.now())
            if self.product:
                self.product.update_in_stock_flag()
            return total
        return self.stock

    def save(self, *args, **kwargs):
        is_price_changed = False
        old_price = None
        if self.pk:
            try:
                old_variant = ProductVariant.objects.get(pk=self.pk)
                if old_variant.base_price != self.base_price:
                    is_price_changed = True
                    old_price = old_variant.base_price
            except ProductVariant.DoesNotExist:
                pass

        super().save(*args, **kwargs)

        if is_price_changed and old_price is not None:
            ProductPriceHistory.objects.create(
                variant=self,
                old_price=old_price,
                new_price=self.base_price,
                changed_by=getattr(self, '_changed_by_user', None)
            )


class ProductPriceHistory(BaseModel):
    """Track price changes for analytics and auditing."""
    variant = models.ForeignKey(ProductVariant, related_name='price_history', on_delete=models.CASCADE)
    old_price = models.DecimalField(max_digits=10, decimal_places=2)
    new_price = models.DecimalField(max_digits=10, decimal_places=2)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='price_changes'
    )
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-changed_at']
        indexes = [
            models.Index(fields=['variant', 'changed_at']),
        ]

    def __str__(self):
        return f"{self.variant}: {self.old_price} → {self.new_price}"


class ProductVariantSize(BaseModel):
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        related_name="sizes"
    )
    size = models.CharField(max_length=50)
    stock = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ('variant', 'size')
        indexes = [
            models.Index(fields=['variant', 'size']),
        ]
        ordering = ['id']

    def __str__(self):
        return f"{self.variant} - Size {self.size} ({self.stock} pcs)"

    @property
    def stock_status(self):
        """
        Stock status for size:
        - 'out_of_stock': stock == 0
        - 'low_stock': 0 < stock < 5
        - 'in_stock': stock >= 5
        """
        if self.stock == 0:
            return 'out_of_stock'
        elif self.stock < 5:
            return 'low_stock'
        return 'in_stock'

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Stock sync is handled by the post_save/post_delete signal
        # (update_variant_on_size_change) to avoid running it twice.

    def delete(self, *args, **kwargs):
        super().delete(*args, **kwargs)


class Discount(BaseModel):
    name = models.CharField(max_length=255)
    percent = models.PositiveIntegerField(validators=[MinValueValidator(0), MaxValueValidator(100)])

    product = models.OneToOneField(
        Product,
        related_name="discount",
        on_delete=models.CASCADE,
        blank=True,
        null=True
    )

    start = models.DateField(db_index=True)
    end = models.DateField(db_index=True)

    @property
    def is_active(self):
        return self.start <= timezone.now().date() <= self.end

    def __str__(self):
        return f"{self.name} ({self.percent}%)"


class ProductImage(BaseModel):
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        related_name="images",
        null=True,
        blank=True
    )

    image = models.ImageField(upload_to='product_images/')
    is_primary = models.BooleanField(default=False)

    def clean(self):
        super().clean()
        if self.image:
            if hasattr(self.image, 'size') and self.image.size > 5 * 1024 * 1024:
                raise ValidationError("Image file too large (max 5MB).")
            ext = os.path.splitext(self.image.name)[1].lower()
            if ext not in ['.jpg', '.jpeg', '.png', '.webp']:
                raise ValidationError("Unsupported image format. Allowed formats: JPG, PNG, WEBP.")

    @property
    def imageURL(self):
        try:
            return self.image.url
        except (ValueError, AttributeError):
            return ""

    def __str__(self):
        return f"Image for {self.variant.product.name}"


# Signal to update product in_stock when variant stock changes
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver

@receiver(post_save, sender=ProductVariant)
def update_product_in_stock(sender, instance, **kwargs):
    """Update product in_stock flag when variant stock changes."""
    if instance.product:
        instance.product.update_in_stock_flag()


@receiver([post_save, post_delete], sender=ProductVariantSize)
def update_variant_on_size_change(sender, instance, **kwargs):
    """Update variant stock and product in_stock flag when a variant size changes or is deleted."""
    if instance.variant:
        instance.variant.sync_stock_from_sizes()


@receiver([post_save, post_delete], sender=Product)
def invalidate_cache_on_product_change(sender, instance, **kwargs):
    """Invalidate storefront caches when a product is created, updated, or deleted."""
    from apps.core.cache import invalidate_storefront_cache
    invalidate_storefront_cache(
        product_slug=instance.slug,
        category_id=instance.category_id,
        collection_id=instance.collection_id,
    )


@receiver([post_save, post_delete], sender=ProductVariant)
def invalidate_cache_on_variant_change(sender, instance, **kwargs):
    """Invalidate storefront caches when a product variant changes."""
    from apps.core.cache import invalidate_storefront_cache
    if instance.product_id and instance.product:
        invalidate_storefront_cache(
            product_slug=instance.product.slug,
            category_id=instance.product.category_id,
            collection_id=instance.product.collection_id,
        )


@receiver([post_save, post_delete], sender=Discount)
def invalidate_cache_on_discount_change(sender, instance, **kwargs):
    """Invalidate storefront caches when a product discount changes."""
    from apps.core.cache import invalidate_storefront_cache
    if instance.product_id and instance.product:
        invalidate_storefront_cache(
            product_slug=instance.product.slug,
            category_id=instance.product.category_id,
            collection_id=instance.product.collection_id,
        )


@receiver([post_save, post_delete], sender=Category)
def invalidate_cache_on_category_change(sender, instance, **kwargs):
    """Invalidate storefront caches when a category changes."""
    from apps.core.cache import invalidate_storefront_cache
    invalidate_storefront_cache(category_id=instance.id)


@receiver([post_save, post_delete], sender=Collection)
def invalidate_cache_on_collection_change(sender, instance, **kwargs):
    """Invalidate storefront caches when a collection changes."""
    from apps.core.cache import invalidate_storefront_cache
    invalidate_storefront_cache(collection_id=instance.id)
