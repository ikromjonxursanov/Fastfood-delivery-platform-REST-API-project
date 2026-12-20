"""All order write operations.

This module is the only place that changes an order. Views parse and authorise;
services decide and persist. That separation is what lets the same rules apply
to an HTTP request, a Celery task and a management command without duplication.

Three concurrency rules are followed everywhere here:

1. **Lock before you look.** Any check whose result is then written back
   (stock levels, order status, promo usage) happens *after* a
   ``select_for_update()`` on the row being checked. Reading first and writing
   second is a lost-update bug no matter how small the window looks.
2. **One global lock order.** Rows are always locked in ascending primary-key
   order, so two transactions can never hold the lock the other needs.
3. **Side effects after commit.** Notifications and cache invalidation run in
   ``transaction.on_commit``, so nothing is announced that might still roll back.
"""

import logging
from datetime import timedelta
from decimal import Decimal
from math import ceil

from django.db import transaction
from django.db.models import Case, F, IntegerField, Q, When
from django.utils import timezone

from core.enqueue import safe_delay
from core.exceptions import (
    ApplicationError,
    ConflictError,
    ErrorCode,
    InvalidStatusTransition,
    OutOfStockError,
    PaymentError,
    PromoCodeError,
)
from menu import selectors as menu_selectors
from users.models import Profile
from users.permissions import get_role, is_courier, is_staff_member

from .models import Order, OrderItem, OrderStatusHistory, Payment, PromoCode, PromoRedemption

logger = logging.getLogger(__name__)

ZERO = Decimal("0.00")


# --------------------------------------------------------------------------- pricing


def _quantize(amount):
    """Round to cents once, at the boundary, so no fraction leaks into storage."""
    return Decimal(amount).quantize(Decimal("0.01"))


def calculate_delivery_estimate(*, items, start, preparation_times):
    """Minutes of cooking plus a flat courier time.

    The kitchen cooks ``PORTIONS_PER_BATCH`` portions at once and a batch takes
    as long as its slowest dish.
    """
    if not items:
        return None
    total_quantity = sum(item["quantity"] for item in items)
    slowest = max(preparation_times[item["menu_item_id"]] for item in items)
    batches = ceil(total_quantity / Order.PORTIONS_PER_BATCH)
    return start + timedelta(minutes=batches * slowest + Order.DELIVERY_MINUTES)


# ------------------------------------------------------------------------ promo codes


def resolve_promo_code(*, code, user, subtotal, lock=False):
    """Validate a promo code against a subtotal and return ``(promo, discount)``.

    ``lock=True`` takes a row lock, which the caller needs when it is about to
    increment ``used_count``. Read-only validation (the "check this code" screen)
    does not lock, because holding a lock across a user-facing request would let
    one client serialise everyone else's checkout.
    """
    normalised = (code or "").strip().upper()
    if not normalised:
        raise PromoCodeError("No promo code supplied.", code=ErrorCode.PROMO_INVALID)

    queryset = PromoCode.objects.filter(code=normalised)
    if lock:
        queryset = queryset.select_for_update()
    promo = queryset.first()

    # Deliberately identical message and code for "no such code" and "disabled":
    # distinguishing them turns the endpoint into an oracle for enumerating
    # valid codes.
    if promo is None or not promo.is_active:
        raise PromoCodeError("This promo code is not valid.", code=ErrorCode.PROMO_INVALID)

    if not promo.is_within_window():
        raise PromoCodeError("This promo code is no longer valid.", code=ErrorCode.PROMO_EXPIRED)

    if promo.is_exhausted:
        raise PromoCodeError(
            "This promo code has reached its usage limit.", code=ErrorCode.PROMO_EXHAUSTED
        )

    if subtotal < promo.min_order_amount:
        raise PromoCodeError(
            f"This promo code requires a minimum order of {promo.min_order_amount}.",
            code=ErrorCode.PROMO_NOT_ELIGIBLE,
            details={"min_order_amount": str(promo.min_order_amount)},
        )

    used_by_user = PromoRedemption.objects.filter(promo_code=promo, user=user).count()
    if used_by_user >= promo.per_user_limit:
        raise PromoCodeError(
            "You have already used this promo code.",
            code=ErrorCode.PROMO_EXHAUSTED,
            details={"per_user_limit": promo.per_user_limit},
        )

    return promo, _quantize(promo.discount_for(subtotal))


def _within_limit_q(promo):
    """``Q`` that matches ``promo`` only while it still has capacity left."""
    if promo.usage_limit is None:
        return Q()
    return Q(used_count__lt=promo.usage_limit)


