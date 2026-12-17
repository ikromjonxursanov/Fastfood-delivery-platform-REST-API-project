"""Race conditions that only show up with real parallel transactions.

These tests use ``transaction=True``: every request commits on its own
connection, the way production requests do. They need PostgreSQL, because
SQLite has no row-level locks and ``select_for_update`` does nothing there.
"""

import threading

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from orders.models import Order, OrderItem

pytestmark = pytest.mark.django_db(transaction=True)

PARALLEL_REQUESTS = 4


@pytest.fixture
def order(customer, menu_item):
    order = Order.objects.create(
        user=customer,
        phone_number="+998901234567",
        delivery_address="Tashkent, Amir Temur 15",
    )
    OrderItem.objects.create(order=order, menu_item=menu_item, quantity=3)
    menu_item.stock -= 3
    menu_item.save(update_fields=["stock"])
    order.refresh_totals()
    return order


def run_in_parallel(requests):
    """Fire every request at the same moment from its own thread and DB connection."""
    barrier = threading.Barrier(len(requests))
    status_codes = []
    lock = threading.Lock()

    def worker(send):
        try:
            barrier.wait()
            code = send()
            with lock:
                status_codes.append(code)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(send,)) for send in requests]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return sorted(status_codes)


def as_user(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_double_cancel_returns_the_stock_only_once(order, customer, menu_item):
    url = reverse("orders:order-cancel", args=[order.pk])
    stock_after_order = menu_item.stock

    codes = run_in_parallel(
        [lambda: as_user(customer).post(url).status_code] * PARALLEL_REQUESTS
    )

    menu_item.refresh_from_db()
    assert menu_item.stock == stock_after_order + 3
    assert codes == [200] + [400] * (PARALLEL_REQUESTS - 1)


def test_customer_and_staff_cancelling_together_return_the_stock_once(
    order, customer, waiter, menu_item
):
    cancel_url = reverse("orders:order-cancel", args=[order.pk])
    status_url = reverse("orders:order-set-status", args=[order.pk])
    stock_after_order = menu_item.stock

    def customer_cancels():
        return as_user(customer).post(cancel_url).status_code

    def waiter_cancels():
        return (
            as_user(waiter)
            .patch(status_url, {"status": Order.Status.CANCELLED}, format="json")
            .status_code
        )

    codes = run_in_parallel([customer_cancels, waiter_cancels] * (PARALLEL_REQUESTS // 2))

    menu_item.refresh_from_db()
    order.refresh_from_db()
    assert order.status == Order.Status.CANCELLED
    assert menu_item.stock == stock_after_order + 3
    assert codes == [200] + [400] * (PARALLEL_REQUESTS - 1)


def test_creating_an_order_locks_only_the_menu_items(auth, customer, menu_item):
    """MenuItem.Meta.ordering joins Category: the lock must not spread to it."""
    payload = {
        "phone_number": "+998901234567",
        "delivery_address": "Tashkent, Amir Temur 15",
        "items": [{"menu_item": menu_item.pk, "quantity": 1}],
    }
    with CaptureQueriesContext(connection) as queries:
        response = auth(customer).post(reverse("orders:order-list"), payload, format="json")

    assert response.status_code == 201
    lock_queries = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
    assert len(lock_queries) == 1
    assert 'FOR UPDATE OF "menu_menuitem"' in lock_queries[0]
