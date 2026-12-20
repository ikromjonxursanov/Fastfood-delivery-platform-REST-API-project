"""Order list filtering - the parameters the frontend's "my orders" and kitchen
queue screens depend on."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from orders import services
from orders.models import Order

pytestmark = pytest.mark.django_db

ORDERS_URL = reverse("v1:orders:order-list")


@pytest.fixture
def mixed_orders(customer, other_customer, menu_item, place_order, manager, courier):
    pending = place_order(customer, menu_item, quantity=1)
    confirmed = place_order(customer, menu_item, quantity=2)
    services.transition_order(
        order_id=confirmed.pk, new_status=Order.Status.CONFIRMED, actor=manager
    )
    delivered = place_order(other_customer, menu_item, quantity=1)
    for status in [
        Order.Status.CONFIRMED,
        Order.Status.PREPARING,
        Order.Status.ON_THE_WAY,
        Order.Status.DELIVERED,
    ]:
        services.transition_order(order_id=delivered.pk, new_status=status, actor=manager)
    services.assign_courier(order_id=confirmed.pk, courier=courier, actor=manager)
    return {"pending": pending, "confirmed": confirmed, "delivered": delivered}


class TestStatusFilter:
    def test_filter_by_one_status(self, mixed_orders, auth, manager):
        response = auth(manager).get(ORDERS_URL, {"status": "pending"})

        assert response.data["count"] == 1

    def test_filter_by_several_statuses(self, mixed_orders, auth, manager):
        """The kitchen queue needs pending *and* confirmed in one request."""
        response = auth(manager).get(ORDERS_URL, {"status": ["pending", "confirmed"]})

        assert response.data["count"] == 2

    def test_an_unknown_status_is_a_validation_error(self, mixed_orders, auth, manager):
        response = auth(manager).get(ORDERS_URL, {"status": "teleported"})

        assert response.status_code == 400

    def test_filter_by_open_orders(self, mixed_orders, auth, manager):
        response = auth(manager).get(ORDERS_URL, {"is_open": "true"})

        assert response.data["count"] == 2

    def test_filter_by_closed_orders(self, mixed_orders, auth, manager):
        response = auth(manager).get(ORDERS_URL, {"is_open": "false"})

        assert response.data["count"] == 1


class TestDateFilter:
    def test_filter_by_created_after(self, mixed_orders, auth, manager):
        yesterday = (timezone.now() - timedelta(days=1)).isoformat()

        assert auth(manager).get(ORDERS_URL, {"created_after": yesterday}).data["count"] == 3

    def test_filter_by_created_before(self, mixed_orders, auth, manager):
        yesterday = (timezone.now() - timedelta(days=1)).isoformat()

        assert auth(manager).get(ORDERS_URL, {"created_before": yesterday}).data["count"] == 0

    def test_a_date_range_narrows_to_a_window(self, mixed_orders, auth, manager):
        Order.objects.filter(pk=mixed_orders["pending"].pk).update(
            created_at=timezone.now() - timedelta(days=10)
        )
        since = (timezone.now() - timedelta(days=11)).isoformat()
        until = (timezone.now() - timedelta(days=9)).isoformat()

        response = auth(manager).get(ORDERS_URL, {"created_after": since, "created_before": until})

        assert response.data["count"] == 1


class TestAmountAndCourierFilters:
    def test_filter_by_total_range(self, mixed_orders, auth, manager):
        response = auth(manager).get(ORDERS_URL, {"total_min": "50000"})

        assert response.data["count"] == 1

    def test_filter_by_courier(self, mixed_orders, auth, manager, courier):
        response = auth(manager).get(ORDERS_URL, {"courier": courier.id})

        assert response.data["count"] == 1

    def test_filters_never_widen_a_customers_scope(self, mixed_orders, auth, customer):
        """Even an "all statuses" query stays inside the caller's own orders."""
        response = auth(customer).get(ORDERS_URL, {"is_open": "false"})

        assert response.data["count"] == 0


class TestOrdering:
    def test_newest_first_by_default(self, mixed_orders, auth, manager):
        results = auth(manager).get(ORDERS_URL).data["results"]

        timestamps = [row["created_at"] for row in results]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_order_by_total(self, mixed_orders, auth, manager):
        results = auth(manager).get(ORDERS_URL, {"ordering": "total_price"}).data["results"]

        totals = [row["total_price"] for row in results]
        assert totals == sorted(totals)

    def test_search_matches_the_snapshotted_item_name(self, mixed_orders, auth, manager):
        response = auth(manager).get(ORDERS_URL, {"search": "Cheeseburger"})

        assert response.data["count"] == 3
