from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import Profile


def get_role(user):
    """Return the role of ``user``, or ``None`` for anonymous users.

    Superusers are always treated as admins so that a freshly created
    superuser can manage the API without editing its profile first.
    """
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser:
        return Profile.Role.ADMIN
    profile = getattr(user, "profile", None)
    return profile.role if profile else Profile.Role.CUSTOMER


def is_admin(user):
    return get_role(user) == Profile.Role.ADMIN


def is_staff_member(user):
    """Admins and waiters are the restaurant's own staff."""
    return get_role(user) in {Profile.Role.ADMIN, Profile.Role.WAITER}


class IsAdmin(BasePermission):
    """Only the admin role is allowed."""

    message = "Only administrators can perform this action."

    def has_permission(self, request, view):
        return is_admin(request.user)


class IsAdminOrReadOnly(BasePermission):
    """Everyone may read, only admins may write."""

    message = "Only administrators can modify this resource."

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return is_admin(request.user)


class IsStaffMember(BasePermission):
    """Admins and waiters only."""

    message = "Only restaurant staff can perform this action."

    def has_permission(self, request, view):
        return is_staff_member(request.user)


class IsOwnerOrStaff(BasePermission):
    """Object-level check: the owner of the object, or any staff member."""

    message = "You can only access your own records."

    def has_object_permission(self, request, view, obj):
        return obj.user_id == request.user.id or is_staff_member(request.user)
