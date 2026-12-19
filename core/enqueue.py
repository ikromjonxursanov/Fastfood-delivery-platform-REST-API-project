"""Best-effort task dispatch.

A side effect scheduled with ``transaction.on_commit`` runs *after* the database
transaction has committed. If it raises, the exception propagates out of the
view and the client gets a 500 - for work that already succeeded.

That failure mode is worse than the problem it reports. A broker outage would
turn every successful checkout into an error, the client would retry, and the
retry would collide with the order, stock reservation and promo redemption the
"failed" request had already committed. (Observed exactly once, in a smoke test
against a stopped Redis: the order was created, the response was a 500, and the
retry came back ``PROMO_EXHAUSTED``.)

So: enqueue failures are logged at ERROR and swallowed. The authoritative state
is in Postgres; a notification is not.

**Known limitation.** A dropped enqueue means a lost notification. The robust
answer is a transactional outbox - write the message to a table inside the same
transaction and have a relay deliver it - which is worth building once
notifications become business-critical rather than informational. See
DECISIONS.md.
"""

import logging

logger = logging.getLogger(__name__)


def safe_delay(task, *args, **kwargs):
    """Queue ``task``, never letting a broker failure reach the caller."""
    try:
        return task.delay(*args, **kwargs)
    except Exception:
        logger.exception(
            "Failed to enqueue task; the database write already committed",
            extra={
                "event": "task_enqueue_failed",
                "task_name": getattr(task, "name", str(task)),
                "task_args": [str(arg) for arg in args],
            },
        )
        return None
