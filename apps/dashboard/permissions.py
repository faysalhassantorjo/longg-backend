from django.contrib.auth.models import Group
from rest_framework import permissions


def has_permission(user, codename):
    if user.is_superuser:
        return True
    if not user.is_authenticated:
        return False
    return user.has_perm(f'dashboard.{codename}')


def has_any_permission(user, codenames):
    if user.is_superuser:
        return True
    if not user.is_authenticated:
        return False
    return any(user.has_perm(f'dashboard.{codename}') for codename in codenames)


class IsStaffUser(permissions.BasePermission):
    """Allow access only to authenticated staff users."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_staff)


def HasDashboardPermission(codename):
    """Factory returning a DRF BasePermission class requiring staff + dashboard.<codename>."""

    class _DashboardPermission(permissions.BasePermission):
        def has_permission(self, request, view):
            if not (request.user and request.user.is_authenticated and request.user.is_staff):
                return False
            return has_permission(request.user, codename)

    _DashboardPermission.__name__ = f"HasDashboardPermission_{codename}"
    return _DashboardPermission


def HasAnyGroup(*group_names):
    """Factory returning a DRF BasePermission class requiring membership in any given group (or superuser)."""

    class _GroupPermission(permissions.BasePermission):
        def has_permission(self, request, view):
            if not (request.user and request.user.is_authenticated):
                return False
            if request.user.is_superuser:
                return True
            return request.user.groups.filter(name__in=group_names).exists()

    _GroupPermission.__name__ = f"HasAnyGroup_{'_'.join(group_names)}"
    return _GroupPermission


def is_superadmin(user):
    return user.is_superuser


def is_admin(user):
    if user.is_superuser:
        return True
    return user.groups.filter(name__iexact='ADMIN').exists()


def is_moderator(user):
    if user.is_superuser:
        return True
    return user.groups.filter(name__iexact='MODERATOR').exists()


def assign_group_to_user(user, group_name):
    group = Group.objects.get(name=group_name)
    user.groups.add(group)
    return True


def remove_group_from_user(user, group_name):
    group = Group.objects.get(name=group_name)
    user.groups.remove(group)
    return True
