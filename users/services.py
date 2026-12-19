"""Write-side operations for the users app.

Views call these; they never build or mutate models themselves. Each function
owns its own transaction so the whole operation either lands or does not.
"""

import logging

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.exceptions import ValidationError

from .models import Profile

User = get_user_model()
logger = logging.getLogger(__name__)


@transaction.atomic
def register_customer(*, username, email, password, phone_number="", address="", **extra):
    """Create a customer account and fill in its profile.

    The email uniqueness check in the serializer is a check-then-act race; the
    partial unique index on ``auth_user(lower(email))`` is what actually
    guarantees it. Catching the IntegrityError here turns that database-level
    guarantee back into a normal field error instead of a 500.
    """
    try:
        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            **extra,
        )
    except IntegrityError:
        raise ValidationError({"email": ["This email is already registered."]}) from None

    # The profile row is created by the post_save signal; only the optional
    # contact details are filled in here.
    Profile.objects.filter(user=user).update(phone_number=phone_number, address=address)
    user.profile.refresh_from_db()

    logger.info(
        "Customer registered",
        extra={"event": "user_registered", "user_id": user.id},
    )
    return user


@transaction.atomic
def update_profile(*, profile, **fields):
    """Update the contact details a user is allowed to change about themselves.

    ``role`` is deliberately not accepted: privilege escalation must be
    impossible by construction, not merely blocked by a serializer's
    ``read_only_fields`` that a future refactor could drop.
    """
    allowed = {"phone_number", "address"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"update_profile cannot set: {sorted(unknown)}")

    for field, value in fields.items():
        setattr(profile, field, value)
    profile.save(update_fields=[*fields, "updated_at"])
    return profile
