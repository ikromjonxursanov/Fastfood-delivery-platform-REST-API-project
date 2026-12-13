import pytest
from django.urls import reverse

from menu.models import MenuItem
from orders.models import Order

pytestmark = pytest.mark.django_db

ORDERS_URL = reverse("orders:order-list")


def order_payload(menu_item, quantity=2, **overrides):
    payload = {
        "phone_number": "+998901234567",
        "delivery_address": "Tashkent, Amir Temur 15",
        "items": [{"menu_item": menu_item.pk, "quantity": quantity}],
    }
    payload.update(overrides)
    return payload


class TestOrderCreation:
    def test_anonymous_user_cannot_order(self, api, menu_item):
        assert api.post(ORDERS_URL, order_payload(menu_item), format="json").status_code == 401

    def test_order_is_created_with_its_items(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, order_payload(menu_item), format="json")

        assert response.status_code == 201
        order = Order.objects.get(pk=response.data["id"])
        assert order.user == customer
        assert order.items.count() == 1
        assert order.status == Order.Status.PENDING

    def test_total_price_is_calculated_on_the_server(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL, order_payload(menu_item, quantity=3), format="json"
        )

        # 3 x 35000.00
        assert response.data["total_price"] == "105000.00"

    def test_client_cannot_set_its_own_total_price(self, auth, customer, menu_item):
        payload = order_payload(menu_item, quantity=1) | {"total_price": "1.00"}

        response = auth(customer).post(ORDERS_URL, payload, format="json")

        assert response.data["total_price"] == "35000.00"

    def test_unit_price_is_snapshotted_at_order_time(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, order_payload(menu_item), format="json")
        menu_item.price = 99000
        menu_item.save()

        order = Order.objects.get(pk=response.data["id"])
        assert str(order.items.first().unit_price) == "35000.00"

    def test_delivery_estimate_is_set(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, order_payload(menu_item), format="json")

        assert response.data["estimated_delivery_time"] is not None

    def test_stock_is_reserved(self, auth, customer, menu_item):
        auth(customer).post(ORDERS_URL, order_payload(menu_item, quantity=4), format="json")

        menu_item.refresh_from_db()
        assert menu_item.stock == 6

    def test_rejects_order_above_available_stock(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL, order_payload(menu_item, quantity=11), format="json"
        )

        assert response.status_code == 400
        assert "items" in response.data
        menu_item.refresh_from_db()
        assert menu_item.stock == 10

    def test_rejects_unavailable_item(self, auth, customer, menu_item):
        MenuItem.objects.filter(pk=menu_item.pk).update(is_available=False)

        response = auth(customer).post(ORDERS_URL, order_payload(menu_item), format="json")

        assert response.status_code == 400

    def test_rejects_empty_item_list(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL, order_payload(menu_item, items=[]), format="json"
        )

        assert response.status_code == 400

    def test_rejects_the_same_dish_twice(self, auth, customer, menu_item):
        items = [
            {"menu_item": menu_item.pk, "quantity": 1},
            {"menu_item": menu_item.pk, "quantity": 2},
        ]

        response = auth(customer).post(
            ORDERS_URL, order_payload(menu_item, items=items), format="json"
        )

        assert response.status_code == 400

    def test_rejects_invalid_phone_number(self, auth, customer, menu_item):
        payload = order_payload(menu_item, phone_number="12345")

        response = auth(customer).post(ORDERS_URL, payload, format="json")

        assert response.status_code == 400
        assert "phone_number" in response.data

    def test_nothing_is_written_when_one_item_fails(self, auth, customer, menu_item, category):
        """The whole order is one transaction, so a bad line rolls everything back."""
        sold_out = MenuItem.objects.create(
            category=category, name="Hot dog", price=20000, stock=1
        )
        items = [
            {"menu_item": menu_item.pk, "quantity": 1},
            {"menu_item": sold_out.pk, "quantity": 5},
        ]

        response = auth(customer).post(
            ORDERS_URL, order_payload(menu_item, items=items), format="json"
        )

        assert response.status_code == 400
        assert Order.objects.count() == 0
        menu_item.refresh_from_db()
        assert menu_item.stock == 10


class TestOrderVisibility:
    @pytest.fixture
    def order(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, order_payload(menu_item), format="json")
        return Order.objects.get(pk=response.data["id"])

    def test_customer_sees_only_their_own_orders(self, order, auth, other_customer):
        response = auth(other_customer).get(ORDERS_URL)

        assert response.data["count"] == 0

    def test_customer_cannot_open_someone_elses_order(self, order, auth, other_customer):
        url = reverse("orders:order-detail", args=[order.pk])

        assert auth(other_customer).get(url).status_code == 404

    def test_waiter_sees_every_order(self, order, auth, waiter):
        response = auth(waiter).get(ORDERS_URL)

        assert response.data["count"] == 1

    def test_orders_can_be_filtered_by_status(self, order, auth, customer):
        response = auth(customer).get(ORDERS_URL, {"status": Order.Status.DELIVERED})

        assert response.data["count"] == 0
