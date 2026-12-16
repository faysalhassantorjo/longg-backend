import logging
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.order.serializers import OrderSerializer
from .permissions import HasDashboardPermission, IsStaffUser
from .serializers import SoftDeleteBulkActionSerializer
from .services import (
    AnalyticsService,
    DashboardStatsService,
    DateRangeService,
    ProductService,
    SoftDeleteService,
)

logger = logging.getLogger(__name__)


class DashboardOverviewAPIView(APIView):
    """Main dashboard overview: KPIs, recent orders, 7-day graph, and top selling products."""
    permission_classes = [HasDashboardPermission('view_analytics')]

    def get(self, request):
        stats = DashboardStatsService.get_dashboard_stats()
        recent_orders = stats.pop('recent_orders', [])
        graph_data = DateRangeService.get_last_7_days_data()
        top_products = ProductService.get_top_selling_products()

        return Response({
            **stats,
            'recent_orders': OrderSerializer(recent_orders, many=True).data,
            'graph': graph_data,
            **top_products,
        }, status=status.HTTP_200_OK)


class DashboardLegacyAnalyticsAPIView(APIView):
    """Legacy analytics endpoint supporting date_range, start_date, and end_date filters."""
    permission_classes = [HasDashboardPermission('view_analytics')]

    def get(self, request):
        date_range = request.query_params.get('date_range', 'this_month')
        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        analytics_data = AnalyticsService.get_analytics_data(date_range, start_date, end_date)
        return Response(analytics_data, status=status.HTTP_200_OK)


class SoftDeletedObjectsListAPIView(APIView):
    """List paginated soft-deleted objects for order, product, or cart."""
    permission_classes = [HasDashboardPermission('manage_groups')]

    def get(self, request):
        model_type = request.query_params.get('q', 'order').strip().lower()
        page_number = request.query_params.get('page', 1)
        page_obj = SoftDeleteService.get_soft_deleted_objects(model_type, page_number)

        items = [
            {
                'id': obj.id,
                'str': str(obj),
                'deleted_at': obj.deleted_at,
                'deleted_by': obj.deleted_by.username if obj.deleted_by else None,
            }
            for obj in page_obj.object_list
        ]

        return Response({
            'model_type': model_type,
            'count': page_obj.paginator.count,
            'num_pages': page_obj.paginator.num_pages,
            'current_page': page_obj.number,
            'results': items,
        }, status=status.HTTP_200_OK)


class SoftDeleteBulkActionAPIView(APIView):
    """Perform bulk restore or permanent delete on soft-deleted objects."""
    permission_classes = [IsStaffUser]

    def post(self, request):
        serializer = SoftDeleteBulkActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        success, count, message = SoftDeleteService.perform_bulk_action(
            data['model_type'],
            data['selected_ids'],
            data['action'],
        )
        if not success:
            return Response({'status': 'error', 'message': message}, status=status.HTTP_400_BAD_REQUEST)

        return Response({'status': 'success', 'count': count, 'message': message}, status=status.HTTP_200_OK)
