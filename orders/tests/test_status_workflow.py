"""The order state machine: who may move an order where, and what it records."""

import pytest
from django.urls import reverse

from core.exceptions import ErrorCode
from core.testing import assert_error, error_details
from orders import services
from orders.models import Order, OrderStatusHistory

pytestmark = pytest.mark.django_db


def status_url(order):
    return reverse("v1:orders:order-set-status", args=[order.public_id])


def cancel_url(order):
    return reverse("v1:orders:order-cancel", args=[order.public_id])


class TestTransitionRules:
    def test_manager_can_confirm_a_pending_order(self, order, auth, manager):
        response = auth(manager).patch(
            status_url(order), {"status": Order.Status.CONFIRMED}, format="json"
        )

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.CONFIRMED
        assert order.confirmed_at is not None

    def test_the_happy_path_runs_end_to_end(self, order, auth, manager):
        client = auth(manager)
        for next_status in [
            Order.Status.CONFIRMED,
            Order.Status.PREPARING,
            Order.Status.ON_THE_WAY,
            Order.Status.DELIVERED,
        ]:
            response = client.patch(status_url(order), {"status": next_status}, format="json")
            assert response.status_code == 200, response.data

        order.refresh_from_db()
        assert order.status == Order.Status.DELIVERED
        assert order.delivered_at is not None
        assert order.is_open is False

    def test_status_cannot_skip_steps(self, order, auth, manager):
        """A conflict with server state is 409, not 400: the client must refetch."""
        response = auth(manager).patch(
            status_url(order), {"status": Order.Status.DELIVERED}, format="json"
        )

        assert_error(response, 409, ErrorCode.INVALID_STATUS_TRANSITION)
        order.refresh_from_db()
        assert order.status == Order.Status.PENDING

    def test_the_error_tells_the_client_what_is_allowed(self, order, auth, manager):
        """The UI should be able to render valid actions without hardcoding them."""
        response = auth(manager).patch(
            status_url(order), {"status": Order.Status.DELIVERED}, format="json"
        )

        details = error_details(response)
        assert details["current_status"] == Order.Status.PENDING
        assert set(details["allowed_statuses"]) == {"confirmed", "cancelled"}

    def test_a_delivered_order_is_final(self, order, auth, manager, advance_to):
        advance_to(order, Order.Status.DELIVERED, actor=manager)

        response = auth(manager).patch(
            status_url(order), {"status": Order.Status.PREPARING}, format="json"
        )

        assert_error(response, 409, ErrorCode.INVALID_STATUS_TRANSITION)

    def test_a_cancelled_order_is_final(self, order, auth, manager):
        services.cancel_order(order_id=order.pk, actor=manager)

        response = auth(manager).patch(
            status_url(order), {"status": Order.Status.CONFIRMED}, format="json"
        )

        assert_error(response, 409)

    def test_setting_the_same_status_is_a_conflict(self, order, auth, manager):
        response = auth(manager).patch(
            status_url(order), {"status": Order.Status.PENDING}, format="json"
        )

        assert_error(response, 409, ErrorCode.CONFLICT)

    def test_an_unknown_status_is_a_validation_error(self, order, auth, manager):
        response = auth(manager).patch(status_url(order), {"status": "teleported"}, format="json")

        assert_error(response, 400, ErrorCode.VALIDATION_ERROR)

    def test_the_response_advertises_the_next_valid_statuses(self, order, auth, manager):
        response = auth(manager).patch(
            status_url(order), {"status": Order.Status.CONFIRMED}, format="json"
        )

        assert set(response.data["allowed_next_statuses"]) == {"preparing", "cancelled"}


class TestTransitionAuthorisation:
    def test_customer_cannot_change_the_status(self, order, auth, customer):
        response = auth(customer).patch(
            status_url(order), {"status": Order.Status.CONFIRMED}, format="json"
        )

        assert_error(response, 409, ErrorCode.INVALID_STATUS_TRANSITION)
        order.refresh_from_db()
        assert order.status == Order.Status.PENDING

    def test_courier_cannot_see_an_unassigned_order(self, order, auth, courier):
        """A courier with no assignment is as unauthorised as a stranger."""
        response = auth(courier).patch(
            status_url(order), {"status": Order.Status.DELIVERED}, format="json"
        )

        assert_error(response, 404, ErrorCode.NOT_FOUND)

    def test_assigned_courier_can_mark_delivered(self, order, auth, manager, courier, advance_to):
        advance_to(order, Order.Status.PREPARING, actor=manager)
        services.assign_courier(order_id=order.pk, courier=courier, actor=manager)
        services.transition_order(
            order_id=order.pk, new_status=Order.Status.ON_THE_WAY, actor=manager
        )

        response = auth(courier).patch(
            status_url(order), {"status": Order.Status.DELIVERED}, format="json"
        )

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.DELIVERED

    def test_courier_cannot_confirm_an_order(self, order, auth, manager, courier):
        """Couriers deliver; they do not run the kitchen."""
        services.assign_courier(order_id=order.pk, courier=courier, actor=manager)

        response = auth(courier).patch(
            status_url(order), {"status": Order.Status.CONFIRMED}, format="json"
        )

        assert_error(response, 409, ErrorCode.INVALID_STATUS_TRANSITION)

    def test_courier_cannot_touch_another_couriers_order(
        self, order, auth, manager, courier, other_courier
    ):
        services.assign_courier(order_id=order.pk, courier=courier, actor=manager)

        response = auth(other_courier).patch(
            status_url(order), {"status": Order.Status.DELIVERED}, format="json"
        )

        assert_error(response, 404)


