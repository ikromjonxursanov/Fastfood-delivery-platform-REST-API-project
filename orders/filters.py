"""Filters for the order list."""

import django_filters as filters

from .models import Order


class OrderFilter(filters.FilterSet):
    status = filters.MultipleChoiceFilter(
        choices=Order.Status.choices,
        help_text="Repeat the parameter to match several statuses, e.g. `?status=pending&status=confirmed`.",
    )
    is_open = filters.BooleanFilter(
        method="filter_is_open",
        help_text="`true` returns orders that have not been delivered or cancelled.",
    )
    created_after = filters.IsoDateTimeFilter(
        field_name="created_at", lookup_expr="gte", help_text="ISO-8601 timestamp, inclusive."
    )
    created_before = filters.IsoDateTimeFilter(
        field_name="created_at", lookup_expr="lte", help_text="ISO-8601 timestamp, inclusive."
    )
    total_min = filters.NumberFilter(field_name="total_price", lookup_expr="gte")
    total_max = filters.NumberFilter(field_name="total_price", lookup_expr="lte")
    courier = filters.NumberFilter(
        field_name="assigned_courier_id", help_text="Filter by assigned courier id (staff only)."
    )

    class Meta:
        model = Order
        fields = [
            "status",
            "is_open",
            "created_after",
            "created_before",
            "total_min",
            "total_max",
            "courier",
        ]

    def filter_is_open(self, queryset, name, value):
        if value is True:
            return queryset.exclude(status__in=Order.TERMINAL_STATUSES)
        if value is False:
            return queryset.filter(status__in=Order.TERMINAL_STATUSES)
        return queryset
