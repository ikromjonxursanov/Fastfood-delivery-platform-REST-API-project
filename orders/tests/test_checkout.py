"""Checkout: pricing, snapshots, stock reservation and atomicity."""

from decimal import Decimal

import pytest
from django.urls import reverse

from core.exceptions import ErrorCode
from core.testing import assert_error, error_details
from menu.factories import MenuItemFactory
from menu.models import MenuItem
from orders.models import Order, OrderItem, OrderStatusHistory

pytestmark = pytest.mark.django_db

ORDERS_URL = reverse("v1:orders:order-list")


def payload(menu_item, quantity=2, **overrides):
    body = {
        "phone_number": "+998901234567",
        "delivery_address": "Tashkent, Amir Temur 15",
        "items": [{"menu_item": menu_item.pk, "quantity": quantity}],
    }
    body.update(overrides)
    return body


class TestOrderCreation:
    def test_anonymous_user_cannot_order(self, api, menu_item):
        assert_error(
            api.post(ORDERS_URL, payload(menu_item), format="json"),
            401,
            ErrorCode.NOT_AUTHENTICATED,
        )

    def test_order_is_created_with_its_items(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")

        assert response.status_code == 201
        order = Order.objects.get(public_id=response.data["id"])
        assert order.user == customer
        assert order.items.count() == 1
        assert order.status == Order.Status.PENDING

    def test_response_exposes_a_uuid_not_a_sequential_id(self, auth, customer, menu_item):
        """Order ids must not be enumerable: /orders/4213/ leaks business volume."""
        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")

        order = Order.objects.get(public_id=response.data["id"])
        assert str(response.data["id"]) == str(order.public_id)
        assert str(response.data["id"]) != str(order.pk)

    def test_totals_are_computed_on_the_server(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, payload(menu_item, quantity=3), format="json")

        assert response.data["subtotal_amount"] == "105000.00"
        assert response.data["total_price"] == "105000.00"

    def test_client_cannot_set_its_own_total(self, auth, customer, menu_item):
        """Mass assignment: unknown fields must be ignored, never trusted."""
        response = auth(customer).post(
            ORDERS_URL,
            payload(menu_item, quantity=1) | {"total_price": "1.00", "status": "delivered"},
            format="json",
        )

        assert response.data["total_price"] == "35000.00"
        assert response.data["status"] == Order.Status.PENDING

    def test_totals_add_up_across_several_lines(self, auth, customer, menu_item, second_item):
        items = [
            {"menu_item": menu_item.pk, "quantity": 2},
            {"menu_item": second_item.pk, "quantity": 3},
        ]

        response = auth(customer).post(ORDERS_URL, payload(menu_item, items=items), format="json")

        # 2 x 35000 + 3 x 12000
        assert response.data["total_price"] == "106000.00"

    def test_delivery_estimate_is_set(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")

        assert response.data["estimated_delivery_time"] is not None

    def test_checkout_writes_the_first_history_entry(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")

        history = OrderStatusHistory.objects.get(order__public_id=response.data["id"])
        assert history.from_status == ""
        assert history.to_status == Order.Status.PENDING
        assert history.changed_by == customer

    def test_coordinates_must_be_supplied_together(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL, payload(menu_item, delivery_latitude="41.311081"), format="json"
        )

        assert_error(response, 400)
        assert "delivery_latitude" in error_details(response)

    def test_valid_coordinates_are_stored(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL,
            payload(menu_item, delivery_latitude="41.311081", delivery_longitude="69.240562"),
            format="json",
        )

        assert response.status_code == 201
        assert response.data["delivery_latitude"] == "41.311081"

    def test_out_of_range_coordinates_are_rejected(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL,
            payload(menu_item, delivery_latitude="91.0", delivery_longitude="69.240562"),
            format="json",
        )

        assert_error(response, 400)


class TestPriceSnapshot:
    """History must not change when the menu does."""

    def test_unit_price_is_frozen_at_checkout(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")

        menu_item.price = Decimal("99000.00")
        menu_item.save(update_fields=["price"])

        order = Order.objects.get(public_id=response.data["id"])
        assert order.items.first().unit_price == Decimal("35000.00")
        assert order.total_price == Decimal("70000.00")

    def test_item_name_is_frozen_at_checkout(self, auth, customer, menu_item):
        """A rename must not rewrite past receipts."""
        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")

        menu_item.name = "Classic Burger"
        menu_item.save(update_fields=["name"])

        detail = auth(customer).get(reverse("v1:orders:order-detail", args=[response.data["id"]]))
        assert detail.data["items"][0]["item_name"] == "Cheeseburger"

    def test_archiving_a_dish_leaves_history_intact(self, auth, customer, menu_item):
        from menu import services as menu_services

        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")
        menu_services.archive_menu_item(menu_item=menu_item)

        detail = auth(customer).get(reverse("v1:orders:order-detail", args=[response.data["id"]]))
        assert detail.status_code == 200
        assert detail.data["items"][0]["item_name"] == "Cheeseburger"

    def test_history_survives_a_hard_deleted_dish(self, order, menu_item):
        """SET_NULL plus the snapshot: the line stays readable without the dish."""
        OrderItem.objects.filter(order=order).update(menu_item=None)

        line = order.items.first()
        assert line.menu_item_id is None
        assert line.item_name == "Cheeseburger"
        assert line.unit_price == Decimal("35000.00")


class TestStockReservation:
    def test_stock_is_reserved(self, auth, customer, menu_item):
        auth(customer).post(ORDERS_URL, payload(menu_item, quantity=4), format="json")

        menu_item.refresh_from_db()
        assert menu_item.stock == 6

    def test_reserved_quantity_is_recorded_on_the_line(self, order):
        assert order.items.first().reserved_quantity == 2

    def test_rejects_an_order_above_available_stock(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, payload(menu_item, quantity=11), format="json")

        assert_error(response, 400, ErrorCode.OUT_OF_STOCK)
        assert str(menu_item.pk) in error_details(response)["items"]
        menu_item.refresh_from_db()
        assert menu_item.stock == 10

    def test_rejects_an_unavailable_item(self, auth, customer, menu_item):
        MenuItem.objects.filter(pk=menu_item.pk).update(is_available=False)

        assert_error(
            auth(customer).post(ORDERS_URL, payload(menu_item), format="json"),
            400,
            ErrorCode.OUT_OF_STOCK,
        )

    def test_rejects_an_archived_item(self, auth, customer, menu_item):
        MenuItem.objects.filter(pk=menu_item.pk).update(is_archived=True)

        assert_error(
            auth(customer).post(ORDERS_URL, payload(menu_item), format="json"),
            400,
            ErrorCode.OUT_OF_STOCK,
        )

    def test_nothing_is_written_when_one_line_fails(self, auth, customer, menu_item, category):
        """One transaction: a bad line rolls the whole checkout back."""
        scarce = MenuItemFactory(category=category, name="Hot dog", price="20000.00", stock=1)
        items = [
            {"menu_item": menu_item.pk, "quantity": 1},
            {"menu_item": scarce.pk, "quantity": 5},
        ]

        response = auth(customer).post(ORDERS_URL, payload(menu_item, items=items), format="json")

        assert_error(response, 400, ErrorCode.OUT_OF_STOCK)
        assert Order.objects.count() == 0
        menu_item.refresh_from_db()
        scarce.refresh_from_db()
        assert (menu_item.stock, scarce.stock) == (10, 1)


class TestCheckoutValidation:
    def test_rejects_an_empty_item_list(self, auth, customer, menu_item):
        assert_error(
            auth(customer).post(ORDERS_URL, payload(menu_item, items=[]), format="json"), 400
        )

    def test_rejects_the_same_dish_twice(self, auth, customer, menu_item):
        items = [
            {"menu_item": menu_item.pk, "quantity": 1},
            {"menu_item": menu_item.pk, "quantity": 2},
        ]

        assert_error(
            auth(customer).post(ORDERS_URL, payload(menu_item, items=items), format="json"), 400
        )

    def test_rejects_an_invalid_phone_number(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL, payload(menu_item, phone_number="12345"), format="json"
        )

        assert_error(response, 400)
        assert "phone_number" in error_details(response)

    def test_rejects_a_quantity_above_the_line_limit(self, auth, customer, menu_item):
        assert_error(
            auth(customer).post(ORDERS_URL, payload(menu_item, quantity=51), format="json"), 400
        )

    def test_rejects_an_unknown_dish(self, auth, customer, menu_item):
        items = [{"menu_item": 999_999, "quantity": 1}]

        assert_error(
            auth(customer).post(ORDERS_URL, payload(menu_item, items=items), format="json"), 400
        )


class TestDeliveryEstimate:
    def test_estimate_covers_cooking_plus_courier_time(self, order):
        """2 portions = 1 batch of 10 minutes, plus 15 minutes for the courier."""
        delta = order.estimated_delivery_time - order.created_at

        assert delta.total_seconds() / 60 == pytest.approx(25)

    def test_more_portions_mean_more_batches(self, customer, menu_item, place_order):
        order = place_order(customer, menu_item, quantity=5)

        # 5 portions = 2 batches x 10 minutes + 15 minutes.
        delta = order.estimated_delivery_time - order.created_at
        assert delta.total_seconds() / 60 == pytest.approx(35)

    def test_the_slowest_dish_sets_the_batch_time(self, customer, category, menu_item):
        from orders import services

        slow = MenuItemFactory(
            category=category, name="Roast", price="90000.00", stock=5, preparation_time=40
        )
        order = services.create_order(
            user=customer,
            phone_number="+998901234567",
            delivery_address="Tashkent",
            items=[
                {"menu_item_id": menu_item.pk, "quantity": 1},
                {"menu_item_id": slow.pk, "quantity": 1},
            ],
        )

        delta = order.estimated_delivery_time - order.created_at
        assert delta.total_seconds() / 60 == pytest.approx(55)
