"""Celery tasks. They run eagerly in tests, so the logic is covered normally."""

from datetime import UTC, timedelta

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from orders import services, tasks
from orders.models import Order, OrderStatusHistory

pytestmark = pytest.mark.django_db

ORDERS_URL = reverse("v1:orders:order-list")


class TestOrderNotifications:
    def test_checkout_queues_a_confirmation_email(
        self, auth, customer, menu_item, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            response = auth(customer).post(
                ORDERS_URL,
                {
                    "phone_number": "+998901234567",
                    "delivery_address": "Tashkent",
                    "items": [{"menu_item": menu_item.pk, "quantity": 1}],
                },
                format="json",
            )

        assert response.status_code == 201
        assert len(mail.outbox) == 1
        assert str(response.data["id"]) in mail.outbox[0].subject

    def test_the_email_lists_the_snapshotted_lines(self, order):
        tasks.send_order_created_notification(order.pk)

        assert "Cheeseburger" in mail.outbox[0].body
        assert "70000.00" in mail.outbox[0].body

    def test_a_rolled_back_order_sends_nothing(
        self, auth, customer, menu_item, django_capture_on_commit_callbacks
    ):
        """on_commit means a failed checkout never announces itself."""
        with django_capture_on_commit_callbacks(execute=True):
            response = auth(customer).post(
                ORDERS_URL,
                {
                    "phone_number": "+998901234567",
                    "delivery_address": "Tashkent",
                    "items": [{"menu_item": menu_item.pk, "quantity": 999}],
                },
                format="json",
            )

        assert response.status_code == 400
        assert mail.outbox == []

    def test_a_missing_order_is_skipped_not_retried_forever(self, db):
        assert tasks.send_order_created_notification(999_999) == "skipped"

    def test_a_status_change_notifies_the_customer(self, order, manager):
        tasks.send_order_status_notification(order.pk, Order.Status.CONFIRMED)

        assert "confirmed" in mail.outbox[0].subject


class TestStaleOrderReaper:
    def test_an_abandoned_order_is_cancelled(self, order, menu_item, settings):
        settings.ORDER_STALE_AFTER_MINUTES = 30
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=45))

        result = tasks.cancel_stale_orders()

        order.refresh_from_db()
        assert result == {"candidates": 1, "cancelled": 1}
        assert order.status == Order.Status.CANCELLED

    def test_the_freed_stock_goes_back_to_the_menu(self, order, menu_item, settings):
        """The reason this task exists: abandoned carts must not sell out the menu."""
        settings.ORDER_STALE_AFTER_MINUTES = 30
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=45))
        menu_item.refresh_from_db()
        assert menu_item.stock == 8

        tasks.cancel_stale_orders()

        menu_item.refresh_from_db()
        assert menu_item.stock == 10

    def test_a_recent_order_is_left_alone(self, order, settings):
        settings.ORDER_STALE_AFTER_MINUTES = 30

        assert tasks.cancel_stale_orders() == {"candidates": 0, "cancelled": 0}
        order.refresh_from_db()
        assert order.status == Order.Status.PENDING

    def test_a_confirmed_order_is_never_reaped(self, order, manager, settings):
        """Once staff confirm it, it is the restaurant's problem, not an abandoned cart."""
        settings.ORDER_STALE_AFTER_MINUTES = 30
        services.transition_order(
            order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=manager
        )
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=45))

        assert tasks.cancel_stale_orders()["cancelled"] == 0

    def test_the_cancellation_is_attributed_to_the_system(self, order, settings):
        settings.ORDER_STALE_AFTER_MINUTES = 30
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=45))

        tasks.cancel_stale_orders()

        entry = OrderStatusHistory.objects.filter(order=order).last()
        assert entry.changed_by is None
        assert "Automatically cancelled" in entry.reason

    def test_one_failure_does_not_abort_the_sweep(
        self, customer, other_customer, menu_item, place_order, settings, monkeypatch
    ):
        settings.ORDER_STALE_AFTER_MINUTES = 30
        first = place_order(customer, menu_item, quantity=1)
        second = place_order(other_customer, menu_item, quantity=1)
        Order.objects.filter(pk__in=[first.pk, second.pk]).update(
            created_at=timezone.now() - timedelta(minutes=45)
        )

        original = services.cancel_order
        calls = {"n": 0}

        def flaky(**kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                from core.exceptions import ConflictError

                raise ConflictError("raced")
            return original(**kwargs)

        monkeypatch.setattr(services, "cancel_order", flaky)

        result = tasks.cancel_stale_orders()

        assert result == {"candidates": 2, "cancelled": 1}


class TestReporting:
    """The window is the restaurant's local day, which is the whole difficulty.

    These tests place the delivery at a timestamp derived from the window
    itself, never at "six hours ago". The earlier version did the latter and so
    only passed when the suite happened to run during a few hours of the day —
    green on a developer's machine at 04:00 local, red in CI at 12:00 UTC.
    """

    @staticmethod
    def _inside_window():
        """A timestamp squarely inside yesterday's local trading day."""
        since, until = tasks.report_window()
        return since + (until - since) / 2

    def test_the_report_aggregates_delivered_orders(self, order, manager, advance_to):
        advance_to(order, Order.Status.DELIVERED, actor=manager)
        Order.objects.filter(pk=order.pk).update(delivered_at=self._inside_window())

        report = tasks.build_daily_sales_report()

        assert report["totals"][0]["order_count"] == "1"
        assert report["totals"][0]["net_revenue"] == "70000.00"

    def test_top_items_are_grouped_by_the_snapshot_name(
        self, order, manager, advance_to, menu_item
    ):
        """Grouping by the live dish would break for renamed or archived items."""
        advance_to(order, Order.Status.DELIVERED, actor=manager)
        Order.objects.filter(pk=order.pk).update(delivered_at=self._inside_window())
        menu_item.name = "Renamed"
        menu_item.save(update_fields=["name"])

        report = tasks.build_daily_sales_report()

        assert report["top_items"][0]["item_name"] == "Cheeseburger"
        assert report["top_items"][0]["portions"] == "2"

    def test_an_empty_window_produces_an_empty_report(self, db):
        report = tasks.build_daily_sales_report()

        assert report["totals"] == []
        assert report["top_items"] == []

    def test_an_order_delivered_today_is_not_in_yesterdays_report(self, order, manager, advance_to):
        """The window is half-open: today's sales belong to tomorrow's report."""
        advance_to(order, Order.Status.DELIVERED, actor=manager)
        _, until = tasks.report_window()
        Order.objects.filter(pk=order.pk).update(delivered_at=until + timedelta(minutes=1))

        assert tasks.build_daily_sales_report()["totals"] == []

    def test_an_explicit_window_can_be_requested(self, order, manager, advance_to):
        """Lets an operator re-run a specific day without waiting for the clock."""
        advance_to(order, Order.Status.DELIVERED, actor=manager)
        delivered = self._inside_window() - timedelta(days=3)
        Order.objects.filter(pk=order.pk).update(delivered_at=delivered)

        assert tasks.build_daily_sales_report()["totals"] == []

        _, until = tasks.report_window()
        report = tasks.build_daily_sales_report(until_iso=(until - timedelta(days=3)).isoformat())
        assert report["totals"][0]["order_count"] == "1"


class TestReportWindow:
    """Pins the boundary itself, independently of any order data."""

    def test_the_window_ends_at_local_midnight(self):
        since, until = tasks.report_window()
        local_end = timezone.localtime(until)

        assert (local_end.hour, local_end.minute, local_end.second) == (0, 0, 0)
        assert until - since == timedelta(days=1)

    def test_local_midnight_is_not_utc_midnight(self, settings):
        """The bug this guards: a five-hour offset silently refiled every
        evening's sales into the wrong day."""
        assert settings.TIME_ZONE == "Asia/Tashkent"

        _, until = tasks.report_window()

        assert until.astimezone(UTC).hour == 19

    def test_a_longer_window_extends_backwards(self):
        since_one, until_one = tasks.report_window(days=1)
        since_seven, until_seven = tasks.report_window(days=7)

        assert until_seven == until_one
        assert since_one - since_seven == timedelta(days=6)


class TestMaintenance:
    def test_expired_idempotency_records_are_purged(self, customer):
        from core.models import IdempotencyRecord

        IdempotencyRecord.objects.create(
            key="old",
            user=customer,
            endpoint="orders.create",
            request_fingerprint="x",
            expires_at=timezone.now() - timedelta(days=2),
        )
        IdempotencyRecord.objects.create(
            key="fresh",
            user=customer,
            endpoint="orders.create",
            request_fingerprint="x",
            expires_at=timezone.now() + timedelta(days=2),
        )

        assert tasks.purge_expired_idempotency_records() == 1
        assert IdempotencyRecord.objects.get().key == "fresh"


class TestBrokerOutage:
    """A committed state change must not be reported as a failure.

    The enqueue runs in ``transaction.on_commit``, after the database has
    accepted the write. Letting a broker error propagate would return 500 for
    work that succeeded, and the client's retry would then collide with it.
    """

    def test_a_dead_broker_does_not_fail_a_status_transition(
        self, order, auth, manager, monkeypatch, django_capture_on_commit_callbacks
    ):
        from orders import tasks

        monkeypatch.setattr(
            tasks.send_order_status_notification,
            "delay",
            lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("broker down")),
        )

        with django_capture_on_commit_callbacks(execute=True):
            response = auth(manager).patch(
                reverse("v1:orders:order-set-status", args=[order.public_id]),
                {"status": Order.Status.CONFIRMED},
                format="json",
            )

        assert response.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.CONFIRMED
