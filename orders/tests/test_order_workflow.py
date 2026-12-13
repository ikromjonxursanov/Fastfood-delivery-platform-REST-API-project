import pytest
from django.urls import reverse

from orders.models import Order, OrderItem

pytestmark = pytest.mark.django_db


@pytest.fixture
def order(customer, menu_item):
    order = Order.objects.create(
        user=customer,
        phone_number="+998901234567",
        delivery_address="Tashkent, Amir Temur 15",
    )
    OrderItem.objects.create(order=order, menu_item=menu_item, quantity=2)
    menu_item.stock -= 2
    menu_item.save(update_fields=["stock"])
    order.refresh_totals()
    return order


def status_url(order):
    return reverse("orders:order-set-status", args=[order.pk])


class TestStatusWorkflow:
    def test_customer_cannot_change_the_status(self, order, auth, customer):
        response = auth(customer).patch(
            status_url(order), {"status": Order.Status.CONFIRMED}, format="json"
        )

        assert response.status_code == 403

    def test_waiter_can_confirm_a_pending_order(self, order, auth, waiter):
        response = auth(waiter).patch(
            status_url(order), {"status": Order.Status.CONFIRMED}, format="json"
        )

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.CONFIRMED

    def test_status_cannot_skip_steps(self, order, auth, waiter):
        response = auth(waiter).patch(
            status_url(order), {"status": Order.Status.DELIVERED}, format="json"
        )

        assert response.status_code == 400
        order.refresh_from_db()
        assert order.status == Order.Status.PENDING

    def test_full_happy_path(self, order, auth, waiter):
        client = auth(waiter)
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
        assert order.is_open is False

    def test_delivered_order_is_final(self, order, auth, waiter):
        order.status = Order.Status.DELIVERED
        order.save(update_fields=["status"])

        response = auth(waiter).patch(
            status_url(order), {"status": Order.Status.PREPARING}, format="json"
        )

        assert response.status_code == 400

    def test_setting_the_same_status_is_rejected(self, order, auth, waiter):
        response = auth(waiter).patch(
            status_url(order), {"status": Order.Status.PENDING}, format="json"
        )

        assert response.status_code == 400


class TestCancellation:
    def test_customer_can_cancel_their_pending_order(self, order, auth, customer):
        url = reverse("orders:order-cancel", args=[order.pk])

        response = auth(customer).post(url)

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.CANCELLED

    def test_cancelling_returns_the_portions_to_stock(self, order, auth, customer, menu_item):
        menu_item.refresh_from_db()
        assert menu_item.stock == 8

        auth(customer).post(reverse("orders:order-cancel", args=[order.pk]))

        menu_item.refresh_from_db()
        assert menu_item.stock == 10

    def test_another_customer_cannot_cancel_the_order(self, order, auth, other_customer):
        url = reverse("orders:order-cancel", args=[order.pk])

        assert auth(other_customer).post(url).status_code == 404

    def test_delivered_order_cannot_be_cancelled(self, order, auth, customer):
        order.status = Order.Status.DELIVERED
        order.save(update_fields=["status"])

        response = auth(customer).post(reverse("orders:order-cancel", args=[order.pk]))

        assert response.status_code == 400


class TestOrderCalculations:
    def test_total_price_is_the_sum_of_its_items(self, order):
        assert str(order.total_price) == "70000.00"

    def test_delivery_estimate_includes_cooking_and_delivery_time(self, order, menu_item):
        """2 portions = 1 batch of 10 minutes, plus 15 minutes for the courier."""
        delta = order.estimated_delivery_time - order.created_at

        assert delta.total_seconds() / 60 == pytest.approx(25)

    def test_subtotal_is_computed_from_the_unit_price(self, order, menu_item):
        item = order.items.first()

        assert item.unit_price == menu_item.price
        assert item.subtotal == item.unit_price * item.quantity

    def test_order_without_items_has_no_estimate(self, customer):
        empty = Order.objects.create(
            user=customer, phone_number="+998901234567", delivery_address="Tashkent"
        )
        empty.refresh_totals()

        assert empty.estimated_delivery_time is None
        assert empty.total_price == 0
