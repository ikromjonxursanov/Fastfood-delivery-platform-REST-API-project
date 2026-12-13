from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

phone_validator = RegexValidator(
    regex=r"^\+998\d{9}$",
    message="Phone number must start with +998 and contain exactly 9 digits after it.",
)


class Profile(models.Model):
    """Extra data attached to every ``User``, created automatically by a signal."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        WAITER = "waiter", "Waiter"
        CUSTOMER = "customer", "Customer"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CUSTOMER)
    phone_number = models.CharField(
        max_length=13,
        blank=True,
        validators=[phone_validator],
    )
    address = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN

    @property
    def is_waiter(self):
        return self.role == self.Role.WAITER
