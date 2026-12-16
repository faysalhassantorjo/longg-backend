from django.urls import path
from .views import (
    DashboardLegacyAnalyticsAPIView,
    DashboardOverviewAPIView,
    SoftDeleteBulkActionAPIView,
    SoftDeletedObjectsListAPIView,
)
from .group_views import (
    GroupDetailAPIView,
    GroupListCreateAPIView,
    PermissionDestroyAPIView,
    PermissionListCreateAPIView,
    UserAssignGroupAPIView,
    UserGroupListAPIView,
    UserRemoveGroupAPIView,
)
from apps.order.staff_views import (
    DashboardOrderDetailAPIView,
    DashboardOrderListAPIView,
    DashboardOrderStatusUpdateAPIView,
)
from .product_views import (
    DashboardProductBulkActionAPIView,
    DashboardProductCreateAPIView,
    DashboardProductDestroyAPIView,
    DashboardProductListAPIView,
    DashboardProductUpdateAPIView,
)

urlpatterns = [
    # Dashboard overview & soft deletes
    path('', DashboardOverviewAPIView.as_view(), name='api-dashboard-overview'),
    path('analytics-legacy/', DashboardLegacyAnalyticsAPIView.as_view(), name='api-dashboard-analytics-legacy'),
    path('soft-deleted/', SoftDeletedObjectsListAPIView.as_view(), name='api-softdeleted-objects'),
    path('soft-deleted/bulk-action/', SoftDeleteBulkActionAPIView.as_view(), name='api-softdelete-bulk-action'),

    # Products management
    path('products/', DashboardProductListAPIView.as_view(), name='api-dashboard-product-list'),
    path('products/upload/', DashboardProductCreateAPIView.as_view(), name='api-dashboard-product-create'),
    path('products/bulk-action/', DashboardProductBulkActionAPIView.as_view(), name='api-dashboard-product-bulk'),
    path('products/<slug:slug>/edit/', DashboardProductUpdateAPIView.as_view(), name='api-dashboard-product-edit'),
    path('products/<int:pk>/delete/', DashboardProductDestroyAPIView.as_view(), name='api-dashboard-product-delete'),

    # Orders management
    path('orders/', DashboardOrderListAPIView.as_view(), name='api-dashboard-order-list'),
    path('orders/<str:order_id>/', DashboardOrderDetailAPIView.as_view(), name='api-dashboard-order-detail'),
    path('orders/<str:order_id>/update-status/', DashboardOrderStatusUpdateAPIView.as_view(), name='api-dashboard-order-status'),

    # Groups, permissions, and user-group assignments
    path('groups/', GroupListCreateAPIView.as_view(), name='api-group-list'),
    path('groups/<int:pk>/', GroupDetailAPIView.as_view(), name='api-group-detail'),
    path('permissions/', PermissionListCreateAPIView.as_view(), name='api-permission-list'),
    path('permissions/<int:pk>/', PermissionDestroyAPIView.as_view(), name='api-permission-delete'),
    path('user-groups/', UserGroupListAPIView.as_view(), name='api-user-group-list'),
    path('user-groups/<int:user_id>/assign/', UserAssignGroupAPIView.as_view(), name='api-assign-group'),
    path('user-groups/<int:user_id>/remove/<int:group_id>/', UserRemoveGroupAPIView.as_view(), name='api-remove-user-group'),
]
