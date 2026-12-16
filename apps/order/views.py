import logging
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.http import Http404
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cart.models import Cart
from apps.core.throttling import ResilientScopedRateThrottle
from apps.cart.serializers import CartSerializer
from apps.products.models import ProductVariant, ProductVariantSize
from .models import DeliveryCharge, Order, OrderItem, OrderItemAddOn, ShippingAddress
from .serializers import (
    CheckoutInputSerializer,
    DeliveryChargeSerializer,
    OrderSerializer,
)
from .tasks import send_notification_discord, send_order_confirmation_email_task

logger = logging.getLogger(__name__)

FALLBACK_DELIVERY_CHARGES = {
    'inside_dhaka': Decimal('80.00'),
    'outside_dhaka': Decimal('120.00'),
}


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
    row locking (cart + variants + size rows), stock & price integrity
    checks, and async notifications.
    """
    throttle_classes = [ResilientScopedRateThrottle]
    throttle_scope = 'checkout'

    def _get_locked_cart(self, request, session_key):
        """Fetch the active cart with a row lock so concurrent checkouts serialize."""
        qs = Cart.objects.select_for_update().prefetch_related(
            'items__product_variant__product',
            'items__cart_item_addons__addon',
        )
        if request.user.is_authenticated:
            cart = qs.filter(user=request.user, status='active').first()
        else:
            cart = qs.filter(session_key=session_key, status='active').first()

        # Retire expired carts so they can't be checked out.
        if cart and cart.is_expired():
            cart.status = 'expired'
            cart.save(update_fields=['status', 'updated_at'])
            cart = None
        return cart

    def post(self, request):
        if not request.session.session_key:
            request.session.create()
        session_key = request.session.session_key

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

        try:
            with transaction.atomic():
                cart = self._get_locked_cart(request, session_key)

                if not cart or not cart.items.exists():
                    return Response(
                        {'status': 'error', 'message': 'Your cart is empty. Please add items to checkout.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                cart_items = list(cart.items.all())

                variant_ids = [item.product_variant_id for item in cart_items if item.product_variant_id]
                variants = {
                    v.id: v for v in ProductVariant.objects.select_for_update()
                    .select_related('product__discount')
                    .prefetch_related('sizes')
                    .filter(id__in=variant_ids)
                }

                size_rows = {}
                for item in cart_items:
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
                        size_obj = ProductVariantSize.objects.select_for_update().filter(
                            variant=variant, size=item.selected_size
                        ).first()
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
                        size_rows[item.id] = size_obj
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

                    for cart_addon in item.cart_item_addons.all():
                        if cart_addon.price_at_addition is not None:
                            if abs(cart_addon.addon.price - cart_addon.price_at_addition) > Decimal('0.01'):
                                return Response(
                                    {'status': 'error', 'message': f'Add-on price changed for {cart_addon.addon.name}. Please refresh your cart.'},
                                    status=status.HTTP_400_BAD_REQUEST
                                )

                # Resolve delivery charge from the DeliveryCharge table so admin
                # edits take effect; fall back to defaults if the zone is missing.
                delivery_charge_obj = DeliveryCharge.objects.filter(location=location).first()
                shipping_charge = (
                    delivery_charge_obj.charge
                    if delivery_charge_obj
                    else FALLBACK_DELIVERY_CHARGES[location]
                )

                instructions = (data.get('instructions') or '').strip()
                order = Order.objects.create(
                    user=request.user if request.user.is_authenticated else None,
                    session_key=session_key if not request.user.is_authenticated else None,
                    status='pending',
                    source='web',
                    payment_method=data.get('payment_method', 'cod'),
                    order_notes=instructions,
                    created_by=request.user if request.user.is_authenticated else None
                )

                for item in cart_items:
                    variant = variants[item.product_variant_id]
                    order_item = OrderItem.objects.create(
                        order=order,
                        product_variant=variant,
                        product_name=variant.product.name,
                        product_price=variant.price,
                        product_size=item.selected_size or None,
                        customization_note=item.customization_note or None,
                        quantity=item.quantity,
                    )

                    for cart_addon in item.cart_item_addons.all():
                        OrderItemAddOn.objects.create(
                            order_item=order_item,
                            addon=cart_addon.addon,
                            addon_name=cart_addon.addon.name,
                            addon_price=(
                                cart_addon.price_at_addition
                                if cart_addon.price_at_addition is not None
                                else cart_addon.addon.price
                            ),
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

                # Stock was validated above while rows were locked; deduct now.
                # Use queryset updates to avoid per-item signal storms
                # (price-history checks, in_stock flag, cache invalidation);
                # those side effects are applied once per product below.
                affected_products = {}
                for item in cart_items:
                    variant = variants[item.product_variant_id]
                    size_obj = size_rows.get(item.id)
                    if size_obj is not None:
                        ProductVariantSize.objects.filter(pk=size_obj.pk).update(
                            stock=size_obj.stock - item.quantity, updated_at=timezone.now()
                        )
                        variant.sync_stock_from_sizes()
                    else:
                        ProductVariant.objects.filter(pk=variant.pk).update(
                            stock=variant.stock - item.quantity, updated_at=timezone.now()
                        )
                    if variant.product_id not in affected_products:
                        affected_products[variant.product_id] = variant.product

                for product in affected_products.values():
                    product.update_in_stock_flag()
                    try:
                        from apps.core.cache import invalidate_storefront_cache
                        invalidate_storefront_cache(
                            product_slug=product.slug,
                            category_id=product.category_id,
                            collection_id=product.collection_id,
                        )
                    except Exception as e:
                        logger.warning(f"Storefront cache invalidation failed for product {product.pk}: {e}")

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
        except ValidationError as ve:
            return Response(
                {'status': 'error', 'message': '; '.join(ve.messages) if hasattr(ve, 'messages') else str(ve)},
                status=status.HTTP_400_BAD_REQUEST
            )
        except IntegrityError:
            logger.warning("Checkout integrity error (likely duplicate order/cart race).")
            return Response(
                {'status': 'error', 'message': 'Could not process your order. Please try again.'},
                status=status.HTTP_409_CONFLICT
            )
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
    """
    Retrieve order details by order_id or uuid.
    Access is restricted to the ordering user or the guest session that
    placed the order — order IDs alone do not grant access.
    """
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

        user = self.request.user
        session_key = self.request.session.session_key
        is_owner = user.is_authenticated and order.user_id == user.id
        is_guest_owner = bool(session_key) and order.session_key == session_key

        if not (is_owner or is_guest_owner):
            raise Http404("Order not found")
        return order
