from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from core.models import TimeStampedModel
from core.validators import UploadTo, validate_image_upload


class MenuItemQuerySet(models.QuerySet):
    def published(self):
        """Rows a customer is allowed to see at all."""
        return self.filter(is_archived=False, category__is_active=True)

    def orderable(self):
        """Published, enabled and actually in stock."""
        return self.published().filter(is_available=True, stock__gt=0)

    def with_category(self):
        return self.select_related("category")


class MenuItem(TimeStampedModel):
    """A single dish on the menu."""

    category = models.ForeignKey(
        "menu.Category",
        on_delete=models.PROTECT,
        related_name="items",
    )
    tags = models.ManyToManyField("menu.Tag", related_name="items", blank=True)
    name = models.CharField(max_length=100)
    description = models.TextField(max_length=200, blank=True)
    # 12 digits with 2 decimals everywhere money is stored. Decimal, never float:
    # 0.1 + 0.2 != 0.3 in binary floating point, and a cent of drift per line
    # becomes a reconciliation problem at scale.
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    preparation_time = models.PositiveSmallIntegerField(
        default=10,
        help_text="Average preparation time in minutes.",
    )
    image = models.ImageField(
        upload_to=UploadTo("menu"),
        blank=True,
        null=True,
        validators=[validate_image_upload],
    )
    stock = models.PositiveIntegerField(
        default=0,
        help_text="Portions currently available. Reduced at checkout, restored on cancel.",
    )
    is_available = models.BooleanField(
        default=True,
        db_index=True,
        help_text="Temporarily off the menu (sold out for the day, seasonal).",
    )
    is_archived = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            "Soft delete. Archived dishes disappear from the menu but remain "
            "referenced by historical orders."
        ),
    )

    objects = MenuItemQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["category", "name"],
                name="unique_item_name_per_category",
            ),
            # Validators only run through forms/serializers. A constraint also
            # covers data migrations, the shell, the admin and raw .update()
            # calls - everything that can write to the table.
            models.CheckConstraint(
                condition=models.Q(price__gte=Decimal("0.00")),
                name="menuitem_price_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(preparation_time__gt=0),
                name="menuitem_prep_time_positive",
            ),
        ]
        indexes = [
            # Serves the public listing: visible dishes of one category by price.
            models.Index(
                fields=["category", "is_available", "price"],
                name="menuitem_cat_avail_price_idx",
            ),
            models.Index(fields=["is_archived", "is_available"], name="menuitem_visible_idx"),
            models.Index(fields=["price"], name="menuitem_price_idx"),
        ]

    def __str__(self):
        return self.name

    @property
    def in_stock(self):
        """Orderable only when enabled, not archived and actually in stock."""
        return self.is_available and not self.is_archived and self.stock > 0
