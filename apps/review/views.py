from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.validators import MAX_REVIEW_MEDIA_FILES, validate_media_file
from apps.order.models import Order
from apps.products.models import Product
from .models import ReviewLike, ReviewMedia, ReviewPost
from .serializers import ReviewListSerializer
from .services import get_visitor_id


class ReviewProductPickerSerializer(serializers.ModelSerializer):
    thumbnail = serializers.ReadOnlyField(source='thumbnailURL')

    class Meta:
        model = Product
        fields = ['id', 'name', 'slug', 'thumbnail']


class ReviewCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReviewPost
        fields = ['product', 'user_type', 'review', 'post_type', 'media_source', 'youtube_video_url', 'order_id']


class ReviewListAPIView(generics.ListAPIView):
    """List paginated review feeds."""
    serializer_class = ReviewListSerializer

    def get_queryset(self):
        return ReviewPost.objects.with_prefetched_data().prefetch_related('likes')


class ReviewDetailAPIView(generics.RetrieveAPIView):
    """Retrieve a single review along with related reviews and prev/next navigation IDs."""
    serializer_class = ReviewListSerializer

    def get_queryset(self):
        return ReviewPost.objects.with_prefetched_data().prefetch_related('likes')

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        review_data = self.get_serializer(instance).data

        related_qs = (
            ReviewPost.objects.with_prefetched_data()
            .exclude(pk=instance.pk)
            .prefetch_related('likes')[:4]
        )
        related_reviews = ReviewListSerializer(related_qs, many=True, context={'request': request}).data

        prev_review_id = ReviewPost.objects.filter(id__lt=instance.pk).order_by('-id').values_list('id', flat=True).first()
        next_review_id = ReviewPost.objects.filter(id__gt=instance.pk).order_by('id').values_list('id', flat=True).first()

        return Response({
            'review': review_data,
            'related_reviews': related_reviews,
            'prev_review_id': prev_review_id,
            'next_review_id': next_review_id,
        }, status=status.HTTP_200_OK)


