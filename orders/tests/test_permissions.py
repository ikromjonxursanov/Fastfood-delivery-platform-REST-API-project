"""Access control and IDOR.

Visibility is enforced in the selectors (the queryset), so an order the caller
may not see returns **404, not 403**: a 403 would confirm the resource exists
and leak the fact that order N belongs to someone.
"""

import pytest
from django.urls import reverse

from core.exceptions import ErrorCode
from core.testing import assert_error
from orders import services
from orders.models import Order

pytestmark = pytest.mark.django_db

ORDERS_URL = reverse("v1:orders:order-list")


def detail_url(order):
    return reverse("v1:orders:order-detail", args=[order.public_id])


class TestListVisibility:
    def test_customer_sees_only_their_own_orders(self, order, auth, other_customer):
        assert auth(other_customer).get(ORDERS_URL).data["count"] == 0

    def test_customer_sees_their_own(self, order, auth, customer):
        assert auth(customer).get(ORDERS_URL).data["count"] == 1

    def test_staff_see_every_order(self, order, auth, manager):
        assert auth(manager).get(ORDERS_URL).data["count"] == 1

    def test_courier_sees_only_assigned_orders(self, order, auth, courier, manager):
        assert auth(courier).get(ORDERS_URL).data["count"] == 0

        services.assign_courier(order_id=order.pk, courier=courier, actor=manager)

        assert auth(courier).get(ORDERS_URL).data["count"] == 1

    def test_anonymous_cannot_list_orders(self, api, order):
        assert_error(api.get(ORDERS_URL), 401, ErrorCode.NOT_AUTHENTICATED)


class TestIDOR:
    def test_another_customer_gets_404_not_403(self, order, auth, other_customer):
        """404 on purpose: 403 would confirm the order exists."""
        assert_error(auth(other_customer).get(detail_url(order)), 404, ErrorCode.NOT_FOUND)

    def test_another_customer_cannot_cancel_it(self, order, auth, other_customer):
        url = reverse("v1:orders:order-cancel", args=[order.public_id])

        assert_error(auth(other_customer).post(url, {}, format="json"), 404)
        order.refresh_from_db()
        assert order.status == Order.Status.PENDING

    def test_another_customer_cannot_change_its_status(self, order, auth, other_customer):
        url = reverse("v1:orders:order-set-status", args=[order.public_id])

        assert_error(auth(other_customer).patch(url, {"status": "cancelled"}, format="json"), 404)

    def test_another_customer_cannot_pay_for_it(self, order, auth, other_customer):
        url = reverse("v1:orders:order-pay", args=[order.public_id])

        assert_error(auth(other_customer).post(url, {"method": "cash"}, format="json"), 404)
        assert order.payments.count() == 0

    def test_a_courier_cannot_read_an_unassigned_order(self, order, auth, courier):
        assert_error(auth(courier).get(detail_url(order)), 404)

    def test_a_courier_cannot_read_another_couriers_order(
        self, order, auth, courier, other_courier, manager
    ):
        services.assign_courier(order_id=order.pk, courier=courier, actor=manager)

        assert_error(auth(other_courier).get(detail_url(order)), 404)
        assert auth(courier).get(detail_url(order)).status_code == 200

    def test_the_status_filter_cannot_widen_visibility(self, order, auth, other_customer):
        """No query parameter may reach outside the caller's own scope."""
        response = auth(other_customer).get(ORDERS_URL, {"status": "pending"})

        assert response.data["count"] == 0

    def test_a_random_uuid_is_a_clean_404(self, auth, customer):
        url = reverse("v1:orders:order-detail", args=["00000000-0000-4000-8000-000000000000"])

        assert_error(auth(customer).get(url), 404)

    def test_ids_are_not_sequential(self, customer, other_customer, menu_item, place_order):
        """Guessing a neighbouring order id must not be possible."""
        first = place_order(customer, menu_item, quantity=1)
        second = place_order(other_customer, menu_item, quantity=1)

        assert abs(int(first.public_id) - int(second.public_id)) > 1


class TestCourierAssignment:
    url_name = "v1:orders:order-assign-courier"

    def test_staff_can_assign_a_courier(self, order, auth, manager, courier):
        response = auth(manager).post(
            reverse(self.url_name, args=[order.public_id]),
            {"courier_id": courier.id},
            format="json",
        )

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.assigned_courier == courier

    def test_a_customer_cannot_assign_a_courier(self, order, auth, customer, courier):
        assert_error(
            auth(customer).post(
                reverse(self.url_name, args=[order.public_id]),
                {"courier_id": courier.id},
                format="json",
            ),
            403,
            ErrorCode.PERMISSION_DENIED,
        )

    def test_a_courier_cannot_assign_themselves(self, order, auth, courier, manager):
        services.assign_courier(order_id=order.pk, courier=courier, actor=manager)

        assert_error(
            auth(courier).post(
                reverse(self.url_name, args=[order.public_id]),
                {"courier_id": courier.id},
                format="json",
            ),
            403,
        )

    def test_a_non_courier_cannot_be_assigned(self, order, auth, manager, customer):
        response = auth(manager).post(
            reverse(self.url_name, args=[order.public_id]),
            {"courier_id": customer.id},
            format="json",
        )

        assert_error(response, 400)

    def test_a_finished_order_cannot_be_assigned(self, order, auth, manager, courier, advance_to):
        advance_to(order, Order.Status.DELIVERED, actor=manager)

        response = auth(manager).post(
            reverse(self.url_name, args=[order.public_id]),
            {"courier_id": courier.id},
            format="json",
        )

        assert_error(response, 409, ErrorCode.CONFLICT)


class TestImmutability:
    """Orders have no update or delete endpoint: history must stay intact."""

    @pytest.mark.parametrize("method", ["put", "patch", "delete"])
    def test_orders_cannot_be_edited_or_deleted(self, order, auth, manager, method):
        response = getattr(auth(manager), method)(detail_url(order))

        assert_error(response, 405, ErrorCode.METHOD_NOT_ALLOWED)
