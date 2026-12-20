"""Shared model building blocks."""

import uuid

from django.db import models


class TimeStampedModel(models.Model):
    """``created_at``/``updated_at`` on every table, declared in exactly one place."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class PublicIdModel(models.Model):
    """Adds a non-enumerable public identifier.

    The integer primary key stays - it keeps foreign keys and indexes narrow -
    but it never appears in a URL. Clients address the resource by ``public_id``,
    so ``/orders/4213/`` cannot be used to probe how many orders exist, and a
    leaked identifier cannot be incremented into someone else's record.
    """

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)

    class Meta:
        abstract = True


class IdempotencyRecord(TimeStampedModel):
    """Durable record of an ``Idempotency-Key``, used to replay responses.

    Stored in Postgres rather than Redis on purpose: an idempotency guarantee
    that evaporates on a cache flush is not a guarantee. The unique constraint
    is what actually serialises concurrent retries - two parallel requests race
    to INSERT and exactly one wins, the loser replays or is told to wait.
    """

    class State(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"

    key = models.CharField(max_length=200)
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="idempotency_records",
    )
    endpoint = models.CharField(max_length=200)
    # Hash of the request body: replaying a key with a *different* payload is a
    # client bug, and silently returning the first response would hide it.
    request_fingerprint = models.CharField(max_length=64)
    state = models.CharField(max_length=20, choices=State.choices, default=State.IN_PROGRESS)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "endpoint", "key"],
                name="unique_idempotency_key_per_user_endpoint",
            )
        ]
        indexes = [models.Index(fields=["expires_at"], name="idem_expires_idx")]

    def __str__(self):
        return f"{self.endpoint}:{self.key} ({self.state})"