class TestCancellation:
    def test_customer_can_cancel_a_pending_order(self, order, auth, customer):
        response = auth(customer).post(cancel_url(order), {}, format="json")

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.CANCELLED
        assert order.cancelled_at is not None

    def test_cancelling_returns_the_portions_to_stock(self, order, auth, customer, menu_item):
        menu_item.refresh_from_db()
        assert menu_item.stock == 8

        auth(customer).post(cancel_url(order), {}, format="json")

        menu_item.refresh_from_db()
        assert menu_item.stock == 10

    def test_cancelling_consumes_the_reservation(self, order, auth, customer, menu_item):
        """Restock is driven by reserved_quantity, so it can only happen once."""
        auth(customer).post(cancel_url(order), {}, format="json")

        assert order.items.first().reserved_quantity == 0

    def test_a_second_cancel_cannot_restock_again(self, order, auth, customer, menu_item):
        client = auth(customer)
        client.post(cancel_url(order), {}, format="json")

        second = client.post(cancel_url(order), {}, format="json")

        assert_error(second, 409)
        menu_item.refresh_from_db()
        assert menu_item.stock == 10, "stock must not be credited twice"

    def test_the_reason_is_recorded(self, order, auth, customer):
        auth(customer).post(cancel_url(order), {"reason": "Changed my mind"}, format="json")

        order.refresh_from_db()
        assert order.cancellation_reason == "Changed my mind"

    def test_customer_cannot_cancel_once_cooking_has_started(
        self, order, auth, customer, manager, advance_to
    ):
        """The food is already a cost; only staff may write it off."""
        advance_to(order, Order.Status.PREPARING, actor=manager)

        response = auth(customer).post(cancel_url(order), {}, format="json")

        assert_error(response, 409, ErrorCode.INVALID_STATUS_TRANSITION)
        order.refresh_from_db()
        assert order.status == Order.Status.PREPARING

    def test_staff_can_still_cancel_while_cooking(self, order, auth, manager, advance_to):
        advance_to(order, Order.Status.PREPARING, actor=manager)

        response = auth(manager).post(cancel_url(order), {"reason": "Kitchen fire"}, format="json")

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.CANCELLED

    def test_another_customer_cannot_cancel_the_order(self, order, auth, other_customer):
        assert_error(auth(other_customer).post(cancel_url(order), {}, format="json"), 404)

    def test_a_delivered_order_cannot_be_cancelled(self, order, auth, manager, advance_to):
        advance_to(order, Order.Status.DELIVERED, actor=manager)

        assert_error(auth(manager).post(cancel_url(order), {}, format="json"), 409)

    def test_an_order_with_no_reservation_restocks_nothing(self, customer, menu_item, manager):
        """An admin-created order must not invent inventory when cancelled."""
        from orders.factories import OrderFactory, OrderItemFactory

        order = OrderFactory(user=customer)
        OrderItemFactory(order=order, menu_item=menu_item, quantity=3, reserved_quantity=0)
        menu_item.refresh_from_db()
        stock_before = menu_item.stock

        services.cancel_order(order_id=order.pk, actor=manager)

        menu_item.refresh_from_db()
        assert menu_item.stock == stock_before


class TestStatusHistory:
    def test_every_transition_is_logged(self, order, manager, advance_to):
        advance_to(order, Order.Status.DELIVERED, actor=manager)

        transitions = list(
            OrderStatusHistory.objects.filter(order=order).values_list("from_status", "to_status")
        )
        assert transitions == [
            ("", "pending"),
            ("pending", "confirmed"),
            ("confirmed", "preparing"),
            ("preparing", "on_the_way"),
            ("on_the_way", "delivered"),
        ]

    def test_the_actor_is_recorded(self, order, manager):
        services.transition_order(
            order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=manager
        )

        entry = OrderStatusHistory.objects.filter(order=order).last()
        assert entry.changed_by == manager

    def test_a_system_change_has_no_actor(self, order):
        services.cancel_order(order_id=order.pk, actor=None, reason="Timed out")

        entry = OrderStatusHistory.objects.filter(order=order).last()
        assert entry.changed_by is None
        assert entry.reason == "Timed out"

    def test_the_detail_endpoint_exposes_the_history(self, order, auth, customer, manager):
        services.transition_order(
            order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=manager
        )

        response = auth(customer).get(reverse("v1:orders:order-detail", args=[order.public_id]))

        assert [entry["to_status"] for entry in response.data["status_history"]] == [
            "pending",
            "confirmed",
        ]
        assert response.data["status_history"][-1]["changed_by"] == "manager"
