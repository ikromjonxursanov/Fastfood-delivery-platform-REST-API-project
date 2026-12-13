"""Guards against N+1 queries on the list endpoints."""

import pytest
from django.urls import reverse

from menu.models import Category, MenuItem
from orders.models import Order, OrderItem

pytestmark = pytest.mark.django_db


@pytest.fixture
def many_orders(customer, category):
    items = [
        MenuItem.objects.create(category=category, name=f"Dish {i}", price=10000, stock=100)
        for i in range(5)
    ]
    for _ in range(10):
        order = Order.objects.create(
            user=customer,
            phone_number="+998901234567",
            delivery_address="Tashkent",
        )
        for item in items:
            OrderItem.objects.create(order=order, menu_item=item, quantity=1)
        order.refresh_totals()


def test_order_list_query_count_is_constant(
    many_orders, auth, customer, django_assert_num_queries
):
    """Ten orders with fifty items in total must not cost fifty extra queries."""
    with django_assert_num_queries(4):
        response = auth(customer).get(reverse("orders:order-list"))

    assert response.data["count"] == 10


def test_menu_list_does_not_query_per_category(
    db, auth, customer, django_assert_num_queries
):
    for index in range(10):
        category = Category.objects.create(name=f"Category {index}")
        MenuItem.objects.create(category=category, name=f"Dish {index}", price=10000, stock=5)

    with django_assert_num_queries(2):
        response = auth(customer).get(reverse("menu:menuitem-list"))

    assert response.data["count"] == 10
