from django.db import models
from django.utils.text import slugify

from core.models import TimeStampedModel


class CategoryQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class Category(TimeStampedModel):
    """A grouping of dishes on the menu."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(max_length=200, blank=True)
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        help_text="Inactive categories are hidden from the public menu.",
    )
    display_order = models.PositiveSmallIntegerField(
        default=0,
        help_text="Lower values appear first; ties fall back to name.",
    )

    objects = CategoryQuerySet.as_manager()

    class Meta:
        verbose_name_plural = "categories"
        # Ordering by local columns only - an ordering that spans a join cannot
        # be served by an index and forces a sort on every page of every query.
        ordering = ["display_order", "name"]
        indexes = [
            models.Index(fields=["is_active", "display_order"], name="category_active_order_idx"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)