class ReviewCreateAPIView(generics.CreateAPIView):
    """Staff-only endpoint to create a review post with uploaded media or YouTube URL."""
    serializer_class = ReviewCreateSerializer
    permission_classes = [permissions.IsAdminUser]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        media_source = serializer.validated_data.get('media_source', 'upload')
        youtube_url = serializer.validated_data.get('youtube_video_url') or ''
        files = request.FILES.getlist('media_files')

        if media_source == 'youtube':
            if not youtube_url:
                return Response({'detail': 'YouTube URL is required when YouTube is selected as media source.'}, status=status.HTTP_400_BAD_REQUEST)
            if files:
                return Response({'detail': 'Cannot upload files when YouTube is selected as media source.'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            if youtube_url:
                return Response({'detail': 'Cannot provide YouTube URL when Upload is selected as media source.'}, status=status.HTTP_400_BAD_REQUEST)
            if not files:
                return Response({'detail': 'At least one media file is required when Upload is selected.'}, status=status.HTTP_400_BAD_REQUEST)
            if len(files) > MAX_REVIEW_MEDIA_FILES:
                return Response({'detail': f'Maximum {MAX_REVIEW_MEDIA_FILES} media files allowed.'}, status=status.HTTP_400_BAD_REQUEST)

        validated_files = []
        if media_source == 'upload':
            try:
                for f in files:
                    m_type = validate_media_file(f)
                    validated_files.append((f, m_type))
            except ValidationError as ve:
                return Response({'detail': f'Invalid media file: {ve.message}'}, status=status.HTTP_400_BAD_REQUEST)

        review_post = serializer.save(user=request.user)
        for f, m_type in validated_files:
            ReviewMedia.objects.create(review=review_post, file=f, media_type=m_type)

        return Response(
            ReviewListSerializer(review_post, context={'request': request}).data,
            status=status.HTTP_201_CREATED
        )


class ReviewLikeToggleAPIView(APIView):
    """Toggle like on a review post for authenticated users or anonymous sessions."""

    def post(self, request):
        try:
            review_id = int(request.data.get('review_id'))
        except (KeyError, ValueError, TypeError):
            return Response({'error': 'Invalid payload'}, status=status.HTTP_400_BAD_REQUEST)

        if not ReviewPost.objects.filter(pk=review_id).exists():
            return Response({'error': 'Review not found'}, status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            if request.user.is_authenticated:
                like = ReviewLike.objects.filter(review_id=review_id, user=request.user).first()
                if like:
                    like.hard_delete()
                    ReviewPost.objects.filter(pk=review_id).update(likes_count=F('likes_count') - 1)
                    liked = False
                else:
                    ReviewLike.objects.create(review_id=review_id, user=request.user)
                    ReviewPost.objects.filter(pk=review_id).update(likes_count=F('likes_count') + 1)
                    liked = True
            else:
                fingerprint = get_visitor_id(request)
                like = ReviewLike.objects.filter(review_id=review_id, fingerprint=fingerprint).first()
                if like:
                    like.hard_delete()
                    ReviewPost.objects.filter(pk=review_id).update(likes_count=F('likes_count') - 1)
                    liked = False
                else:
                    ReviewLike.objects.create(review_id=review_id, fingerprint=fingerprint)
                    ReviewPost.objects.filter(pk=review_id).update(likes_count=F('likes_count') + 1)
                    liked = True

        likes_count = ReviewPost.objects.values_list('likes_count', flat=True).get(pk=review_id)
        return Response({'liked': liked, 'likes_count': likes_count}, status=status.HTTP_200_OK)


class ProductReviewListAPIView(generics.ListAPIView):
    """List reviews for a specific product by slug."""
    serializer_class = ReviewListSerializer

    def get_queryset(self):
        product = get_object_or_404(Product, slug=self.kwargs['slug'])
        return ReviewPost.objects.filter(product=product).with_prefetched_data().prefetch_related('likes')


class ReviewProductSearchAPIView(generics.ListAPIView):
    """Live-search active products for the review product picker."""
    serializer_class = ReviewProductPickerSerializer
    pagination_class = None

    def get_queryset(self):
        q = self.request.query_params.get('q', '').strip()
        qs = Product.objects.filter(is_active=True)
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(slug__icontains=q))
        return qs.order_by('name')[:30]


class WriteOrderReviewAPIView(APIView):
    """Get reviewable items for a delivered order or submit a customer review."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, order_id):
        order = get_object_or_404(Order, id=order_id, user=request.user)
        if order.status != 'delivered':
            return Response({'detail': 'You can only review delivered orders.'}, status=status.HTTP_400_BAD_REQUEST)

        items = order.items.select_related('product_variant__product').prefetch_related('product_variant__images')
        item_data = []
        for item in items:
            existing_review = ReviewPost.objects.filter(
                user=request.user, order_item=item, post_type='review'
            ).first()
            product = item.product_variant.product if item.product_variant else None
            item_data.append({
                'order_item_id': item.id,
                'product_id': product.id if product else None,
                'product_name': item.product_name,
                'reviewed': existing_review is not None,
                'review_id': existing_review.id if existing_review else None,
                'review_text': existing_review.review if existing_review else None,
            })

        return Response({
            'order_id': order.order_id,
            'items': item_data,
        }, status=status.HTTP_200_OK)

    def post(self, request, order_id):
        order = get_object_or_404(Order, id=order_id, user=request.user)
        if order.status != 'delivered':
            return Response({'detail': 'You can only review delivered orders.'}, status=status.HTTP_400_BAD_REQUEST)

        order_item_id = request.data.get('order_item_id')
        if not order_item_id:
            return Response({'detail': 'Invalid product (order_item_id is required).'}, status=status.HTTP_400_BAD_REQUEST)

        item = get_object_or_404(order.items.select_related('product_variant__product'), id=order_item_id)

        if ReviewPost.objects.filter(user=request.user, order_item=item, post_type='review').exists():
            return Response({'detail': 'You have already reviewed this product.'}, status=status.HTTP_400_BAD_REQUEST)

        review_text = (request.data.get('review') or '').strip()
        if not review_text:
            return Response({'detail': 'Please write your review before submitting.'}, status=status.HTTP_400_BAD_REQUEST)

        files = request.FILES.getlist('media_files') or request.FILES.getlist(f'media_files_{item.id}')
        if len(files) > MAX_REVIEW_MEDIA_FILES:
            return Response(
                {'detail': f'You can upload a maximum of {MAX_REVIEW_MEDIA_FILES} media files.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        validated_files = []
        try:
            for f in files:
                m_type = validate_media_file(f)
                validated_files.append((f, m_type))
        except ValidationError as ve:
            return Response({'detail': f'Media file error: {ve.message}'}, status=status.HTTP_400_BAD_REQUEST)

        product = item.product_variant.product if item.product_variant else None
        review_post = ReviewPost.objects.create(
            user=request.user,
            product=product,
            order_item=item,
            user_type='customer',
            review=review_text,
            post_type='review',
            order_id=str(order.order_id),
        )

        for f, media_type in validated_files:
            ReviewMedia.objects.create(review=review_post, file=f, media_type=media_type)

        return Response({
            'message': f'Your review for {product.name if product else "this product"} has been published.',
            'review_id': review_post.id,
        }, status=status.HTTP_201_CREATED)
