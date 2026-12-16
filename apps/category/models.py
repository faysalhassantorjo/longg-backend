from django.db import models
from django.utils.text import slugify
from config.abstract_model import BaseModel


class Category(BaseModel):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True, blank=True)
    is_parent = models.BooleanField(default=False)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        related_name="children",
        on_delete=models.CASCADE
    )
    image = models.ImageField(upload_to="category/", blank=True, null=True)
    size_chart = models.ImageField(upload_to="category/size_chart/", blank=True, null=True)

    @property
    def imageURL(self):
        try:
            return self.image.url
        except (ValueError, AttributeError):
            return ""

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        indexes = [
            models.Index(fields=['is_parent']),
            models.Index(fields=['slug']),
        ]


class Collection(BaseModel):
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True, blank=True)
    hero = models.BooleanField(default=False)
    image = models.ImageField(upload_to="collections/", blank=True, null=True)
    mobile_image = models.ImageField(upload_to="collections/mobile/", blank=True, null=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    @property
    def imageURL(self):
        try:
            return self.image.url
        except (ValueError, AttributeError):
            return ""

    @property
    def mobileimageURL(self):
        try:
            return self.mobile_image.url
        except (ValueError, AttributeError):
            return ""

    class Meta:
        indexes = [
            models.Index(fields=['hero']),
            models.Index(fields=['slug']),
        ]
