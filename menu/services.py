"""Write-side operations for the menu.

Cache invalidation is bound to the write operations rather than to signals: a
signal fires for fixtures, bulk loads and test setup too, and a service function
makes the "write then invalidate" pair explicit and greppable.
"""

import logging

from django.db import transaction

from . import cache as menu_cache

logger = logging.getLogger(__name__)


@transaction.atomic
def save_menu_object(instance, serializer_save):
    """Persist a menu write and invalidate the cached menu afterwards.

    ``transaction.on_commit`` is essential: invalidating inside the transaction
    would let a concurrent reader repopulate the cache from the *old* committed
    state microseconds before the new one lands, pinning stale data for a full TTL.
    """
    obj = serializer_save()
    transaction.on_commit(menu_cache.invalidate)
    logger.info(
        "Menu object written",
        extra={
            "event": "menu_write",
            "model": type(obj).__name__,
            "object_id": obj.pk,
        },
    )
    return obj


@transaction.atomic
def archive_menu_item(*, menu_item):
    """Soft-delete a dish.

    Hard deletion is not available: order history holds a foreign key to the
    dish, and losing it would either break referential integrity or rewrite past
    receipts. Archiving hides the dish from the menu while every historical
    order keeps its own price and name snapshot.
    """
    menu_item.is_archived = True
    menu_item.is_available = False
    menu_item.save(update_fields=["is_archived", "is_available", "updated_at"])
    transaction.on_commit(menu_cache.invalidate)
    logger.info(
        "Menu item archived",
        extra={"event": "menu_item_archived", "menu_item_id": menu_item.pk},
    )
    return menu_item


@transaction.atomic
def archive_category(*, category):
    """Archive a category together with everything in it."""
    category.is_active = False
    category.save(update_fields=["is_active", "updated_at"])
    category.items.update(is_archived=True, is_available=False)
    transaction.on_commit(menu_cache.invalidate)
    return category
