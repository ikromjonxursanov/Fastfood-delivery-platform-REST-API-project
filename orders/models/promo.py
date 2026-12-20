from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from core.models import TimeStampedModel


class PromoCodeQuerySet(models.QuerySet):
    def usable(self, *, at=None):
        """Codes that are active and inside their validity window right now."""
        at = at or timezone.now()
        return self.filter(is_active=True, valid_from__lte=at).filter(
            Q(valid_until__isnull=True) | Q(valid_until__gte=at)
        )


class PromoCode(TimeStampedModel):
    """A discount code.

    ``used_count`` is the dangerous field: it is a shared counter that every
    concurrent checkout wants to increment, which is the textbook lost-update
    race. It is only ever touched inside ``orders.services`` under
    ``select_for_update()``, and the database additionally refuses to let it
    pass ``usage_limit`` via a ``CheckConstraint`` - so even a bug in that code
    cannot oversell the promotion.
    """

    class DiscountType(models.TextChoices):
        PERCENT = "percent", "Percentage"
        FIXED = "fixed", "Fixed amount"

    code = models.CharField(
        max_length=32,
        unique=True,
        help_text="Stored upper-cased so lookups are case-insensitive without a function index.",
    )
    description = models.CharField(max_length=200, blank=True)
    discount_type = models.CharField(max_length=10, choices=DiscountType.choices)
    value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text="Percentage (0-100) or a fixed amount, depending on discount_type.",
    )
    min_order_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    max_discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Caps a percentage discount; ignored for fixed-amount codes.",
    )
    valid_from = models.DateTimeField(default=timezone.now)
    valid_until = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(
        null=True, blank=True, help_text="Total redemptions allowed; NULL means unlimited."
    )
    per_user_limit = models.PositiveSmallIntegerField(
        default=1, help_text="Redemptions allowed per customer."
    )
    used_count = models.PositiveIntegerField(default=0, editable=False)
    is_active = models.BooleanField(default=True, db_index=True)

    objects = PromoCodeQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(value__gt=0), name="promo_value_positive"),
            models.CheckConstraint(
                condition=~Q(discount_type="percent") | Q(value__lte=Decimal("100")),
                name="promo_percent_at_most_100",
            ),
            models.CheckConstraint(
                condition=Q(min_order_amount__gte=0), name="promo_min_order_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True) | Q(valid_until__gt=F("valid_from")),
                name="promo_valid_window_ordered",
            ),
            # The backstop against overselling a promotion.
            models.CheckConstraint(
                condition=Q(usage_limit__isnull=True) | Q(used_count__lte=F("usage_limit")),
                name="promo_used_count_within_limit",
            ),
        ]
        indexes = [
            models.Index(
                fields=["is_active", "valid_from", "valid_until"], name="promo_window_idx"
            ),
        ]

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    @property
    def is_exhausted(self):
        return self.usage_limit is not None and self.used_count >= self.usage_limit

    def is_within_window(self, *, at=None):
        at = at or timezone.now()
        return self.valid_from <= at and (self.valid_until is None or at <= self.valid_until)

    def discount_for(self, subtotal):
        """Discount for ``subtotal``, never exceeding the subtotal itself.

        Clamping matters: an unclamped fixed-amount code larger than the order
        would produce a negative total, which the order's check constraint would
        then reject at write time - a 500 instead of a sensible receipt.
        """
        if self.discount_type == self.DiscountType.PERCENT:
            discount = (subtotal * self.value / Decimal("100")).quantize(Decimal("0.01"))
            if self.max_discount_amount is not None:
                discount = min(discount, self.max_discount_amount)
        else:
            discount = self.value
        return min(discount, subtotal)


class PromoRedemption(TimeStampedModel):
    """One customer's use of one promo code on one order.

    The unique constraint on ``(promo_code, order)`` is what makes applying a
    code idempotent, and counting rows per user is how ``per_user_limit`` is
    enforced without trusting a mutable counter.
    """

    promo_code = models.ForeignKey(PromoCode, on_delete=models.PROTECT, related_name="redemptions")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="promo_redemptions"
    )
    order = models.OneToOneField(
        "orders.Order", on_delete=models.CASCADE, related_name="promo_redemption"
    )
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["promo_code", "order"], name="unique_promo_per_order"),
        ]
        indexes = [
            models.Index(fields=["promo_code", "user"], name="promo_redemption_user_idx"),
        ]

    def __str__(self):
        return f"{self.promo_code_id} -> order {self.order_id}"
