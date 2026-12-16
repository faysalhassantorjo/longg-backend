from django.db import models

# Create your models here.
from django.contrib.auth.models import User
from apps.products.models import Product, ProductVariant, ProductImage
from apps.order.models import OrderItem

from config.abstract_model import BaseModel
from django.db.models import Prefetch


class ReviewPostManager(models.Manager):
    def with_prefetched_data(self):
        """Returns queryset with common prefetch patterns for reviews."""
        return self.get_queryset().select_related(
            'user',
            'product'
        ).prefetch_related(
            'media',
            Prefetch(
                'product__variants',
                queryset=ProductVariant.objects.prefetch_related(
                    Prefetch(
                        'images',
                        queryset=ProductImage.objects.all(),
                        to_attr='primary_images'
                    )
                ),
                to_attr='prefetched_variants'
            )
        )

class ReviewPost(BaseModel):
    objects = ReviewPostManager()

    USER_TYPE_CHOICES = (
        ('customer', 'Customer'),
        ('influencer', 'Influencer'),
        ('admin', 'Admin'),
    )

    POST_TYPE_CHOICES = (
        ('review', 'Review'),
        ('product_arrival', 'Product Arrival'),
    )

    MEDIA_SOURCE_CHOICES = (
        ('upload', 'Upload'),
        ('youtube', 'YouTube'),
    )

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)

    # NEW
    order_item = models.ForeignKey(
        OrderItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviews'
    )

    user_type = models.CharField(max_length=20, default='customer', choices=USER_TYPE_CHOICES)
    review = models.TextField()
    post_type = models.CharField(
        max_length=20,
        default='review',
        choices=POST_TYPE_CHOICES
    )
    media_source = models.CharField(
        max_length=20,
        default='upload',
        choices=MEDIA_SOURCE_CHOICES
    )
    youtube_video_url = models.URLField(max_length=500, null=True, blank=True)
    likes_count = models.PositiveIntegerField(default=0)
    order_id = models.CharField(max_length=50, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['product', 'created_at']),
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['post_type', 'created_at']),
            models.Index(fields=['product', 'post_type', 'created_at']),
        ]

    def __str__(self):
        return f"Review by {self.user.username if self.user else 'Anonymous'}"

class ReviewMedia(BaseModel):

    MEDIA_TYPE_CHOICES = (
        ('image', 'Image'),
        ('video', 'Video'),
    )

    review = models.ForeignKey(
        ReviewPost,
        related_name='media',
        on_delete=models.CASCADE
    )

    media_type = models.CharField(max_length=10, choices=MEDIA_TYPE_CHOICES)

    file = models.FileField(upload_to='review_media/')


    def __str__(self):
        return f"{self.media_type} for Review {self.review.id}"

class ReviewLike(BaseModel):
    review = models.ForeignKey(
        ReviewPost,
        related_name='likes',
        on_delete=models.CASCADE
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True)
    fingerprint = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["review", "user"],
                name="unique_review_user_like",
            ),
            models.UniqueConstraint(
                fields=["review", "fingerprint"],
                name="unique_review_fingerprint_like",
            ),
        ]

    def __str__(self):
        return f"Like by {self.user.username} on Review {self.review.id}"
    
