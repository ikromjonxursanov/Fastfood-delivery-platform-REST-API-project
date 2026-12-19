"""N+1 regression guards.

These assert *exact* query counts. That is intentional: a loosely-bounded
assertion ("fewer than 20") silently tolerates the exact regression it exists to
catch. When a count legitimately changes, the diff forces a reviewer to look at
why.
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from menu.factories import CategoryFactory, MenuItemFactory
from orders import services

pytestmark = pytest.mark.django_db

ORDERS_URL = reverse("v1:orders:order-list")
ITEMS_URL = reverse("v1:menu:menuitem-list")


@pytest.fixture
def many_orders(customer, category):
    items = [
        MenuItemFactory(category=category, name=f"Dish {i}", price="10000.00", stock=1000)
        for i in range(5)
    ]
    for _ in range(10):
        services.create_order(
            user=customer,
            phone_number="+998901234567",
            delivery_address="Tashkent",
            items=[{"menu_item_id": item.pk, "quantity": 1} for item in items],
        )


def test_order_list_cost_is_independent_of_row_count(
    many_orders, auth, customer, django_assert_num_queries
):
    """Ten orders with fifty lines must not cost fifty extra queries.

    Expected: count, orders page, prefetched items - three, whatever the volume.
    """
    with django_assert_num_queries(3):
        response = auth(customer).get(ORDERS_URL)

    assert response.data["count"] == 10
    assert len(response.data["results"][0]["items"]) == 5


def test_order_detail_cost_is_constant(order, auth, customer, django_assert_num_queries):
    """Detail adds the status history and payments - two prefetches, not N."""
    url = reverse("v1:orders:order-detail", args=[order.public_id])

    # order + items + status_history + payments.
    with django_assert_num_queries(4):
        assert auth(customer).get(url).status_code == 200


def test_menu_list_does_not_query_per_category(db, api, django_assert_num_queries):
    for index in range(10):
        MenuItemFactory(
            category=CategoryFactory(name=f"Category {index}"),
            name=f"Dish {index}",
            price="10000.00",
            stock=5,
        )

    # count, page, prefetched tags.
    with django_assert_num_queries(3):
        response = api.get(ITEMS_URL)

    assert response.data["count"] == 10


def test_menu_list_does_not_query_per_tag(db, api, category, django_assert_num_queries):
    from menu.factories import TagFactory

    tags = [TagFactory(name=f"tag{i}") for i in range(3)]
    for index in range(10):
        MenuItemFactory(
            category=category, name=f"Dish {index}", price="10000.00", stock=5, tags=tags
        )

    with django_assert_num_queries(3):
        response = api.get(ITEMS_URL)

    assert len(response.data["results"][0]["tags"]) == 3


def test_category_list_does_not_count_items_one_by_one(db, api, django_assert_num_queries):
    for index in range(10):
        MenuItemFactory(
            category=CategoryFactory(name=f"Category {index}"),
            name=f"Dish {index}",
            price="10000.00",
            stock=5,
        )

    # The item_count annotation must be part of the page query, not a query each.
    with django_assert_num_queries(2):
        response = api.get(reverse("v1:menu:category-list"))

    assert all(row["item_count"] == 1 for row in response.data["results"])


def test_staff_order_list_is_also_constant(many_orders, auth, manager, django_assert_num_queries):
    """Staff see every order, so this is the query path that matters at scale."""
    with django_assert_num_queries(3):
        assert auth(manager).get(ORDERS_URL).data["count"] == 10


def test_checkout_query_count_does_not_grow_per_line(
    auth, customer, category, django_assert_num_queries
):
    """Checkout must batch its writes, not issue a round trip per line.

    Asserted as "the same count for 1 line and for 10" rather than as a magic
    number, because that is the actual property being defended: a regression
    that adds a query per item would break this no matter what the baseline is.
    """
    items = [
        MenuItemFactory(category=category, name=f"Dish {i}", price="10000.00", stock=100)
        for i in range(10)
    ]

    def checkout(client, lines):
        return client.post(
            ORDERS_URL,
            {
                "phone_number": "+998901234567",
                "delivery_address": "Tashkent",
                "items": [{"menu_item": item.pk, "quantity": 1} for item in lines],
            },
            format="json",
        )

    client = auth(customer)

    with CaptureQueriesContext(connection) as single:
        assert checkout(client, items[:1]).status_code == 201

    with CaptureQueriesContext(connection) as ten:
        assert checkout(client, items).status_code == 201

    assert len(ten) == len(single), (
        f"checkout cost grew from {len(single)} to {len(ten)} queries "
        f"when the cart went from 1 line to 10"
    )
