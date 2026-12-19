"""Explicit filtersets.

Declared as classes rather than ``filterset_fields`` dicts so every query
parameter the API accepts is visible in one place, carries documentation into
the OpenAPI schema, and cannot accidentally expose a new field just because a
model gained one.
"""

import django_filters as filters

from .models import Category, MenuItem


class MenuItemFilter(filters.FilterSet):
    category = filters.NumberFilter(field_name="category_id", help_text="Category id.")
    category_slug = filters.CharFilter(
        field_name="category__slug",
        lookup_expr="exact",
        help_text="Category slug, e.g. `burgers`.",
    )
    price_min = filters.NumberFilter(
        field_name="price", lookup_expr="gte", help_text="Minimum price, inclusive."
    )
    price_max = filters.NumberFilter(
        field_name="price", lookup_expr="lte", help_text="Maximum price, inclusive."
    )
    tags = filters.CharFilter(
        method="filter_tags",
        help_text="Comma separated tag slugs; a dish matching any of them is returned.",
    )
    is_available = filters.BooleanFilter(help_text="Currently on the menu.")
    in_stock = filters.BooleanFilter(
        method="filter_in_stock",
        help_text="`true` returns only dishes that can be ordered right now.",
    )
    prep_time_max = filters.NumberFilter(
        field_name="preparation_time",
        lookup_expr="lte",
        help_text="Maximum preparation time in minutes.",
    )

    class Meta:
        model = MenuItem
        fields = [
            "category",
            "category_slug",
            "price_min",
            "price_max",
            "tags",
            "is_available",
            "in_stock",
            "prep_time_max",
        ]

    def filter_tags(self, queryset, name, value):
        slugs = [slug.strip() for slug in value.split(",") if slug.strip()]
        if not slugs:
            return queryset
        # distinct() because a dish carrying two of the requested tags would
        # otherwise be returned twice by the join.
        return queryset.filter(tags__slug__in=slugs).distinct()

    def filter_in_stock(self, queryset, name, value):
        if value is True:
            return queryset.filter(is_available=True, stock__gt=0)
        if value is False:
            return queryset.filter(stock__lte=0)
        return queryset


class CategoryFilter(filters.FilterSet):
    is_active = filters.BooleanFilter(help_text="Only categories shown on the menu.")

    class Meta:
        model = Category
        fields = ["is_active"]
