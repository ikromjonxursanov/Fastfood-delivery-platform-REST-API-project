from django.db import models
from django.utils.text import slugify

from core.models import TimeStampedModel


class Tag(TimeStampedModel):
    """A cross-cutting label such as ``spicy``, ``vegan`` or ``new``.

    Separate from ``Category`` because a dish belongs to exactly one category but
    may carry any number of tags - modelling them as the same thing would force
    either duplicate rows or a denormalised string column no index can help.
    """

    name = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(max_length=60, unique=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)
