from django.utils import timezone
from apps.category.models import Category, Collection
from apps.products.models import Product


def get_home_data():
    categories = Category.objects.filter(is_parent=False).prefetch_related(
        "products__variants__images",
    ).order_by('-created_at')
    parent_categories = Category.objects.filter(is_parent=True)
    collections = Collection.objects.all().order_by('-created_at')

    product_qs = Product.objects.filter(is_active=True).prefetch_related(
        "variants",
        "variants__images",
        "discount",
    )

    featured_products = product_qs.filter(is_featured=True)

    new_arrivals = product_qs.filter(
        created_at__gte=timezone.now() - timezone.timedelta(days=130)
    ).order_by('-created_at')[:10]

    return {
        "categories": categories,
        "parent_categories": parent_categories,
        "collections": collections,
        "featured_products": featured_products,
        "new_arrivals": new_arrivals,
        "categories_with_products": categories,
    }
