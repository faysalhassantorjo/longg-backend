"""Staff-facing order management endpoints (used by the dashboard app)."""

from django.core.exceptions import ValidationError
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import Http404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.dashboard.permissions import IsStaffUser
from apps.dashboard.serializers import OrderStatusUpdateSerializer
from apps.dashboard.services import invalidate_dashboard_cache
from .models import Order
from .serializers import OrderSerializer


class DashboardOrderListAPIView(generics.ListAPIView):
    """Staff-only paginated order list with status priority sorting, search, and status filter."""
    serializer_class = OrderSerializer
    permission_classes = [IsStaffUser]

    def get_queryset(self):
        custom_order = Case(
            When(status='pending', then=Value(1)),
            When(status='confirmed', then=Value(2)),
            When(status='processing', then=Value(3)),
            When(status='delivered', then=Value(4)),
            When(status='cancelled', then=Value(5)),
            default=Value(6),
            output_field=IntegerField()
        )
        qs = Order.objects.select_related('shipping_address', 'user').prefetch_related('items__addons')

        query = self.request.query_params.get('q', '').strip()
        if query:
            qs = qs.filter(
                Q(order_id__icontains=query) |
                Q(shipping_address__name__icontains=query) |
                Q(shipping_address__phone__icontains=query) |
                Q(user__username__icontains=query)
            )

        status_filter = self.request.query_params.get('status')
        if status_filter and status_filter != 'all':
            qs = qs.filter(status=status_filter)

        return qs.order_by(custom_order, '-created_at')


class DashboardOrderDetailAPIView(generics.RetrieveAPIView):
    """Staff-only order detail lookup by order_id or numeric primary key."""
    serializer_class = OrderSerializer
    permission_classes = [IsStaffUser]

    def get_object(self):
        order_id = self.kwargs['order_id']
        query = Q(order_id=order_id)
        if str(order_id).isdigit():
            query |= Q(id=int(order_id))
        order = Order.objects.filter(query).select_related(
            'shipping_address', 'user'
        ).prefetch_related('items__addons', 'status_history__changed_by').first()
        if not order:
            raise Http404('Order not found')
        return order


class DashboardOrderStatusUpdateAPIView(APIView):
    """Staff-only endpoint to update an order's status and invalidate dashboard cache."""
    permission_classes = [IsStaffUser]

    def post(self, request, order_id):
        serializer = OrderStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        query = Q(order_id=order_id)
        if str(order_id).isdigit():
            query |= Q(id=int(order_id))

        order = Order.objects.filter(query).first()
        if not order:
            return Response({'status': 'error', 'message': 'Order not found'}, status=status.HTTP_404_NOT_FOUND)

        order._changed_by_user = request.user
        order.status = serializer.validated_data['status']
        try:
            order.save()
        except ValidationError as e:
            return Response(
                {'status': 'error', 'message': '; '.join(e.messages)},
                status=status.HTTP_400_BAD_REQUEST
            )
        invalidate_dashboard_cache()

        return Response({
            'status': 'success',
            'message': 'Order status updated successfully',
            'order': OrderSerializer(order).data,
        }, status=status.HTTP_200_OK)
