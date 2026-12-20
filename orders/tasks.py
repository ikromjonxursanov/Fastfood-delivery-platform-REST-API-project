"""Background jobs.

What belongs here: anything slow, anything that talks to a third party, and
anything that must not make a customer wait. A checkout that blocks on an SMTP
handshake is a checkout that fails when the mail server is slow.

Every task is written to be **retry-safe**, because Celery will retry: tasks take
ids rather than model instances (the object may have changed, and a pickled model
is a stale snapshot), and each one re-reads state before acting.
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from core.exceptions import ApplicationError
from menu import cache as menu_cache

from .models import Order

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    autoretry_for=(OSError,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def send_order_created_notification(self, order_id):
    """Tell the customer (and the kitchen) that an order came in."""
    order = (
        Order.objects.select_related("user").prefetch_related("items").filter(pk=order_id).first()
    )
    if order is None:
        # The order was rolled back or purged; nothing to notify about. Returning
        # instead of raising keeps a dead task out of the retry queue.
        logger.warning(
            "Notification skipped, order is gone",
            extra={"event": "notification_skipped", "order_id": order_id},
        )
        return "skipped"

    lines = "\n".join(
        f"  {item.quantity} x {item.item_name} - {item.subtotal}" for item in order.items.all()
    )
    body = (
        f"Hi {order.user.username},\n\n"
        f"We received your order {order.public_id}.\n\n"
        f"{lines}\n\n"
        f"Total: {order.total_price}\n"
        f"Estimated delivery: {order.estimated_delivery_time:%Y-%m-%d %H:%M}\n"
    )

    if order.user.email:
        send_mail(
            subject=f"Order {order.public_id} received",
            message=body,
            from_email=settings.NOTIFY_EMAIL_FROM,
            recipient_list=[order.user.email],
            fail_silently=False,
        )

    _notify_kitchen_channel(f"New order {order.public_id} - {order.total_price}")

    logger.info(
        "Order notification sent",
        extra={"event": "order_notification_sent", "order_id": order_id},
    )
    return "sent"


@shared_task(bind=True, max_retries=3, retry_backoff=True)
def send_order_status_notification(self, order_id, new_status):
    """Tell the customer their order moved to ``new_status``."""
    order = Order.objects.select_related("user").filter(pk=order_id).first()
    if order is None:
        return "skipped"

    if order.user.email:
        send_mail(
            subject=f"Order {order.public_id} is now {new_status}",
            message=(f"Your order {order.public_id} is now '{order.get_status_display()}'.\n"),
            from_email=settings.NOTIFY_EMAIL_FROM,
            recipient_list=[order.user.email],
            fail_silently=True,
        )
    logger.info(
        "Status notification sent",
        extra={
            "event": "status_notification_sent",
            "order_id": order_id,
            "status": new_status,
        },
    )
    return "sent"


def _notify_kitchen_channel(message):
    """Push to the kitchen's Telegram channel.

    Stubbed: without a token configured it logs instead of calling out, so local
    development and CI need no credentials and no network.
    """
    if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_CHAT_ID:
        logger.info(
            "Telegram notification (stub)",
            extra={"event": "telegram_stub", "telegram_message": message},
        )
        return
    # Real integration would POST to the Bot API here, behind a timeout.
    logger.info(
        "Telegram notification queued",
        extra={"event": "telegram_send", "telegram_message": message},
    )


@shared_task
def cancel_stale_orders():
    """Cancel orders abandoned before confirmation and free their stock.

    Without this, an abandoned cart holds portions out of inventory forever and
    the restaurant slowly appears to be sold out.

    Each order is cancelled in its own transaction through the normal service
    path, so one failure cannot abort the whole sweep and every cancellation
    still lands in the status history.
    """
    from . import selectors, services

    cutoff = timezone.now() - timedelta(minutes=settings.ORDER_STALE_AFTER_MINUTES)
    stale_ids = list(selectors.stale_unpaid_orders(older_than=cutoff).values_list("pk", flat=True))

    cancelled = 0
    for order_id in stale_ids:
        try:
            services.cancel_order(
                order_id=order_id,
                actor=None,
                reason=f"Automatically cancelled after {settings.ORDER_STALE_AFTER_MINUTES} minutes",
            )
            cancelled += 1
        except ApplicationError:
            # Someone confirmed or cancelled it between the scan and the lock -
            # a normal race, not an error.
            continue

    logger.info(
        "Stale order sweep finished",
        extra={
            "event": "stale_orders_cancelled",
            "candidates": len(stale_ids),
            "cancelled": cancelled,
        },
    )
    return {"candidates": len(stale_ids), "cancelled": cancelled}


def report_window(*, days=1, until=None):
    """The reporting window ``[since, until)``, ending at local midnight.

    ``localtime()``, not ``now()``: the trading day ends at midnight in the
    restaurant's timezone, not at midnight UTC. With ``TIME_ZONE=Asia/Tashkent``
    the two are five hours apart, which silently moves every evening's sales
    into the wrong report.

    Split out of the task so the boundary can be asserted directly, and so a
    caller can ask for a specific day instead of always getting yesterday.
    """
    end = timezone.localtime(until) if until else timezone.localtime()
    end = end.replace(hour=0, minute=0, second=0, microsecond=0)
    return end - timedelta(days=days), end


@shared_task
def build_daily_sales_report(days=1, until_iso=None):
    """Aggregate yesterday's sales. Reporting must never run in a request.

    ``until_iso`` names the end of the window (ISO-8601, so it survives JSON
    serialisation into the broker); it defaults to the most recent local
    midnight.
    """
    from datetime import datetime

    from . import selectors

    until_at = datetime.fromisoformat(until_iso) if until_iso else None
    since, until = report_window(days=days, until=until_at)

    totals = list(selectors.daily_sales(since=since, until=until))
    top_items = list(selectors.top_selling_items(since=since, until=until))

    report = {
        "since": since.isoformat(),
        "until": until.isoformat(),
        "totals": [{key: str(value) for key, value in row.items()} for row in totals],
        "top_items": [{key: str(value) for key, value in row.items()} for row in top_items],
    }
    logger.info("Daily sales report", extra={"event": "daily_sales_report", **report})
    return report


@shared_task
def purge_expired_idempotency_records():
    """Drop idempotency records past their TTL.

    The table is append-only and would otherwise grow without bound.
    """
    from core.models import IdempotencyRecord

    deleted, _ = IdempotencyRecord.objects.filter(expires_at__lt=timezone.now()).delete()
    logger.info(
        "Idempotency records purged",
        extra={"event": "idempotency_purged", "deleted": deleted},
    )
    return deleted


@shared_task
def warm_menu_cache():
    """Bump the menu cache version so the next read repopulates it."""
    with transaction.atomic():
        version = menu_cache.invalidate()
    return version
