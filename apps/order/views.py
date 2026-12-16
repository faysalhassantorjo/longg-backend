import logging
from decimal import Decimal
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cart.models import Cart
from apps.cart.serializers import CartSerializer
from apps.products.models import ProductVariant
from .models import DeliveryCharge, Order, OrderItem, OrderItemAddOn, ShippingAddress
from .serializers import (
    CheckoutInputSerializer,
    DeliveryChargeSerializer,
    OrderSerializer,
)
from .tasks import send_notification_discord, send_order_confirmation_email_task

logger = logging.getLogger(__name__)


class DeliveryChargeListAPIView(generics.ListAPIView):
    """List delivery charge zones."""
    queryset = DeliveryCharge.objects.all()
    serializer_class = DeliveryChargeSerializer


class CheckoutSummaryAPIView(APIView):
    """Retrieve active cart and delivery charges for checkout."""

    def get(self, request):
        cart = Cart.get_active_cart(request)
        delivery_charges = DeliveryCharge.objects.all()
        return Response({
            'cart': CartSerializer(cart).data,
            'delivery_charges': DeliveryChargeSerializer(delivery_charges, many=True).data,
        }, status=status.HTTP_200_OK)


class CheckoutAPIView(APIView):
    """
    Process order creation from the active cart with transaction safety,
    row locking, stock & price integrity checks, and async notifications.
    """

    def post(self, request):
        if not request.session.session_key:
            request.session.create()
        session_key = request.session.session_key

        if request.user.is_authenticated:
            cart = Cart.objects.prefetch_related(
                'items__product_variant__product',
                'items__cart_item_addons__addon'
            ).filter(user=request.user, status='active').first()
        else:
            cart = Cart.objects.prefetch_related(
                'items__product_variant__product',
                'items__cart_item_addons__addon'
            ).filter(session_key=session_key, status='active').first()

        if not cart or not cart.items.exists():
            return Response(
                {'status': 'error', 'message': 'Your cart is empty. Please add items to checkout.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = CheckoutInputSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                'status': 'error',
                'message': 'Validation failed.',
                'errors': serializer.errors,
            }, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        delivery_zone = (data.get('delivery_zone') or '').strip().lower()
        upazila = (data.get('upazila') or '').strip()
        district = (data.get('district') or '').strip()

        if delivery_zone == 'inside_dhaka':
            is_dhaka_city = True
        elif delivery_zone == 'outside_dhaka':
            is_dhaka_city = False
        else:
            is_dhaka_city = upazila.lower() == 'dhaka city' or district.lower() == 'dhaka city'

        location = 'inside_dhaka' if is_dhaka_city else 'outside_dhaka'
        shipping_charge = Decimal('80.00') if is_dhaka_city else Decimal('120.00')

        try:
            with transaction.atomic():
                variant_ids = [item.product_variant_id for item in cart.items.all() if item.product_variant_id]
                variants = {
                    v.id: v for v in ProductVariant.objects.select_for_update().select_related('product').filter(id__in=variant_ids)
                }

                for item in cart.items.all():
                    variant = variants.get(item.product_variant_id)
                    if not variant:
                        return Response(
                            {'status': 'error', 'message': 'A product in your cart is no longer available. Please update your cart.'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    if not variant.product.is_active:
                        return Response(
                            {'status': 'error', 'message': f'"{variant.product.name}" is currently unavailable.'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    if variant.has_sizes:
                        if not item.selected_size:
                            return Response(
                                {'status': 'error', 'message': f'Please select a size for {variant.product.name} ({variant.variant_type}).'},
                                status=status.HTTP_400_BAD_REQUEST
                            )
                        size_obj = variant.sizes.filter(size=item.selected_size, deleted_at__isnull=True).first()
                        if not size_obj:
                            return Response(
                                {'status': 'error', 'message': f'Size {item.selected_size} for {variant.product.name} is no longer available.'},
                                status=status.HTTP_400_BAD_REQUEST
                            )
                        if size_obj.stock < item.quantity:
                            return Response(
                                {'status': 'error', 'message': f'Insufficient stock for {variant.product.name} ({variant.variant_type} - Size {item.selected_size}). Available: {size_obj.stock}, Requested: {item.quantity}'},
                                status=status.HTTP_400_BAD_REQUEST
                            )
                    else:
                        if variant.stock < item.quantity:
                            return Response(
                                {'status': 'error', 'message': f'Insufficient stock for {variant.product.name} ({variant.variant_type}). Available: {variant.stock}, Requested: {item.quantity}'},
                                status=status.HTTP_400_BAD_REQUEST
                            )

                    if item.unit_price_at_addition is not None:
                        if abs(variant.price - item.unit_price_at_addition) > Decimal('0.01'):
                            return Response(
                                {'status': 'error', 'message': f'Price changed for {variant.product.name}. Please refresh your cart.'},
                                status=status.HTTP_400_BAD_REQUEST
                            )

                instructions = (data.get('instructions') or '').strip()
                order = Order.objects.create(
                    user=request.user if request.user.is_authenticated else None,
                    session_key=session_key if not request.user.is_authenticated else None,
                    status='pending',
                    source='web',
                    order_notes=instructions,
                    created_by=request.user if request.user.is_authenticated else None
                )

                for item in cart.items.all():
                    variant = variants[item.product_variant_id]
                    order_item = OrderItem.objects.create(
                        order=order,
                        product_variant=variant,
                        product_name=variant.product.name,
                        product_price=variant.price,
                        product_size=item.selected_size,
                        customization_note=item.customization_note,
                        quantity=item.quantity,
                    )

                    for cart_addon in item.cart_item_addons.all():
                        OrderItemAddOn.objects.create(
                            order_item=order_item,
                            addon=cart_addon.addon,
                            addon_name=cart_addon.addon.name,
                            addon_price=cart_addon.addon.price,
                            addon_size=cart_addon.addon_size,
                        )

                ShippingAddress.objects.create(
                    order=order,
                    name=data['name'],
                    phone=data['phone'],
                    email=data.get('email') or None,
                    division=(data.get('division') or '').strip(),
                    district=district or ('Dhaka' if is_dhaka_city else 'Outside Dhaka'),
                    upazila=upazila or ('Dhaka City' if is_dhaka_city else 'Outside Dhaka'),
                    area=data['area'],
                    instructions=instructions,
                    delivery_charge=shipping_charge,
                    location=location,
                )

                items_total, grand_total = order.calculate_totals()
                if grand_total < Order.MIN_ORDER_VALUE:
                    raise ValueError(f'Minimum order value is {Order.MIN_ORDER_VALUE} ৳')

                order.total_amount = items_total
                order.total_payable_amount = grand_total
                order.save(update_fields=['total_amount', 'total_payable_amount', 'updated_at'])

                for item in order.items.all():
                    if item.product_variant_id and item.product_variant_id in variants:
                        v = variants[item.product_variant_id]
                        if item.product_size and v.sizes.filter(size=item.product_size, deleted_at__isnull=True).exists():
                            s_obj = v.sizes.select_for_update().filter(size=item.product_size, deleted_at__isnull=True).first()
                            s_obj.stock = max(0, s_obj.stock - item.quantity)
                            s_obj.save(update_fields=['stock', 'updated_at'])
                            v.sync_stock_from_sizes()
                        else:
                            v.stock = max(0, v.stock - item.quantity)
                            v.save(update_fields=['stock', 'updated_at'])

                cart.status = 'used'
                cart.save(update_fields=['status', 'updated_at'])

            try:
                send_notification_discord.delay(order.order_id)
            except Exception as e:
                logger.error(f"Discord notification dispatch error: {e}")

            try:
                send_order_confirmation_email_task.delay(order.order_id)
            except Exception as e:
                logger.error(f"Email notification dispatch error: {e}")

            try:
                from apps.dashboard.services import invalidate_dashboard_cache
                invalidate_dashboard_cache()
            except Exception as e:
                logger.warning(f"Failed to invalidate dashboard cache: {e}")

            return Response({
                'status': 'success',
                'message': 'Order created successfully',
                'order_id': order.order_id,
                'data': OrderSerializer(order).data,
            }, status=status.HTTP_201_CREATED)

        except ValueError as ve:
            return Response({'status': 'error', 'message': str(ve)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error(f"Checkout Error: {str(e)}", exc_info=True)
            return Response(
                {'status': 'error', 'message': 'An unexpected error occurred while processing your order.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class UserOrderListAPIView(generics.ListAPIView):
    """List orders for the authenticated user."""
    serializer_class = OrderSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Order.objects.filter(user=self.request.user).select_related('shipping_address').prefetch_related(
            'items__addons', 'status_history__changed_by'
        ).order_by('-created_at')


class OrderDetailAPIView(generics.RetrieveAPIView):
    """Retrieve order details by order_id or uuid."""
    serializer_class = OrderSerializer

    def get_object(self):
        lookup = self.kwargs['order_id']
        qs = Order.objects.select_related('shipping_address').prefetch_related('items__addons', 'status_history__changed_by')
        order = qs.filter(Q(order_id=lookup)).first()
        if not order:
            try:
                order = qs.filter(uuid=lookup).first()
            except Exception:
                order = None
        if not order:
            raise Http404("Order not found")
        return order
