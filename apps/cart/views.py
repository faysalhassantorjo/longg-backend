import logging
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analytics.tracking import track_cart_event
from apps.core.throttling import ResilientScopedRateThrottle
from apps.products.models import AddOn, ProductVariant
from .models import Cart, CartItem, CartItemAddOn
from .serializers import CartItemSerializer, CartSerializer

logger = logging.getLogger(__name__)
MAX_QUANTITY_PER_ITEM = 10


class CartAPIView(APIView):
    """Retrieve the current active cart for authenticated user or guest session."""

    def get(self, request, *args, **kwargs):
        cart = Cart.get_active_cart(request)
        return Response({
            "message": "Cart retrieved successfully",
            "data": CartSerializer(cart).data,
        }, status=status.HTTP_200_OK)


class CreateCartAPIView(generics.CreateAPIView):
    """Ensure an active cart exists and return it."""
    serializer_class = CartSerializer

    def create(self, request, *args, **kwargs):
        cart = Cart.get_active_cart(request)
        return Response(CartSerializer(cart).data, status=status.HTTP_200_OK)


class AddItemToCartAPIView(APIView):
    """Add an item (with optional add-ons) to the active cart with stock and quantity validation."""
    throttle_classes = [ResilientScopedRateThrottle]
    throttle_scope = 'cart'

    def post(self, request, *args, **kwargs):
        cart = Cart.get_active_cart(request)

        variant_id = request.data.get('product_variant') or request.data.get('variant_id')
        quantity = request.data.get('quantity', 1)
        selected_size = (request.data.get('selected_size') or request.data.get('size') or '').strip()
        customization_note = (request.data.get('customization_note') or '').strip()
        addons_payload = request.data.get('addons', [])

        if not variant_id:
            return Response({'error': 'Product variant ID is required'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            quantity = int(quantity)
            if quantity < 1 or quantity > MAX_QUANTITY_PER_ITEM:
                return Response(
                    {'error': f'Quantity must be between 1 and {MAX_QUANTITY_PER_ITEM}'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        except (ValueError, TypeError):
            return Response({'error': 'Invalid quantity'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            variant = ProductVariant.objects.select_related('product').get(id=variant_id)
        except ProductVariant.DoesNotExist:
            return Response({'error': 'Product variant not found'}, status=status.HTTP_404_NOT_FOUND)

        if not variant.product.is_active:
            return Response({'error': 'Product is not available'}, status=status.HTTP_400_BAD_REQUEST)

        if variant.has_sizes:
            if not selected_size:
                return Response({'error': 'Please select a size'}, status=status.HTTP_400_BAD_REQUEST)
            variant_size = variant.sizes.filter(size=selected_size).first()
            if not variant_size:
                return Response({'error': f'Size "{selected_size}" is not available for this variant'}, status=status.HTTP_400_BAD_REQUEST)
            if variant_size.stock == 0:
                return Response({'error': f'Size "{selected_size}" is currently out of stock'}, status=status.HTTP_400_BAD_REQUEST)
            if variant_size.stock < quantity:
                return Response({'error': f'Only {variant_size.stock} items available in stock for size {selected_size}'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            if variant.stock == 0:
                return Response({'error': f'"{variant.product.name}" is currently out of stock'}, status=status.HTTP_400_BAD_REQUEST)
            if variant.stock < quantity:
                return Response({'error': f'Only {variant.stock} items available in stock'}, status=status.HTTP_400_BAD_REQUEST)

        existing_item = CartItem.objects.filter(
            cart=cart,
            product_variant=variant,
            selected_size=selected_size,
            customization_note=customization_note
        ).first()

        if not existing_item and cart.items.count() >= Cart.MAX_ITEMS:
            return Response({'error': f'Cart cannot exceed {Cart.MAX_ITEMS} unique items'}, status=status.HTTP_400_BAD_REQUEST)

        if existing_item:
            new_qty = existing_item.quantity + quantity
            if new_qty > MAX_QUANTITY_PER_ITEM:
                return Response(
                    {'error': f'Maximum {MAX_QUANTITY_PER_ITEM} items per product. Already in cart: {existing_item.quantity}'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if variant.has_sizes:
                variant_size = variant.sizes.filter(size=selected_size).first()
                available_stock = variant_size.stock if variant_size else 0
                if available_stock < new_qty:
                    return Response(
                        {'error': f'Only {available_stock} available in stock for size {selected_size}. Already in cart: {existing_item.quantity}'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            else:
                if variant.stock < new_qty:
                    return Response(
                        {'error': f'Only {variant.stock} available in stock. Already in cart: {existing_item.quantity}'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            existing_item.quantity = new_qty
            existing_item.save(update_fields=['quantity', 'updated_at'])
            item = existing_item
        else:
            item = CartItem.objects.create(
                cart=cart,
                product_variant=variant,
                quantity=quantity,
                selected_size=selected_size,
                customization_note=customization_note,
                unit_price_at_addition=variant.price
            )

            # Support addons as list of IDs or list of {addon_id, addon_size}
            seen_addon_keys = set()
            if isinstance(addons_payload, list):
                for entry in addons_payload:
                    if isinstance(entry, dict):
                        addon_id = entry.get('addon_id') or entry.get('id')
                        addon_size = entry.get('addon_size')
                    else:
                        addon_id = entry
                        addon_size = request.data.get(f'addon_size_{addon_id}')
                    addon_key = (addon_id, addon_size or '')
                    if addon_key in seen_addon_keys:
                        continue
                    seen_addon_keys.add(addon_key)
                    try:
                        addon = AddOn.objects.get(id=addon_id, is_active=True)
                        CartItemAddOn.objects.create(
                            cart_item=item,
                            addon=addon,
                            addon_size=addon_size,
                            price_at_addition=addon.price,
                        )
                    except (AddOn.DoesNotExist, ValueError, TypeError):
                        continue

        try:
            track_cart_event(request, cart, 'add', variant, quantity)
        except Exception as e:
            logger.warning(f"Analytics tracking error in API: {e}")

        return Response({
            "message": "Item added to cart successfully",
            "cart_count": cart.total_items_count,
            "data": CartItemSerializer(item).data
        }, status=status.HTTP_201_CREATED)


class CartItemDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve, update quantity of, or remove a specific item in the active cart."""
    serializer_class = CartItemSerializer

    def get_queryset(self):
        cart = Cart.get_active_cart(self.request)
        return CartItem.objects.filter(cart=cart).select_related(
            'product_variant__product', 'product_variant__product__discount'
        ).prefetch_related('cart_item_addons__addon', 'product_variant__sizes')

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        quantity = request.data.get('quantity')
        if quantity is None:
            return Response({'error': 'quantity is required'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            quantity = int(quantity)
            if quantity < 1 or quantity > MAX_QUANTITY_PER_ITEM:
                return Response(
                    {'error': f'Quantity must be between 1 and {MAX_QUANTITY_PER_ITEM}'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        except (ValueError, TypeError):
            return Response({'error': 'Invalid quantity'}, status=status.HTTP_400_BAD_REQUEST)

        variant = instance.product_variant
        if variant:
            if variant.has_sizes:
                size_obj = variant.sizes.filter(size=instance.selected_size).first()
                if not size_obj or size_obj.stock < quantity:
                    avail = size_obj.stock if size_obj else 0
                    return Response({'error': f'Only {avail} items available in stock for size {instance.selected_size}'}, status=status.HTTP_400_BAD_REQUEST)
            elif variant.stock < quantity:
                return Response({'error': f'Only {variant.stock} items available in stock'}, status=status.HTTP_400_BAD_REQUEST)

        instance.quantity = quantity
        instance.save(update_fields=['quantity', 'updated_at'])

        try:
            track_cart_event(request, instance.cart, 'update', variant, quantity)
        except Exception as e:
            logger.warning(f"Failed to track cart update: {e}")

        return Response({
            'message': 'Cart item updated successfully',
            'data': CartItemSerializer(instance).data,
        }, status=status.HTTP_200_OK)

    def perform_destroy(self, instance):
        try:
            track_cart_event(self.request, instance.cart, 'remove', instance.product_variant, instance.quantity)
        except Exception as e:
            logger.warning(f"Failed to track cart remove: {e}")
        instance.delete()


class CartClearAPIView(APIView):
    """Clear all items from the current active cart."""

    def delete(self, request):
        cart = Cart.get_active_cart(request)
        cart.items.all().delete()
        try:
            track_cart_event(request, cart, 'clear', None, 0)
        except Exception as e:
            logger.warning(f"Failed to track cart clear: {e}")
        return Response({'message': 'Cart cleared successfully.'}, status=status.HTTP_200_OK)
