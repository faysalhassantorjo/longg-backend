from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('ckeditor/', include('ckeditor_uploader.urls')),

    # DRF API v1 endpoints
    path('api/v1/', include('apps.core.urls')),
    path('api/v1/auth/', include('apps.user_auth.urls')),
    path('api/v1/categories/', include('apps.category.urls')),
    path('api/v1/products/', include('apps.products.urls')),
    path('api/v1/cart/', include('apps.cart.urls')),
    path('api/v1/orders/', include('apps.order.urls')),
    path('api/v1/reviews/', include('apps.review.urls')),
    path('api/v1/dashboard/', include('apps.dashboard.urls')),
    path('api/v1/analytics/', include('apps.analytics.urls')),
]

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
