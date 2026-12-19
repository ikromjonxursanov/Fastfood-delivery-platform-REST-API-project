from django.conf import settings
from django.db import models


class OrderStatusHistory(models.Model):
    """An append-only audit trail of every status change.

    Written by ``orders.services.transition_order`` inside the same transaction
    as the change itself, so the log can never disagree with the order. Support
    questions ("who cancelled this?", "how long did it sit in the kitchen?") are
    answered from this table rather than from guesswork.
    """

    order = models.ForeignKey(
        "orders.Order", on_delete=models.CASCADE, related_name="status_history"
    )
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_status_changes",
        help_text="NULL when the change was made by a scheduled task.",
    )
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name_plural = "order status history"
        indexes = [
            models.Index(fields=["order", "created_at"], name="statushist_order_created_idx"),
        ]

    def __str__(self):
        return f"{self.order_id}: {self.from_status or '-'} -> {self.to_status}"
