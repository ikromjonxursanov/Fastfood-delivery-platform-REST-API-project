from datetime import timedelta
from decimal import Decimal
from math import ceil

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F
from django.utils import timezone

from menu.models import MenuItem
from users.models import phone_validator


class Order(models.Model):
    """A customer order. Totals and the delivery estimate are derived from its items."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        PREPARING = "preparing", "Preparing"
        ON_THE_WAY = "on_the_way", "On the way"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    #: Which statuses an order may move to from its current one.
    ALLOWED_TRANSITIONS = {
        Status.PENDING: {Status.CONFIRMED, Status.CANCELLED},
        Status.CONFIRMED: {Status.PREPARING, Status.CANCELLED},
        Status.PREPARING: {Status.ON_THE_WAY, Status.CANCELLED},
        Status.ON_THE_WAY: {Status.DELIVERED},
        Status.DELIVERED: set(),
        Status.CANCELLED: set(),
    }

    #: The kitchen cooks this many portions at the same time.
    PORTIONS_PER_BATCH = 4
    #: Flat time the courier needs, in minutes.
    DELIVERY_MINUTES = 15

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="orders",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    phone_number = models.CharField(max_length=13, validators=[phone_validator])
    delivery_address = models.TextField(max_length=250)
    total_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    estimated_delivery_time = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"Order #{self.pk} - {self.user.username}"

    @property
    def is_open(self):
        """``True`` while the order has not reached a final status."""
        return self.status not in {self.Status.DELIVERED, self.Status.CANCELLED}

    def can_transition_to(self, status):
        return status in self.ALLOWED_TRANSITIONS[self.Status(self.status)]

    def calculate_total(self):
        return sum((item.subtotal for item in self.items.all()), start=Decimal("0.00"))

    def calculate_delivery_estimate(self):
        """Batches of ``PORTIONS_PER_BATCH`` portions, each as slow as the slowest dish."""
        items = list(self.items.select_related("menu_item"))
        if not items:
            return None
        total_quantity = sum(item.quantity for item in items)
        slowest_dish = max(item.menu_item.preparation_time for item in items)
        batches = ceil(total_quantity / self.PORTIONS_PER_BATCH)
        minutes = batches * slowest_dish + self.DELIVERY_MINUTES
        return (self.created_at or timezone.now()) + timedelta(minutes=minutes)

    @transaction.atomic
    def cancel(self):
        """Cancel the order and return the reserved portions to the menu stock.

        The caller must hold a lock on this order row (see
        OrderViewSet.get_locked_object), otherwise two parallel cancels can both
        pass the status check and return the stock twice. Items are updated in
        primary-key order, the same order order creation locks them in, so the
        two paths cannot deadlock each other.
        """
        for item in self.items.order_by("menu_item_id"):
            MenuItem.objects.filter(pk=item.menu_item_id).update(
                stock=F("stock") + item.quantity
            )
        self.status = self.Status.CANCELLED
        self.save(update_fields=["status", "updated_at"])

    def refresh_totals(self):
        """Recompute the derived fields once all items have been attached."""
        self.total_price = self.calculate_total()
        self.estimated_delivery_time = self.calculate_delivery_estimate()
        self.save(update_fields=["total_price", "estimated_delivery_time", "updated_at"])


class OrderItem(models.Model):
    """One line of an order. Prices are copied so later menu changes do not rewrite history."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey(
        MenuItem,
        on_delete=models.PROTECT,
        related_name="order_items",
    )
    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(50)],
    )
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "menu_item"],
                name="unique_menu_item_per_order",
            )
        ]

    def __str__(self):
        return f"{self.menu_item.name} x{self.quantity}"

    def save(self, *args, **kwargs):
        if self.unit_price is None:
            self.unit_price = self.menu_item.price
        self.subtotal = self.unit_price * self.quantity
        super().save(*args, **kwargs)
