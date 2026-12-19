from django.db import models
from django.db.models import Q

from core.models import PublicIdModel, TimeStampedModel


class Payment(PublicIdModel, TimeStampedModel):
    """A payment attempt against an order.

    Modelled as many-attempts-per-order rather than one-to-one, because a failed
    card charge followed by a successful one is normal and both must be
    auditable. The invariant that actually matters - *at most one successful
    payment per order* - is a partial unique index, so a double-charge is
    impossible even under concurrent requests.
    """

    class Method(models.TextChoices):
        CASH = "cash", "Cash on delivery"
        CARD = "card", "Card"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=10, choices=Method.choices)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    provider_reference = models.CharField(
        max_length=128,
        blank=True,
        help_text="Identifier returned by the payment provider, for reconciliation.",
    )
    failure_reason = models.CharField(max_length=200, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
            # At most one settled payment per order - the anti-double-charge rule.
            models.UniqueConstraint(
                fields=["order"],
                condition=Q(status="succeeded"),
                name="unique_succeeded_payment_per_order",
            ),
            models.CheckConstraint(
                condition=Q(status="succeeded", paid_at__isnull=False) | ~Q(status="succeeded"),
                name="payment_succeeded_has_timestamp",
            ),
        ]
        indexes = [
            models.Index(fields=["order", "status"], name="payment_order_status_idx"),
        ]

    def __str__(self):
        return f"{self.method} {self.amount} ({self.status})"
