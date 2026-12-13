from django.core.validators import MinValueValidator
from django.db import models


class MenuItem(models.Model):
    """A single dish on the menu."""

    category = models.ForeignKey(
        "menu.Category",
        on_delete=models.PROTECT,
        related_name="items",
    )
    name = models.CharField(max_length=100)
    description = models.TextField(max_length=200, blank=True)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    preparation_time = models.PositiveIntegerField(
        default=10,
        help_text="Average preparation time in minutes.",
    )
    image = models.ImageField(upload_to="menu/", blank=True, null=True)
    stock = models.PositiveIntegerField(
        default=0,
        help_text="Portions currently available.",
    )
    is_available = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["category__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["category", "name"],
                name="unique_item_name_per_category",
            )
        ]

    def __str__(self):
        return self.name

    @property
    def in_stock(self):
        """An item is orderable only when it is both enabled and in stock."""
        return self.is_available and self.stock > 0
