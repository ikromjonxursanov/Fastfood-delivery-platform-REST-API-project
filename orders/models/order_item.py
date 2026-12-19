from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


class OrderItem(models.Model):
    """One line of an order - a full snapshot, not a pointer.

    ``item_name``, ``item_description`` and ``unit_price`` are copied at
    checkout. A pointer alone is not enough: renaming "Cheeseburger" or changing
    its price would silently rewrite every historical receipt, and a deleted
    dish would either break the foreign key or erase the line entirely. With a
    snapshot the FK becomes a convenience link (``SET_NULL``) rather than
    something history depends on.

    ``reserved_quantity`` records how much stock this line actually took out of
    inventory. Cancellation returns exactly that number and then zeroes it, so
    a double cancel cannot restock twice and an order created without a
    reservation (admin, data import) cannot invent inventory out of nothing.
    """

    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey(
        "menu.MenuItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
        help_text="Link to the live dish, or NULL if it was hard-deleted. History "
        "survives either way thanks to the snapshot fields below.",
    )
    item_name = models.CharField(max_length=100, help_text="Dish name as it was at checkout.")
    item_description = models.CharField(max_length=200, blank=True)
    quantity = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(50)],
    )
    unit_price = models.DecimalField(
        max_digits=12, decimal_places=2, help_text="Price per portion at checkout."
    )
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    reserved_quantity = models.PositiveSmallIntegerField(
        default=0,
        help_text="Portions still held out of stock by this line (0 once released).",
    )

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "menu_item"],
                name="unique_menu_item_per_order",
                # Several lines may have a NULL menu_item (hard-deleted dishes);
                # uniqueness only has to hold for real references.
                condition=Q(menu_item__isnull=False),
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="orderitem_quantity_positive"),
            models.CheckConstraint(condition=Q(quantity__lte=50), name="orderitem_quantity_max_50"),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0), name="orderitem_unit_price_non_negative"
            ),
            # The line total must equal price x quantity. Enforced in the
            # database because the value is written from two different code paths
            # (bulk_create at checkout and .save() from the admin).
            models.CheckConstraint(
                condition=Q(subtotal=F("unit_price") * F("quantity")),
                name="orderitem_subtotal_matches_line",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity__lte=F("quantity")),
                name="orderitem_reserved_not_above_quantity",
            ),
        ]
        indexes = [
            models.Index(fields=["order"], name="orderitem_order_idx"),
        ]

    def __str__(self):
        return f"{self.item_name} x{self.quantity}"

    def save(self, *args, **kwargs):
        """Keep the snapshot self-consistent for non-checkout writers.

        Checkout builds these rows explicitly and uses ``bulk_create`` (which
        never calls ``save``), so this path exists for the admin and for data
        fixes - it must produce exactly the same values, which is why the
        ``subtotal`` identity is also a database constraint.
        """
        if self.menu_item_id and not self.item_name:
            self.item_name = self.menu_item.name
            self.item_description = self.menu_item.description
        if self.unit_price is None and self.menu_item_id:
            self.unit_price = self.menu_item.price
        self.subtotal = self.unit_price * self.quantity
        super().save(*args, **kwargs)
