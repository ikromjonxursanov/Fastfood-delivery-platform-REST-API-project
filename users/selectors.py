"""Read-side queries for the users app.

Selectors are the only place that builds querysets: views never touch the ORM
directly, so every read path's ``select_related``/``prefetch_related`` is
reviewable in one file and cannot silently regress into an N+1.
"""

from django.contrib.auth import get_user_model

from .models import Profile

User = get_user_model()


def get_profile_for(user):
    """The profile of ``user``, with the user row joined in a single query."""
    return Profile.objects.select_related("user").get(user=user)


def couriers():
    """Couriers available for assignment, ordered deterministically."""
    return (
        User.objects.select_related("profile")
        .filter(profile__role=Profile.Role.COURIER, is_active=True)
        .order_by("id")
    )
