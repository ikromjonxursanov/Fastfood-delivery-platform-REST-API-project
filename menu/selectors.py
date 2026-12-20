"""Read-side queries for the menu.

Every public listing goes through here, so the ``select_related`` /
``prefetch_related`` choices that keep the menu at a constant query count live
in one reviewable place.
"""

from django.db.models import Count, Q

from .models import Category, MenuItem


def menu_items(*, include_hidden=False):
    """Base queryset for the dish listing.

    ``include_hidden`` is only ever True for admins: customers must not be able
    to enumerate archived dishes or dishes in a disabled category.
    """
    queryset = MenuItem.objects.with_category().prefetch_related("tags")
    return queryset if include_hidden else queryset.published()


def menu_item_detail(*, include_hidden=False):
    return menu_items(include_hidden=include_hidden)


def categories(*, include_hidden=False):
    """Categories annotated with the number of dishes a customer can order.

    The count is filtered to match what ``/menu/items/`` actually returns -
    an unfiltered ``Count("items")`` would advertise archived and sold-out
    dishes and make the two endpoints disagree.
    """
    queryset = Category.objects.annotate(
        item_count=Count(
            "items",
            filter=Q(items__is_archived=False, items__is_available=True),
            distinct=True,
        )
    )
    return queryset if include_hidden else queryset.active()


def lock_items_for_update(menu_item_ids):
    """Fetch dishes locked ``FOR UPDATE``, in a deterministic order.

    The ordering is the point. ``SELECT ... FOR UPDATE`` without ``ORDER BY``
    acquires row locks in whatever order the planner scans them, so two
    checkouts containing the same two dishes can each hold the lock the other
    needs and deadlock. Sorting by primary key gives every transaction in the
    system one global lock order, which makes that deadlock impossible.
    """
    return (
        # of=("self",) locks the menu rows only - select_related("category")
        # adds a join, and locking category rows would serialise every checkout
        # that happens to touch the same category.
        MenuItem.objects.select_for_update(of=("self",))
        .select_related("category")
        .filter(pk__in=sorted(set(menu_item_ids)))
        .order_by("pk")
    )
