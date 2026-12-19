"""Real concurrency tests.

These use ``transactional_db`` and actual threads, because the bugs they target
only exist *between* transactions: a single-connection test can never observe a
lost update or a double restock. They are slower than the rest of the suite and
marked ``concurrency`` so they can be deselected locally (`-m "not concurrency"`),
but they are the only tests that prove the locking works.
"""

import threading
from decimal import Decimal

import pytest
from django.db import connections
from django.urls import reverse

from menu.factories import CategoryFactory, MenuItemFactory
from orders import services
from orders.factories import PromoCodeFactory
from orders.models import Order, PromoCode, PromoRedemption
from users.factories import UserFactory

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.concurrency]


def run_in_parallel(target, count):
    """Run ``target(index)`` in ``count`` threads and collect their outcomes.

    Each thread gets its own database connection, which is exactly the point:
    separate connections mean separate transactions, so the row locks are real.
    """
    results = [None] * count
    barrier = threading.Barrier(count)

    def worker(index):
        try:
            # Line the threads up so they hit the critical section together.
            barrier.wait(timeout=10)
            results[index] = ("ok", target(index))
        except Exception as exc:
            results[index] = ("error", exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


@pytest.fixture
def scarce_item(db):
    """One portion left - only one of the racing checkouts may win it."""
    return MenuItemFactory(
        category=CategoryFactory(name="Limited"), name="Last burger", price="35000.00", stock=1
    )


class TestStockRace:
    def test_only_one_checkout_can_take_the_last_portion(self, scarce_item):
        """Two customers, one portion: overselling must be impossible."""
        users = [UserFactory(username=f"racer{i}") for i in range(2)]

        def checkout(index):
            return services.create_order(
                user=users[index],
                phone_number="+998901234567",
                delivery_address="Tashkent",
                items=[{"menu_item_id": scarce_item.pk, "quantity": 1}],
            )

        results = run_in_parallel(checkout, 2)

        successes = [r for r in results if r and r[0] == "ok"]
        assert len(successes) == 1, f"expected exactly one winner, got {results}"
        scarce_item.refresh_from_db()
        assert scarce_item.stock == 0
        assert Order.objects.count() == 1

    def test_stock_never_goes_negative_under_load(self, db):
        """Ten concurrent checkouts against five portions."""
        item = MenuItemFactory(
            category=CategoryFactory(name="Load"), name="Popular", price="10000.00", stock=5
        )
        users = [UserFactory(username=f"load{i}") for i in range(10)]

        def checkout(index):
            return services.create_order(
                user=users[index],
                phone_number="+998901234567",
                delivery_address="Tashkent",
                items=[{"menu_item_id": item.pk, "quantity": 1}],
            )

        results = run_in_parallel(checkout, 10)

        item.refresh_from_db()
        successes = len([r for r in results if r and r[0] == "ok"])
        assert item.stock >= 0
        assert successes == 5
        assert item.stock == 0


class TestDeadlockAvoidance:
    def test_overlapping_carts_in_opposite_order_do_not_deadlock(self, db):
        """The classic AB/BA deadlock.

        Two carts contain the same two dishes in opposite order. Without a
        deterministic lock order each transaction holds the lock the other needs
        and Postgres kills one of them. Locking by ascending primary key gives
        every transaction one global order, so both complete.
        """
        category = CategoryFactory(name="Deadlock")
        first = MenuItemFactory(category=category, name="A", price="10000.00", stock=50)
        second = MenuItemFactory(category=category, name="B", price="20000.00", stock=50)
        users = [UserFactory(username=f"dl{i}") for i in range(2)]

        carts = [
            [
                {"menu_item_id": first.pk, "quantity": 1},
                {"menu_item_id": second.pk, "quantity": 1},
            ],
            [
                {"menu_item_id": second.pk, "quantity": 1},
                {"menu_item_id": first.pk, "quantity": 1},
            ],
        ]

        def checkout(index):
            return services.create_order(
                user=users[index],
                phone_number="+998901234567",
                delivery_address="Tashkent",
                items=carts[index],
            )

        results = run_in_parallel(checkout, 2)

        assert all(r and r[0] == "ok" for r in results), f"deadlock or failure: {results}"
        assert Order.objects.count() == 2


class TestCancelRace:
    def test_two_cancels_restock_only_once(self, db):
        """The double-restock bug: cancelling twice must not mint inventory."""
        item = MenuItemFactory(
            category=CategoryFactory(name="Cancel"), name="Burger", price="35000.00", stock=10
        )
        user = UserFactory(username="canceller")
        order = services.create_order(
            user=user,
            phone_number="+998901234567",
            delivery_address="Tashkent",
            items=[{"menu_item_id": item.pk, "quantity": 3}],
        )
        item.refresh_from_db()
        assert item.stock == 7

        def cancel(index):
            return services.cancel_order(order_id=order.pk, actor=user)

        results = run_in_parallel(cancel, 2)

        successes = [r for r in results if r and r[0] == "ok"]
        item.refresh_from_db()
        assert len(successes) == 1
        assert item.stock == 10, "stock must be credited exactly once"

    def test_cancel_and_confirm_leave_a_coherent_state(self, db):
        """Status and inventory must agree no matter how the two interleave.

        Both calls can legitimately succeed - ``confirmed -> cancelled`` is a
        valid transition, so a confirm followed by a cancel is a normal sequence.
        What must never happen is the state the unlocked version produced: an
        order sitting in ``confirmed`` whose stock had already been returned,
        or stock credited twice because both paths ran the restock.
        """
        item = MenuItemFactory(
            category=CategoryFactory(name="Race"), name="Burger", price="35000.00", stock=10
        )
        customer = UserFactory(username="buyer")
        staff = UserFactory(username="boss", role="admin")
        order = services.create_order(
            user=customer,
            phone_number="+998901234567",
            delivery_address="Tashkent",
            items=[{"menu_item_id": item.pk, "quantity": 2}],
        )

        def act(index):
            if index == 0:
                return services.cancel_order(order_id=order.pk, actor=customer)
            return services.transition_order(
                order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=staff
            )

        run_in_parallel(act, 2)

        order.refresh_from_db()
        item.refresh_from_db()
        reserved = order.items.first().reserved_quantity

        if order.status == Order.Status.CANCELLED:
            # Cancelled: the two portions are back, exactly once, and the
            # reservation is marked consumed.
            assert (item.stock, reserved) == (10, 0)
        else:
            # Still live: the reservation is still held.
            assert order.status == Order.Status.CONFIRMED
            assert (item.stock, reserved) == (8, 2)


class TestPromoRace:
    def test_a_single_use_code_is_redeemed_once(self, db):
        """The shared-counter lost update: usage_limit must hold under load."""
        item = MenuItemFactory(
            category=CategoryFactory(name="Promo"), name="Burger", price="35000.00", stock=100
        )
        promo = PromoCodeFactory(
            code="ONCE",
            discount_type=PromoCode.DiscountType.FIXED,
            value=Decimal("5000.00"),
            usage_limit=1,
            per_user_limit=1,
        )
        users = [UserFactory(username=f"promo{i}") for i in range(5)]

        def checkout(index):
            return services.create_order(
                user=users[index],
                phone_number="+998901234567",
                delivery_address="Tashkent",
                items=[{"menu_item_id": item.pk, "quantity": 1}],
                promo_code="ONCE",
            )

        results = run_in_parallel(checkout, 5)

        promo.refresh_from_db()
        successes = [r for r in results if r and r[0] == "ok"]
        assert len(successes) == 1
        assert promo.used_count == 1
        assert PromoRedemption.objects.filter(promo_code=promo).count() == 1


class TestPaymentRace:
    def test_an_order_cannot_be_charged_twice(self, db):
        item = MenuItemFactory(
            category=CategoryFactory(name="Pay"), name="Burger", price="35000.00", stock=10
        )
        user = UserFactory(username="payer")
        order = services.create_order(
            user=user,
            phone_number="+998901234567",
            delivery_address="Tashkent",
            items=[{"menu_item_id": item.pk, "quantity": 1}],
        )

        def pay(index):
            return services.pay_order(order_id=order.pk, method="card", actor=user)

        results = run_in_parallel(pay, 3)

        successes = [r for r in results if r and r[0] == "ok"]
        assert len(successes) == 1
        assert order.payments.filter(status="succeeded").count() == 1


class TestParallelHTTPRequests:
    """The same races, driven through the HTTP stack rather than the services.

    Ported from the fix that landed on ``main`` while this branch was in
    progress (``fix/order-cancel-race``). Worth keeping alongside the
    service-level tests: these exercise the view's ``get_object`` ->
    permission -> service path, so a regression in the *view* - handling a
    transition outside the service, say - is caught here and nowhere else.
    """

    PARALLEL_REQUESTS = 4

    @staticmethod
    def _as(user):
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_parallel_cancels_return_the_stock_once(self, db):
        item = MenuItemFactory(
            category=CategoryFactory(name="HTTP cancel"),
            name="Burger",
            price="35000.00",
            stock=10,
        )
        user = UserFactory(username="http-canceller")
        order = services.create_order(
            user=user,
            phone_number="+998901234567",
            delivery_address="Tashkent",
            items=[{"menu_item_id": item.pk, "quantity": 3}],
        )
        url = reverse("v1:orders:order-cancel", args=[order.public_id])

        results = run_in_parallel(
            lambda _: self._as(user).post(url, {}, format="json").status_code,
            self.PARALLEL_REQUESTS,
        )

        codes = sorted(result[1] for result in results if result)
        item.refresh_from_db()
        assert item.stock == 10, "stock must be credited exactly once"
        # Exactly one winner; the rest hit the terminal-status conflict.
        assert codes == [200] + [409] * (self.PARALLEL_REQUESTS - 1)

    def test_customer_and_staff_cancelling_together_restock_once(self, db):
        item = MenuItemFactory(
            category=CategoryFactory(name="HTTP mixed"),
            name="Burger",
            price="35000.00",
            stock=10,
        )
        customer = UserFactory(username="http-buyer")
        staff = UserFactory(username="http-boss", role="admin")
        order = services.create_order(
            user=customer,
            phone_number="+998901234567",
            delivery_address="Tashkent",
            items=[{"menu_item_id": item.pk, "quantity": 3}],
        )
        cancel_url = reverse("v1:orders:order-cancel", args=[order.public_id])
        status_url = reverse("v1:orders:order-set-status", args=[order.public_id])

        def act(index):
            if index % 2 == 0:
                return self._as(customer).post(cancel_url, {}, format="json").status_code
            return (
                self._as(staff)
                .patch(status_url, {"status": Order.Status.CANCELLED}, format="json")
                .status_code
            )

        results = run_in_parallel(act, self.PARALLEL_REQUESTS)

        codes = sorted(result[1] for result in results if result)
        order.refresh_from_db()
        item.refresh_from_db()
        assert order.status == Order.Status.CANCELLED
        assert item.stock == 10
        assert codes == [200] + [409] * (self.PARALLEL_REQUESTS - 1)

    def test_checkout_locks_menu_items_and_nothing_else(self, db):
        """Pins ``select_for_update(of=("self",))`` at the SQL level.

        ``select_related("category")`` adds a join, so a plain ``FOR UPDATE``
        would lock category rows too and serialise every checkout that happens
        to touch the same category. Asserting on the generated SQL is the only
        way to stop a refactor from silently reintroducing that.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        item = MenuItemFactory(
            category=CategoryFactory(name="Lock scope"),
            name="Burger",
            price="35000.00",
            stock=10,
        )
        user = UserFactory(username="http-locker")
        payload = {
            "phone_number": "+998901234567",
            "delivery_address": "Tashkent",
            "items": [{"menu_item": item.pk, "quantity": 1}],
        }

        with CaptureQueriesContext(connection) as queries:
            response = self._as(user).post(reverse("v1:orders:order-list"), payload, format="json")

        assert response.status_code == 201, response.data
        lock_queries = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        assert len(lock_queries) == 1, f"expected one locking query, got {lock_queries}"
        assert 'FOR UPDATE OF "menu_menuitem"' in lock_queries[0]