def _redeem_promo(*, promo, user, order, discount):
    """Consume one use of ``promo``. The caller must already hold its row lock.

    The UPDATE is conditional as well as locked. Belt and braces: if a future
    refactor ever drops the ``select_for_update()``, the ``WHERE used_count <
    usage_limit`` clause still refuses to oversell the promotion, and the
    affected-row count tells us it refused.
    """
    updated = (
        PromoCode.objects.filter(pk=promo.pk)
        .filter(_within_limit_q(promo))
        .update(used_count=F("used_count") + 1)
    )
    if not updated:
        raise PromoCodeError(
            "This promo code has reached its usage limit.", code=ErrorCode.PROMO_EXHAUSTED
        )
    PromoRedemption.objects.create(
        promo_code=promo, user=user, order=order, discount_amount=discount
    )


# ---------------------------------------------------------------------------- checkout


@transaction.atomic
def create_order(
    *,
    user,
    phone_number,
    delivery_address,
    items,
    notes="",
    delivery_latitude=None,
    delivery_longitude=None,
    promo_code=None,
    delivery_fee=ZERO,
):
    """Create an order with its items, reserving stock atomically.

    ``items`` is a list of ``{"menu_item_id": int, "quantity": int}``.

    Everything below happens in one transaction: either the order, its lines, the
    stock decrement and the promo redemption all land, or none of them do. A
    partial checkout - stock taken but no order row - is the one outcome that
    cannot be allowed, because nothing would ever give the portions back.
    """
    if not items:
        raise ApplicationError("An order must contain at least one item.")

    requested = {item["menu_item_id"]: item["quantity"] for item in items}

    # Locked in ascending pk order: see rule 2 at the top of this module.
    locked = {
        menu_item.pk: menu_item
        for menu_item in menu_selectors.lock_items_for_update(requested.keys())
    }

    unavailable = {}
    for menu_item_id, quantity in requested.items():
        menu_item = locked.get(menu_item_id)
        if menu_item is None or menu_item.is_archived or not menu_item.category.is_active:
            unavailable[str(menu_item_id)] = "This dish is no longer on the menu."
        elif not menu_item.is_available:
            unavailable[str(menu_item_id)] = f"'{menu_item.name}' is currently unavailable."
        elif quantity > menu_item.stock:
            unavailable[str(menu_item_id)] = (
                f"Only {menu_item.stock} portion(s) of '{menu_item.name}' left in stock."
            )
    if unavailable:
        raise OutOfStockError(
            "Some dishes are not available in the requested quantity.",
            details={"items": unavailable},
        )

    subtotal = _quantize(
        sum(
            (locked[menu_item_id].price * quantity for menu_item_id, quantity in requested.items()),
            start=ZERO,
        )
    )

    promo = None
    discount = ZERO
    if promo_code:
        promo, discount = resolve_promo_code(
            code=promo_code, user=user, subtotal=subtotal, lock=True
        )

    delivery_fee = _quantize(delivery_fee)
    order = Order.objects.create(
        user=user,
        phone_number=phone_number,
        delivery_address=delivery_address,
        delivery_latitude=delivery_latitude,
        delivery_longitude=delivery_longitude,
        notes=notes,
        subtotal_amount=subtotal,
        discount_amount=discount,
        delivery_fee=delivery_fee,
        total_price=subtotal - discount + delivery_fee,
        promo_code=promo,
    )

    OrderItem.objects.bulk_create(
        [
            OrderItem(
                order=order,
                menu_item=locked[menu_item_id],
                # The snapshot: history must not change when the menu does.
                item_name=locked[menu_item_id].name,
                item_description=locked[menu_item_id].description,
                quantity=quantity,
                unit_price=locked[menu_item_id].price,
                subtotal=_quantize(locked[menu_item_id].price * quantity),
                reserved_quantity=quantity,
            )
            for menu_item_id, quantity in requested.items()
        ]
    )

    _decrement_stock(requested)

    if promo is not None:
        _redeem_promo(promo=promo, user=user, order=order, discount=discount)

    order.estimated_delivery_time = calculate_delivery_estimate(
        items=[{"menu_item_id": k, "quantity": v} for k, v in requested.items()],
        start=order.created_at or timezone.now(),
        preparation_times={pk: item.preparation_time for pk, item in locked.items()},
    )
    order.save(update_fields=["estimated_delivery_time", "updated_at"])

    OrderStatusHistory.objects.create(
        order=order, from_status="", to_status=order.status, changed_by=user, reason="Order placed"
    )

    logger.info(
        "Order created",
        extra={
            "event": "order_created",
            "order_id": order.pk,
            "order_public_id": str(order.public_id),
            "user_id": user.id,
            "total_price": str(order.total_price),
            "item_count": len(requested),
        },
    )

    # Queued only once the transaction commits - an order that rolls back must
    # never send a confirmation.
    transaction.on_commit(lambda: _queue_order_created_notification(order.pk))

    return order


