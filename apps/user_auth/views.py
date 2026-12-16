import logging
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404
from django.db.models import Sum, Value
from django.db.models.functions import Coalesce, NullIf
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cart.models import Cart
from apps.core.throttling import ResilientScopedRateThrottle
from apps.order.models import Order
from apps.products.models import Product
from apps.review.models import ReviewPost
from .models import FavoriteProduct, Profile
from .serializers import (
    FavoriteProductSerializer,
    LoginSerializer,
    ProfileSerializer,
    ProfileUpdateSerializer,
    RegisterSerializer,
    UserSerializer,
)

logger = logging.getLogger(__name__)


def merge_guest_cart_to_user(session_key, user):
    try:
        return Cart.merge_guest_cart(session_key, user)
    except Exception as e:
        logger.warning(f"Failed to merge guest cart: {e}")
        return None


class LoginAPIView(APIView):
    """Authenticate user, establish session, and merge guest cart."""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ResilientScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        username = serializer.validated_data['username'].strip()
        password = serializer.validated_data['password']

        user = authenticate(request, username=username, password=password)
        if user is None:
            return Response({'detail': 'Invalid username or password.'}, status=status.HTTP_401_UNAUTHORIZED)

        session_key = request.session.session_key
        login(request, user)
        merge_guest_cart_to_user(session_key, user)
        profile, _ = Profile.objects.get_or_create(user=user)

        return Response({
            'message': 'Logged in successfully.',
            'user': UserSerializer(user).data,
            'profile': ProfileSerializer(profile).data,
        }, status=status.HTTP_200_OK)


class RegisterAPIView(generics.CreateAPIView):
    """Register a new customer account, create profile, and merge guest cart."""
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ResilientScopedRateThrottle]
    throttle_scope = 'register'

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        username = serializer.validated_data['username'].strip()
        email = serializer.validated_data.get('email', '').strip()
        password = serializer.validated_data['password1']

        session_key = request.session.session_key
        user = User.objects.create_user(username=username, email=email, password=password)
        profile, _ = Profile.objects.get_or_create(user=user)
        login(request, user)
        merge_guest_cart_to_user(session_key, user)

        return Response({
            'message': f'Welcome, {username}! Your account was created.',
            'user': UserSerializer(user).data,
            'profile': ProfileSerializer(profile).data,
        }, status=status.HTTP_201_CREATED)


class LogoutAPIView(APIView):
    """Log out the current user session."""

    def post(self, request):
        logout(request)
        return Response({'message': 'Logged out successfully.'}, status=status.HTTP_200_OK)


class ProfileAPIView(generics.RetrieveUpdateAPIView):
    """Retrieve or update the authenticated user's profile, along with order/favorite/review summaries."""
    permission_classes = [permissions.IsAuthenticated]

    def get_serializer_class(self):
        if self.request.method in ('PUT', 'PATCH'):
            return ProfileUpdateSerializer
        return ProfileSerializer

    def get_object(self):
        profile, _ = Profile.objects.get_or_create(user=self.request.user)
        return profile

    def retrieve(self, request, *args, **kwargs):
        user = request.user
        profile = self.get_object()

        orders = Order.objects.filter(user=user).order_by('-created_at')
        orders_count = orders.count()
        total_spent = orders.exclude(status='cancelled').aggregate(
            total=Sum(Coalesce(NullIf('total_payable_amount', Value(0)), 'total_amount'))
        )['total'] or 0

        favorites = FavoriteProduct.objects.filter(user=user).select_related('product').order_by('-created_at')
        reviews = ReviewPost.objects.filter(user=user).select_related('product').prefetch_related('media').order_by('-created_at')

        reviewed_order_ids = list(
            ReviewPost.objects.filter(user=user, order_id__isnull=False)
            .exclude(order_id='')
            .values_list('order_id', flat=True)
        )

        return Response({
            'profile': ProfileSerializer(profile).data,
            'stats': {
                'orders_count': orders_count,
                'favorites_count': favorites.count(),
                'reviews_count': reviews.count(),
                'total_spent': total_spent,
                'reviewed_order_ids': reviewed_order_ids,
            },
            'favorites': FavoriteProductSerializer(favorites, many=True).data,
        }, status=status.HTTP_200_OK)

    def update(self, request, *args, **kwargs):
        profile = self.get_object()
        serializer = ProfileUpdateSerializer(data=request.data, context={'request': request}, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = request.user
        if 'first_name' in data:
            user.first_name = data['first_name'].strip()
        if 'last_name' in data:
            user.last_name = data['last_name'].strip()
        if 'email' in data:
            user.email = data['email'].strip()
        user.save()

        if 'phone' in data:
            profile.phone = data['phone'].strip()
        if 'address' in data:
            profile.address = data['address'].strip()
        if 'city' in data:
            profile.city = data['city'].strip()
        profile.save()

        return Response({
            'message': 'Your profile has been successfully updated.',
            'profile': ProfileSerializer(profile).data,
        }, status=status.HTTP_200_OK)


class FavoriteListAPIView(generics.ListAPIView):
    """List the authenticated user's favorite products."""
    serializer_class = FavoriteProductSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return FavoriteProduct.objects.filter(user=self.request.user).select_related('product').order_by('-created_at')


class ToggleFavoriteAPIView(APIView):
    """Toggle a product in the authenticated user's favorites."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, product_id):
        product = get_object_or_404(Product, id=product_id)
        fav = FavoriteProduct.objects.filter(user=request.user, product=product).first()

        if fav:
            fav.hard_delete()
            is_favorited = False
            message = f'"{product.name}" removed from your favourites.'
        else:
            FavoriteProduct.objects.create(user=request.user, product=product)
            is_favorited = True
            message = f'"{product.name}" added to your favourites.'

        total_favorites = FavoriteProduct.objects.filter(user=request.user).count()
        return Response({
            'status': 'success',
            'is_favorited': is_favorited,
            'message': message,
            'favorites_count': total_favorites,
        }, status=status.HTTP_200_OK)
