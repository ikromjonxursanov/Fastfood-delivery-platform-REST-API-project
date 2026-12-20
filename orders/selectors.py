"""Read-side queries for orders.

Visibility is enforced here, not in the views. ``orders_for(actor)`` is the
single source of truth for "which orders may this person see", so the list
endpoint, the detail endpoint and every future report inherit the same rule -
which is what makes IDOR a structural impossibility rather than a per-view
checklist item.
"""

from django.db.models import Count, Prefetch, Sum

from users.permissions import is_courier, is_staff_member

from .models import Order, OrderItem, OrderStatusHistory


def orders_for(actor):
    """Every order ``actor`` is allowed to see, with reads already optimised.

    * staff    - every order
    * courier  - only orders assigned to them
    * customer - only their own
    """
    queryset = Order.objects.with_details().prefetch_related(
        # An explicit Prefetch keeps the line ordering deterministic, which the
        # frontend relies on to render a stable receipt.
        Prefetch("items", queryset=OrderItem.objects.order_by("id"))
    )

    if is_staff_member(actor):
        return queryset
    if is_courier(actor):
        return queryset.for_courier(actor)
    return queryset.for_customer(actor)


def order_detail_for(actor):
    """Detail view: same visibility rule plus the status history."""
    return orders_for(actor).prefetch_related(
        Prefetch(
            "status_history",
            queryset=OrderStatusHistory.objects.select_related("changed_by").order_by(
                "created_at", "id"
            ),
        ),
        "payments",
    )


def stale_unpaid_orders(*, older_than):
    """Pending orders that have been sitting unconfirmed past ``older_than``.

    Used by the reaper task. Only ``pending`` qualifies: once staff confirm an
    order it is the restaurant's problem, not an abandoned cart.
    """
    return Order.objects.filter(status=Order.Status.PENDING, created_at__lt=older_than).order_by(
        "pk"
    )


def daily_sales(*, since, until):
    """Aggregate sales for a reporting window, computed in the database."""
    return (
        Order.objects.filter(
            status=Order.Status.DELIVERED, delivered_at__gte=since, delivered_at__lt=until
        )
        .values("status")
        .annotate(
            order_count=Count("id"),
            gross_revenue=Sum("subtotal_amount"),
            discounts=Sum("discount_amount"),
            net_revenue=Sum("total_price"),
        )
    )


def top_selling_items(*, since, until, limit=10):
    """Best sellers in a window, from the order snapshots.

    Grouped by the snapshotted ``item_name`` rather than by the live dish, so
    the report stays correct for dishes that were since renamed or archived.
    """
    return (
        OrderItem.objects.filter(
            order__status=Order.Status.DELIVERED,
            order__delivered_at__gte=since,
            order__delivered_at__lt=until,
        )
        .values("item_name")
        .annotate(portions=Sum("quantity"), revenue=Sum("subtotal"))
        .order_by("-portions")[:limit]
    )