def _decrement_stock(requested):
    """Apply the whole reservation in a single ``UPDATE``.

    A ``CASE`` expression keeps checkout at a constant number of round trips
    regardless of cart size, and keeps the arithmetic (``stock - quantity``) in
    the database rather than reading a value into Python and writing it back.
    The rows are already locked so the values cannot have moved; the
    ``PositiveIntegerField`` check constraint is the last line of defence
    against ever storing a negative stock.
    """
    from menu.models import MenuItem

    MenuItem.objects.filter(pk__in=requested.keys()).update(
        stock=Case(
            *[
                When(pk=menu_item_id, then=F("stock") - quantity)
                for menu_item_id, quantity in sorted(requested.items())
            ],
            default=F("stock"),
            output_field=IntegerField(),
        )
    )


def _queue_order_created_notification(order_id):
    from .tasks import send_order_created_notification

    # safe_delay: this runs after commit, so a broker outage must not turn a
    # successful checkout into a 500 the client would then retry.
    safe_delay(send_order_created_notification, order_id)


# ------------------------------------------------------------------- state transitions


def _actor_may_transition(*, order, new_status, actor):
    """Authorise a transition by role *and* relationship to this order."""
    if actor is None:
        return True  # scheduled task acting as the system

    if is_staff_member(actor):
        return True

    if is_courier(actor):
        return (
            order.assigned_courier_id == actor.id and new_status in Order.COURIER_SETTABLE_STATUSES
        )

    # Customers may only cancel, and only their own order, and only before the
    # kitchen has committed resources to it.
    return (
        order.user_id == actor.id
        and new_status == Order.Status.CANCELLED
        and order.status in Order.CUSTOMER_CANCELLABLE_STATUSES
    )


@transaction.atomic
def transition_order(*, order_id, new_status, actor=None, reason="", authorise=True):
    """Move an order to ``new_status`` safely.

    ``authorise=False`` records ``actor`` in the audit trail but skips the role
    check. It is for transitions that are a *consequence* of an operation the
    caller was already authorised to perform - a customer may not confirm their
    own order, but paying for it confirms it, and the history should still show
    who paid rather than an anonymous system entry.

    The row is re-read ``FOR UPDATE`` before anything is validated. This is the
    whole point of the function: the caller's in-memory copy may already be
    stale, and validating against it would let two concurrent requests both pass
    a check that only one of them may pass - for example cancelling and
    confirming at the same moment, which previously left an order "confirmed"
    with its stock already returned.
    """
    # of=("self",) locks the order row only. Without it, the LEFT JOIN that
    # select_related() adds for the nullable promo_code makes Postgres reject the
    # statement outright ("FOR UPDATE cannot be applied to the nullable side of
    # an outer join") - and locking the promo row here would be wrong anyway.
    order = (
        Order.objects.select_for_update(of=("self",))
        .select_related("user", "promo_code")
        .get(pk=order_id)
    )
    new_status = Order.Status(new_status)
    previous_status = Order.Status(order.status)

    if new_status == previous_status:
        raise ConflictError(
            f"The order is already '{new_status.value}'.",
            details={"current_status": previous_status.value},
        )

    if not order.can_transition_to(new_status):
        allowed = sorted(status.value for status in order.allowed_transitions())
        raise InvalidStatusTransition(
            f"Cannot change status from '{previous_status.value}' to '{new_status.value}'.",
            details={
                "current_status": previous_status.value,
                "allowed_statuses": allowed,
            },
        )

    if authorise and not _actor_may_transition(order=order, new_status=new_status, actor=actor):
        # 409 rather than 403: the caller *does* have access to this order, the
        # transition is simply not theirs to make from this state.
        raise InvalidStatusTransition(
            f"Your role may not move this order to '{new_status.value}'.",
            details={
                "current_status": previous_status.value,
                "role": get_role(actor) or Profile.Role.CUSTOMER,
            },
        )

    now = timezone.now()
    changed_fields = ["status", "updated_at"]
    order.status = new_status

    if new_status == Order.Status.CONFIRMED:
        order.confirmed_at = now
        changed_fields.append("confirmed_at")
    elif new_status == Order.Status.DELIVERED:
        order.delivered_at = now
        changed_fields.append("delivered_at")
    elif new_status == Order.Status.CANCELLED:
        order.cancelled_at = now
        order.cancellation_reason = reason[:200]
        changed_fields += ["cancelled_at", "cancellation_reason"]
        _release_stock(order)

    # update_fields, never a bare save(): a full-row write would clobber any
    # column another transaction legitimately changed while we held the lock.
    order.save(update_fields=changed_fields)

    OrderStatusHistory.objects.create(
        order=order,
        from_status=previous_status.value,
        to_status=new_status.value,
        changed_by=actor,
        reason=reason[:200],
    )

    logger.info(
        "Order status changed",
        extra={
            "event": "order_status_changed",
            "order_id": order.pk,
            "from_status": previous_status.value,
            "to_status": new_status.value,
            "actor_id": getattr(actor, "id", None),
        },
    )

    transition_status = new_status.value
    transaction.on_commit(lambda: _queue_status_notification(order.pk, transition_status))

    return order


