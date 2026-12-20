"""Payments: no double charges, no paying a cancelled order."""

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from core.exceptions import ErrorCode
from core.testing import assert_error
from orders import services
from orders.models import Order, Payment

pytestmark = pytest.mark.django_db


def pay_url(order):
    return reverse("v1:orders:order-pay", args=[order.public_id])


class TestPaymentFlow:
    def test_a_customer_can_pay_for_their_order(self, order, auth, customer):
        response = auth(customer).post(pay_url(order), {"method": "card"}, format="json")

        assert response.status_code == 201
        assert response.data["status"] == Payment.Status.SUCCEEDED
        assert response.data["amount"] == "70000.00"

    def test_the_amount_comes_from_the_order_not_the_client(self, order, auth, customer):
        response = auth(customer).post(
            pay_url(order), {"method": "card", "amount": "1.00"}, format="json"
        )

        assert response.data["amount"] == str(order.total_price)

    def test_paying_confirms_a_pending_order(self, order, auth, customer):
        auth(customer).post(pay_url(order), {"method": "card"}, format="json")

        order.refresh_from_db()
        assert order.status == Order.Status.CONFIRMED
        assert order.confirmed_at is not None

    def test_the_confirmation_is_attributed_in_the_history(self, order, auth, customer):
        auth(customer).post(pay_url(order), {"method": "card"}, format="json")

        entry = order.status_history.last()
        assert entry.to_status == Order.Status.CONFIRMED
        assert entry.reason == "Payment received"
        assert entry.changed_by == customer

    def test_a_second_payment_is_rejected(self, order, auth, customer):
        client = auth(customer)
        client.post(pay_url(order), {"method": "card"}, format="json")

        response = client.post(pay_url(order), {"method": "cash"}, format="json")

        assert_error(response, 400, ErrorCode.PAYMENT_ALREADY_SETTLED)
        assert order.payments.filter(status=Payment.Status.SUCCEEDED).count() == 1

    def test_a_cancelled_order_cannot_be_paid(self, order, auth, customer):
        services.cancel_order(order_id=order.pk, actor=customer)

        response = auth(customer).post(pay_url(order), {"method": "card"}, format="json")

        assert_error(response, 409, ErrorCode.CONFLICT)
        assert order.payments.count() == 0

    def test_an_unknown_method_is_rejected(self, order, auth, customer):
        assert_error(auth(customer).post(pay_url(order), {"method": "crypto"}, format="json"), 400)

    def test_payments_appear_on_the_order_detail(self, order, auth, customer):
        client = auth(customer)
        client.post(pay_url(order), {"method": "cash"}, format="json")

        detail = client.get(reverse("v1:orders:order-detail", args=[order.public_id]))

        assert len(detail.data["payments"]) == 1
        assert detail.data["payments"][0]["method"] == "cash"


class TestPaymentConstraints:
    def test_only_one_payment_per_order_may_succeed(self, order):
        """A partial unique index, so a race cannot double charge either."""
        Payment.objects.create(
            order=order,
            amount=order.total_price,
            method=Payment.Method.CARD,
            status=Payment.Status.SUCCEEDED,
            paid_at=timezone.now(),
        )

        with (
            pytest.raises(IntegrityError, match="unique_succeeded_payment_per_order"),
            transaction.atomic(),
        ):
            Payment.objects.create(
                order=order,
                amount=order.total_price,
                method=Payment.Method.CASH,
                status=Payment.Status.SUCCEEDED,
                paid_at=timezone.now(),
            )

    def test_several_failed_attempts_are_allowed(self, order):
        """A declined card followed by a successful one is normal and auditable."""
        for _ in range(3):
            Payment.objects.create(
                order=order,
                amount=order.total_price,
                method=Payment.Method.CARD,
                status=Payment.Status.FAILED,
                failure_reason="Declined",
            )

        assert order.payments.count() == 3

    def test_the_amount_must_be_positive(self, order):
        with pytest.raises(IntegrityError, match="payment_amount_positive"), transaction.atomic():
            Payment.objects.create(order=order, amount="0.00", method=Payment.Method.CASH)

    def test_a_successful_payment_must_have_a_timestamp(self, order):
        with (
            pytest.raises(IntegrityError, match="payment_succeeded_has_timestamp"),
            transaction.atomic(),
        ):
            Payment.objects.create(
                order=order,
                amount=order.total_price,
                method=Payment.Method.CASH,
                status=Payment.Status.SUCCEEDED,
            )

    def test_the_public_id_is_a_uuid(self, order, auth, customer):
        response = auth(customer).post(pay_url(order), {"method": "cash"}, format="json")

        payment = Payment.objects.get()
        assert str(response.data["id"]) == str(payment.public_id)
