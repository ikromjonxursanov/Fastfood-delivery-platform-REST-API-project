from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

from core.models import TimeStampedModel

phone_validator = RegexValidator(
    regex=r"^\+998\d{9}$",
    message="Phone number must start with +998 and contain exactly 9 digits after it.",
)


class Profile(TimeStampedModel):
    """Per-user data that ``django.contrib.auth.User`` does not carry.

    A separate profile rather than a swapped ``AUTH_USER_MODEL``: the user table
    was already migrated, and swapping it afterwards requires dropping and
    rebuilding every dependent table. Every query that needs a role uses
    ``select_related("profile")``, so the join costs nothing measurable.
    """

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        MANAGER = "manager", "Manager"
        COURIER = "courier", "Courier"
        CUSTOMER = "customer", "Customer"

    #: Roles that act on behalf of the restaurant rather than of a customer.
    STAFF_ROLES = frozenset({Role.ADMIN, Role.MANAGER})
    #: Roles allowed to see the kitchen/delivery side of an order at all.
    INTERNAL_ROLES = frozenset({Role.ADMIN, Role.MANAGER, Role.COURIER})

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CUSTOMER,
        db_index=True,
        help_text="Changed by an administrator only - never through the public API.",
    )
    phone_number = models.CharField(max_length=13, blank=True, validators=[phone_validator])
    address = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            # The courier dispatch screen filters staff by role.
            models.Index(fields=["role", "-created_at"], name="profile_role_created_idx"),
        ]

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN

    @property
    def is_manager(self):
        return self.role == self.Role.MANAGER

    @property
    def is_courier(self):
        return self.role == self.Role.COURIER

    @property
    def is_staff_member(self):
        """Admins and managers run the restaurant; couriers only carry orders."""
        return self.role in self.STAFF_ROLES
