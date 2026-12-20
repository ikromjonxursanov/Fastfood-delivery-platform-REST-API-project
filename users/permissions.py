"""Role-based access control.

One module owns every role decision in the project, so "what may a courier do?"
has exactly one answer that can be read, reviewed and tested in isolation.

Two layers are always used together:

* ``has_permission``      - can this role reach this endpoint at all?
* ``has_object_permission`` - may this *specific* row be touched?

Object-level checks alone are not enough, because a list endpoint never calls
them; visibility on lists is enforced by the selectors, which filter the
queryset by actor. That combination is what makes IDOR structurally impossible
rather than merely unlikely.
"""

from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import Profile


def get_role(user):
    """Return the role of ``user``, or ``None`` for anonymous users.

    Superusers are reported as admins so a freshly created superuser can manage
    the API before anyone has edited its profile.
    """
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser:
        return Profile.Role.ADMIN
    profile = getattr(user, "profile", None)
    return profile.role if profile else Profile.Role.CUSTOMER


def is_admin(user):
    return get_role(user) == Profile.Role.ADMIN


def is_manager(user):
    return get_role(user) == Profile.Role.MANAGER


def is_courier(user):
    return get_role(user) == Profile.Role.COURIER


def is_staff_member(user):
    """Admins and managers: the roles that run the restaurant."""
    return get_role(user) in Profile.STAFF_ROLES


def is_internal(user):
    """Anyone on the restaurant's side, couriers included."""
    return get_role(user) in Profile.INTERNAL_ROLES


class IsAdmin(BasePermission):
    message = "Only administrators can perform this action."

    def has_permission(self, request, view):
        return is_admin(request.user)


class IsAdminOrReadOnly(BasePermission):
    """Public catalogue: everyone reads, only admins write."""

    message = "Only administrators can modify this resource."

    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or is_admin(request.user)


class IsStaffMember(BasePermission):
    message = "Only restaurant staff can perform this action."

    def has_permission(self, request, view):
        return is_staff_member(request.user)


class IsCourier(BasePermission):
    message = "Only couriers can perform this action."

    def has_permission(self, request, view):
        return is_courier(request.user)


class IsOrderParticipant(BasePermission):
    """Object-level guard for a single order.

    Participation, not role, is the rule: the customer who placed it, the
    courier it was assigned to, and restaurant staff. A courier with no
    assignment is as unauthorised as a stranger - which is why the check is
    ``assigned_courier_id == user.id`` and not ``is_courier(user)``.
    """

    message = "You can only access your own orders."

    def has_object_permission(self, request, view, obj):
        user = request.user
        if obj.user_id == user.id:
            return True
        if is_staff_member(user):
            return True
        return is_courier(user) and obj.assigned_courier_id == user.id


class IsProfileOwner(BasePermission):
    message = "You can only access your own profile."

    def has_object_permission(self, request, view, obj):
        return obj.user_id == request.user.id
