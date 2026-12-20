"""``Idempotency-Key`` support for unsafe, resource-creating endpoints.

The problem it solves: a double-clicked checkout button, or a mobile client
retrying after a timeout it cannot distinguish from a failure, would otherwise
create two orders and reserve stock twice. Retrying must be safe, because the
client genuinely cannot tell "the request never arrived" from "the response
never came back".

How it works (the Stripe model):

1. The client sends ``Idempotency-Key: <uuid>`` with the request.
2. The server tries to ``INSERT`` a record for ``(user, endpoint, key)``.
   The unique constraint is the lock: exactly one concurrent request wins.
3. The winner runs the handler and stores the response.
4. A later retry with the same key replays the stored response verbatim instead
   of executing the handler again.
5. A retry that arrives while the first is still running gets ``409`` - it must
   wait rather than racing it.

Only successful (2xx) responses are stored. A failed request releases the key so
that a legitimate retry can actually retry.
"""

import hashlib
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.response import Response

from .exceptions import ApplicationError, ConflictError, ErrorCode
from .models import IdempotencyRecord

logger = logging.getLogger(__name__)

HEADER = "Idempotency-Key"
MAX_KEY_LENGTH = 200

#: An IN_PROGRESS record older than this is assumed to belong to a crashed
#: worker and may be taken over - otherwise a single crash would poison that key
#: until it expired.
IN_PROGRESS_TIMEOUT = timedelta(minutes=2)


def fingerprint(payload):
    """Stable hash of a request payload.

    ``sort_keys`` makes the hash independent of JSON key order, so a client that
    serialises its body differently on retry is not mistaken for a key reuse.
    """
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _replay(record):
    response = Response(record.response_body, status=record.response_status)
    # Tells the client its retry was deduplicated rather than re-executed.
    response["Idempotent-Replay"] = "true"
    logger.info(
        "Idempotent replay",
        extra={
            "event": "idempotency_replay",
            "endpoint": record.endpoint,
            "idempotency_key": record.key,
        },
    )
    return response


def run_idempotent(*, request, endpoint, handler, required=False):
    """Execute ``handler`` at most once per ``(user, endpoint, key)``.

    Returns the handler's response, or a replay of a previous one.
    """
    key = (request.headers.get(HEADER) or "").strip()

    if not key:
        if required:
            raise ApplicationError(
                f"This endpoint requires an {HEADER} header.",
                code=ErrorCode.IDEMPOTENCY_KEY_REQUIRED,
            )
        # Opt-in: clients that do not send a key keep the plain behaviour.
        return handler()

    if len(key) > MAX_KEY_LENGTH:
        raise ApplicationError(
            f"{HEADER} must be at most {MAX_KEY_LENGTH} characters.",
            code=ErrorCode.VALIDATION_ERROR,
        )

    request_hash = fingerprint(request.data)
    expires_at = timezone.now() + timedelta(seconds=settings.IDEMPOTENCY_TTL_SECONDS)

    try:
        # Its own atomic block: this row must be committed and visible to other
        # transactions *before* the handler starts, otherwise a concurrent retry
        # would not see it and both would run.
        with transaction.atomic():
            record = IdempotencyRecord.objects.create(
                key=key,
                user=request.user,
                endpoint=endpoint,
                request_fingerprint=request_hash,
                expires_at=expires_at,
            )
    except IntegrityError:
        record = _resolve_existing(
            key=key, user=request.user, endpoint=endpoint, request_hash=request_hash
        )
        if isinstance(record, Response):
            return record

    try:
        response = handler()
    except Exception:
        # Release the key so a corrected or retried request can proceed. The
        # business transaction has already rolled back on its own.
        IdempotencyRecord.objects.filter(pk=record.pk).delete()
        raise

    if 200 <= response.status_code < 300:
        # render() populates response.data -> response_body as plain JSON.
        IdempotencyRecord.objects.filter(pk=record.pk).update(
            state=IdempotencyRecord.State.COMPLETED,
            response_status=response.status_code,
            response_body=response.data,
            updated_at=timezone.now(),
        )
    else:
        IdempotencyRecord.objects.filter(pk=record.pk).delete()

    return response


def _resolve_existing(*, key, user, endpoint, request_hash):
    """Decide what a request whose key already exists should get."""
    record = IdempotencyRecord.objects.filter(key=key, user=user, endpoint=endpoint).first()
    if record is None:
        # The winner finished and its key expired between our INSERT failing and
        # this read. Treating it as a conflict is the safe answer: we cannot
        # prove the original did not create anything.
        raise ConflictError(
            "This Idempotency-Key is being processed. Retry shortly.",
            code=ErrorCode.IDEMPOTENCY_IN_PROGRESS,
        )

    if record.request_fingerprint != request_hash:
        # Same key, different body: a client bug. Replaying the first response
        # would hide it and silently drop the second order.
        raise ApplicationError(
            f"This {HEADER} was already used with a different request body.",
            code=ErrorCode.IDEMPOTENCY_KEY_REUSE,
            details={"idempotency_key": key},
        )

    if record.state == IdempotencyRecord.State.COMPLETED:
        return _replay(record)

    if timezone.now() - record.created_at > IN_PROGRESS_TIMEOUT:
        # The original worker died. Take the key over rather than leaving the
        # client permanently unable to retry.
        logger.warning(
            "Taking over a stale idempotency key",
            extra={"event": "idempotency_takeover", "endpoint": endpoint, "idempotency_key": key},
        )
        IdempotencyRecord.objects.filter(pk=record.pk).update(
            created_at=timezone.now(), updated_at=timezone.now()
        )
        return record

    raise ConflictError(
        "A request with this Idempotency-Key is still being processed.",
        code=ErrorCode.IDEMPOTENCY_IN_PROGRESS,
        details={"idempotency_key": key},
    )


class IdempotentCreateMixin:
    """Mixin that routes a viewset action through :func:`run_idempotent`."""

    #: Logical endpoint name; part of the uniqueness scope so the same key may
    #: legitimately be reused on a different endpoint.
    idempotency_endpoint = None
    idempotency_required = False

    def run_idempotent_action(self, request, handler):
        return run_idempotent(
            request=request,
            endpoint=self.idempotency_endpoint or self.__class__.__name__,
            handler=handler,
            required=self.idempotency_required,
        )