def _release_stock(order):
    """Return reserved portions to the menu and mark the reservation consumed.

    Driven by ``OrderItem.reserved_quantity`` rather than by ``quantity``, which
    makes it idempotent: the same line can never be restocked twice, and a line
    that never reserved anything (admin-created order, imported data) restocks
    nothing instead of inventing inventory.
    """
    from menu.models import MenuItem

    lines = list(
        order.items.select_for_update()
        .filter(reserved_quantity__gt=0, menu_item__isnull=False)
        .order_by("menu_item_id")
    )
    for line in lines:
        MenuItem.objects.filter(pk=line.menu_item_id).update(
            stock=F("stock") + line.reserved_quantity
        )
    if lines:
        order.items.filter(pk__in=[line.pk for line in lines]).update(reserved_quantity=0)
        logger.info(
            "Stock released",
            extra={
                "event": "stock_released",
                "order_id": order.pk,
                "lines": len(lines),
            },
        )


def _queue_status_notification(order_id, new_status):
    from .tasks import send_order_status_notification

    safe_delay(send_order_status_notification, order_id, new_status)


def cancel_order(*, order_id, actor=None, reason=""):
    """Cancel an order and return its reserved portions to stock."""
    return transition_order(
        order_id=order_id,
        new_status=Order.Status.CANCELLED,
        actor=actor,
        reason=reason or "Cancelled",
    )


@transaction.atomic
def assign_courier(*, order_id, courier, actor=None):
    """Assign a courier to an order, under the order's row lock."""
    order = Order.objects.select_for_update().get(pk=order_id)

    if not order.is_open:
        raise ConflictError("A finished order cannot be assigned to a courier.")
    if get_role(courier) != Profile.Role.COURIER:
        raise ApplicationError("The selected user is not a courier.")

    order.assigned_courier = courier
    order.save(update_fields=["assigned_courier", "updated_at"])

    OrderStatusHistory.objects.create(
        order=order,
        from_status=order.status,
        to_status=order.status,
        changed_by=actor,
        reason=f"Assigned to courier {courier.username}",
    )
    return order


# ----------------------------------------------------------------------------- payments


@transaction.atomic
def pay_order(*, order_id, method, actor=None):
    """Record a payment for an order.

    The provider call is stubbed, but the surrounding guarantees are the real
    ones: the order row is locked, an already-settled order is rejected, and the
    partial unique index on ``(order) WHERE status='succeeded'`` makes a double
    charge impossible even if two requests slip past the check.
    """
    order = Order.objects.select_for_update().get(pk=order_id)

    if order.status == Order.Status.CANCELLED:
        raise ConflictError("A cancelled order cannot be paid.")

    if order.payments.filter(status=Payment.Status.SUCCEEDED).exists():
        raise PaymentError(
            "This order has already been paid.", code=ErrorCode.PAYMENT_ALREADY_SETTLED
        )

    payment = Payment.objects.create(
        order=order,
        amount=order.total_price,
        method=method,
        status=Payment.Status.PENDING,
    )

    # --- provider integration boundary -----------------------------------
    # A real gateway call goes here. It must stay *outside* the row lock in a
    # production system (network latency must not hold a database lock); the
    # usual shape is: create a PENDING payment, commit, call the provider, then
    # settle it from the provider's webhook.
    payment.status = Payment.Status.SUCCEEDED
    payment.paid_at = timezone.now()
    payment.provider_reference = f"stub-{payment.public_id}"
    payment.save(update_fields=["status", "paid_at", "provider_reference", "updated_at"])

    logger.info(
        "Payment settled",
        extra={
            "event": "payment_settled",
            "order_id": order.pk,
            "payment_id": payment.pk,
            "amount": str(payment.amount),
            "method": method,
        },
    )

    # Paying confirms a pending order; anything further along stays as it is.
    # authorise=False because this is the payment confirming the order, not the
    # customer claiming the right to confirm it themselves.
    if order.status == Order.Status.PENDING:
        transition_order(
            order_id=order.pk,
            new_status=Order.Status.CONFIRMED,
            actor=actor,
            reason="Payment received",
            authorise=False,
        )

    return payment
