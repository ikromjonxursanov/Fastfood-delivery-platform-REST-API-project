from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from core.models import PublicIdModel, TimeStampedModel
from users.models import phone_validator


class OrderQuerySet(models.QuerySet):
    def open(self):
        """Orders that have not reached a terminal status."""
        return self.exclude(status__in=Order.TERMINAL_STATUSES)

    def for_customer(self, user):
        return self.filter(user=user)

    def for_courier(self, user):
        return self.filter(assigned_courier=user)

    def with_details(self):
        """Join the single-valued relations the order serializer reads.

        Line items are prefetched by the selectors with an explicit ``Prefetch``
        so their ordering is deterministic; adding a plain ``prefetch_related
        ("items")`` here as well would collide with it.
        """
        return self.select_related("user", "assigned_courier", "promo_code")


class Order(PublicIdModel, TimeStampedModel):
    """A customer order.

    Money, status and history are the three things that must never be wrong
    here, so each is defended at the lowest possible level:

    * **Money** - every amount is ``Decimal(12, 2)`` and the arithmetic identity
      ``total = subtotal - discount + delivery_fee`` is a database
      ``CheckConstraint``, not a convention.
    * **Status** - transitions are declared in ``ALLOWED_TRANSITIONS`` and
      applied only by ``orders.services.transition_order`` under a row lock.
    * **History** - every transition writes an ``OrderStatusHistory`` row, so
      "who cancelled this and when" always has an answer.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        PREPARING = "preparing", "Preparing"
        ON_THE_WAY = "on_the_way", "On the way"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    #: Which statuses an order may move to from its current one.
    ALLOWED_TRANSITIONS = {
        Status.PENDING: frozenset({Status.CONFIRMED, Status.CANCELLED}),
        Status.CONFIRMED: frozenset({Status.PREPARING, Status.CANCELLED}),
        Status.PREPARING: frozenset({Status.ON_THE_WAY, Status.CANCELLED}),
        Status.ON_THE_WAY: frozenset({Status.DELIVERED, Status.CANCELLED}),
        Status.DELIVERED: frozenset(),
        Status.CANCELLED: frozenset(),
    }

    #: Statuses from which the *customer* may still cancel. Once the kitchen has
    #: started cooking, the food is already a cost - only staff may write it off.
    CUSTOMER_CANCELLABLE_STATUSES = frozenset({Status.PENDING, Status.CONFIRMED})

    #: Statuses a courier may set, and only on an order assigned to them.
    COURIER_SETTABLE_STATUSES = frozenset({Status.DELIVERED})

    #: No further transition is possible from these.
    TERMINAL_STATUSES = frozenset({Status.DELIVERED, Status.CANCELLED})

    #: Statuses that still hold a stock reservation.
    STOCK_HOLDING_STATUSES = frozenset(
        {Status.PENDING, Status.CONFIRMED, Status.PREPARING, Status.ON_THE_WAY}
    )

    #: The kitchen cooks this many portions simultaneously.
    PORTIONS_PER_BATCH = 4
    #: Flat time the courier needs, in minutes.
    DELIVERY_MINUTES = 15

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        help_text="PROTECT: deleting a customer must never erase sales history.",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    phone_number = models.CharField(max_length=13, validators=[phone_validator])
    delivery_address = models.TextField(max_length=250)
    delivery_latitude = models.DecimalField(max_digits=8, decimal_places=6, null=True, blank=True)
    delivery_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    notes = models.CharField(max_length=250, blank=True)

    # --- money ---------------------------------------------------------------
    subtotal_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    delivery_fee = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    promo_code = models.ForeignKey(
        "orders.PromoCode",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="orders",
    )

    # --- fulfilment ------------------------------------------------------------
    assigned_courier = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deliveries",
    )
    estimated_delivery_time = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.CharField(max_length=200, blank=True)

    objects = OrderQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            # Customer's own order history ("my orders" screen).
            models.Index(fields=["user", "-created_at"], name="order_user_created_idx"),
            # Kitchen queue: open orders of one status, oldest first.
            models.Index(fields=["status", "created_at"], name="order_status_created_idx"),
            # Courier's assignment list.
            models.Index(fields=["assigned_courier", "status"], name="order_courier_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(subtotal_amount__gte=0)
                & Q(discount_amount__gte=0)
                & Q(delivery_fee__gte=0)
                & Q(total_price__gte=0),
                name="order_amounts_non_negative",
            ),
            # The arithmetic identity of the receipt. If application code ever
            # computes a total inconsistently, the write fails here instead of
            # silently shipping a wrong invoice.
            models.CheckConstraint(
                condition=Q(
                    total_price=F("subtotal_amount") - F("discount_amount") + F("delivery_fee")
                ),
                name="order_total_matches_components",
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__lte=F("subtotal_amount")),
                name="order_discount_not_above_subtotal",
            ),
            # Coordinates are either both absent or both present and in range -
            # a half-set location is worse than none for a dispatch screen.
            models.CheckConstraint(
                condition=(
                    Q(delivery_latitude__isnull=True, delivery_longitude__isnull=True)
                    | (
                        Q(delivery_latitude__gte=Decimal("-90"))
                        & Q(delivery_latitude__lte=Decimal("90"))
                        & Q(delivery_longitude__gte=Decimal("-180"))
                        & Q(delivery_longitude__lte=Decimal("180"))
                    )
                ),
                name="order_coordinates_valid",
            ),
            models.CheckConstraint(
                condition=Q(status="cancelled", cancelled_at__isnull=False)
                | ~Q(status="cancelled"),
                name="order_cancelled_has_timestamp",
            ),
            models.CheckConstraint(
                condition=Q(status="delivered", delivered_at__isnull=False)
                | ~Q(status="delivered"),
                name="order_delivered_has_timestamp",
            ),
        ]

    def __str__(self):
        return f"Order {self.public_id} ({self.status})"

    # --- derived state ---------------------------------------------------------

    @property
    def is_open(self):
        return self.status not in self.TERMINAL_STATUSES

    @property
    def holds_stock(self):
        return self.status in self.STOCK_HOLDING_STATUSES

    def allowed_transitions(self):
        return self.ALLOWED_TRANSITIONS[self.Status(self.status)]

    def can_transition_to(self, status):
        return status in self.allowed_transitions()
