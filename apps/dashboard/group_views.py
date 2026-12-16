from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.cache import safe_cache_get, safe_cache_set
from .permissions import HasDashboardPermission
from .serializers import (
    AssignGroupSerializer,
    GroupSerializer,
    PermissionSerializer,
    UserGroupSerializer,
)

User = get_user_model()


def get_dashboard_content_type():
    cache_key = 'dashboard_content_type'
    content_type = safe_cache_get(cache_key)
    if not content_type:
        content_type, _ = ContentType.objects.get_or_create(
            app_label='dashboard',
            model='permission'
        )
        safe_cache_set(cache_key, content_type, timeout=3600)
    return content_type


class GroupListCreateAPIView(generics.ListCreateAPIView):
    """List all groups or create a new group with permissions."""
    serializer_class = GroupSerializer
    permission_classes = [HasDashboardPermission('manage_groups')]

    def get_queryset(self):
        qs = Group.objects.prefetch_related('permissions').all().order_by('name')
        q = self.request.query_params.get('q', '').strip()
        if q:
            qs = qs.filter(name__icontains=q)
        return qs


class GroupDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or delete a group (with critical-group & assigned-user safeguards)."""
    queryset = Group.objects.prefetch_related('permissions').all()
    serializer_class = GroupSerializer
    permission_classes = [HasDashboardPermission('manage_groups')]

    def destroy(self, request, *args, **kwargs):
        group = self.get_object()
        if group.name.upper() in ['SUPERADMIN', 'ADMIN', 'MODERATOR']:
            return Response(
                {'detail': f'Cannot delete critical group "{group.name}".'},
                status=status.HTTP_400_BAD_REQUEST
            )
        user_count = group.user_set.count()
        if user_count > 0:
            return Response(
                {'detail': f'Cannot delete group "{group.name}" because it has {user_count} user(s) assigned.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        group.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PermissionListCreateAPIView(generics.ListCreateAPIView):
    """List all permissions or create a new dashboard permission."""
    serializer_class = PermissionSerializer
    permission_classes = [HasDashboardPermission('manage_groups')]

    def get_queryset(self):
        qs = Permission.objects.all().order_by('id')
        q = self.request.query_params.get('q', '').strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(codename__icontains=q))
        return qs

    def create(self, request, *args, **kwargs):
        name = (request.data.get('name') or '').strip()
        codename = (request.data.get('codename') or '').strip().lower().replace(' ', '_')
        if not name or not codename:
            return Response({'detail': 'Name and codename are required.'}, status=status.HTTP_400_BAD_REQUEST)

        content_type = get_dashboard_content_type()
        if Permission.objects.filter(content_type=content_type, codename=codename).exists():
            return Response({'detail': 'A permission with this codename already exists.'}, status=status.HTTP_400_BAD_REQUEST)

        perm = Permission.objects.create(content_type=content_type, name=name, codename=codename)
        return Response(PermissionSerializer(perm).data, status=status.HTTP_201_CREATED)


class PermissionDestroyAPIView(generics.DestroyAPIView):
    """Delete a permission."""
    queryset = Permission.objects.all()
    serializer_class = PermissionSerializer
    permission_classes = [HasDashboardPermission('manage_groups')]


class UserGroupListAPIView(generics.ListAPIView):
    """List users with their assigned groups, supporting search and group filtering."""
    serializer_class = UserGroupSerializer
    permission_classes = [HasDashboardPermission('manage_groups')]

    def get_queryset(self):
        qs = User.objects.prefetch_related('groups').all().order_by('id')
        q = self.request.query_params.get('q', '').strip()
        if q:
            qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q))
        group_id = self.request.query_params.get('group')
        if group_id:
            qs = qs.filter(groups__id=group_id)
        return qs


class UserAssignGroupAPIView(APIView):
    """Assign a list of groups to a user (replaces existing group assignments)."""
    permission_classes = [HasDashboardPermission('manage_groups')]

    def post(self, request, user_id):
        user = get_object_or_404(User, pk=user_id)
        serializer = AssignGroupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.groups.set(serializer.validated_data['groups'])
        return Response({
            'message': f'Groups assigned to {user.username} successfully.',
            'user': UserGroupSerializer(user).data,
        }, status=status.HTTP_200_OK)


class UserRemoveGroupAPIView(APIView):
    """Remove a specific group from a user."""
    permission_classes = [HasDashboardPermission('manage_groups')]

    def post(self, request, user_id, group_id):
        user = get_object_or_404(User, pk=user_id)
        group = get_object_or_404(Group, pk=group_id)
        user.groups.remove(group)
        return Response({
            'message': f'Group "{group.name}" removed from {user.username} successfully.',
            'user': UserGroupSerializer(user).data,
        }, status=status.HTTP_200_OK)
