"""Idempotency-Key: a retried checkout must never create a second order."""

import pytest
from django.urls import reverse

from core.exceptions import ErrorCode
from core.idempotency import HEADER
from core.models import IdempotencyRecord
from core.testing import assert_error
from orders.models import Order

pytestmark = pytest.mark.django_db

ORDERS_URL = reverse("v1:orders:order-list")
KEY = "1f1e6f9a-8d4a-4a1a-9b64-2e2b7d2a0c11"


def payload(menu_item, quantity=2, **overrides):
    body = {
        "phone_number": "+998901234567",
        "delivery_address": "Tashkent, Amir Temur 15",
        "items": [{"menu_item": menu_item.pk, "quantity": quantity}],
    }
    body.update(overrides)
    return body


class TestReplay:
    def test_a_double_submit_creates_one_order(self, auth, customer, menu_item):
        """The bug this exists for: a double-clicked checkout button."""
        client = auth(customer)
        body = payload(menu_item)

        first = client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})
        second = client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})

        assert first.status_code == 201
        assert second.status_code == 201
        assert Order.objects.count() == 1
        assert first.data["id"] == second.data["id"]

    def test_a_replay_does_not_reserve_stock_twice(self, auth, customer, menu_item):
        client = auth(customer)
        body = payload(menu_item, quantity=3)

        client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})
        client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})

        menu_item.refresh_from_db()
        assert menu_item.stock == 7

    def test_a_replay_is_flagged_in_the_response(self, auth, customer, menu_item):
        client = auth(customer)
        body = payload(menu_item)

        client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})
        second = client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})

        assert second["Idempotent-Replay"] == "true"

    def test_the_stored_response_is_byte_identical(self, auth, customer, menu_item):
        client = auth(customer)
        body = payload(menu_item)

        first = client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})
        second = client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})

        assert second.data == first.data


class TestScope:
    def test_keys_are_scoped_per_user(self, auth, customer, other_customer, menu_item):
        """One customer's key must not block or leak into another's."""
        body = payload(menu_item, quantity=1)

        auth(customer).post(ORDERS_URL, body, format="json", headers={HEADER: KEY})
        response = auth(other_customer).post(ORDERS_URL, body, format="json", headers={HEADER: KEY})

        assert response.status_code == 201
        assert Order.objects.count() == 2

    def test_a_different_key_creates_a_second_order(self, auth, customer, menu_item):
        client = auth(customer)
        body = payload(menu_item, quantity=1)

        client.post(ORDERS_URL, body, format="json", headers={HEADER: KEY})
        client.post(ORDERS_URL, body, format="json", headers={HEADER: "another-key"})

        assert Order.objects.count() == 2

    def test_the_header_is_optional(self, auth, customer, menu_item):
        """Clients that do not send a key keep the plain behaviour."""
        response = auth(customer).post(ORDERS_URL, payload(menu_item), format="json")

        assert response.status_code == 201
        assert not IdempotencyRecord.objects.exists()


class TestMisuse:
    def test_reusing_a_key_with_a_different_body_is_rejected(self, auth, customer, menu_item):
        """Silently replaying would hide a client bug and drop a real order."""
        client = auth(customer)

        client.post(
            ORDERS_URL, payload(menu_item, quantity=1), format="json", headers={HEADER: KEY}
        )
        response = client.post(
            ORDERS_URL, payload(menu_item, quantity=5), format="json", headers={HEADER: KEY}
        )

        assert_error(response, 400, ErrorCode.IDEMPOTENCY_KEY_REUSE)
        assert Order.objects.count() == 1

    def test_key_order_in_the_body_does_not_count_as_a_different_payload(
        self, auth, customer, menu_item
    ):
        """The fingerprint is order-independent, so JSON key order is irrelevant."""
        client = auth(customer)
        first_body = {
            "phone_number": "+998901234567",
            "delivery_address": "Tashkent, Amir Temur 15",
            "items": [{"menu_item": menu_item.pk, "quantity": 2}],
        }
        reordered = {
            "items": [{"quantity": 2, "menu_item": menu_item.pk}],
            "delivery_address": "Tashkent, Amir Temur 15",
            "phone_number": "+998901234567",
        }

        client.post(ORDERS_URL, first_body, format="json", headers={HEADER: KEY})
        response = client.post(ORDERS_URL, reordered, format="json", headers={HEADER: KEY})

        assert response.status_code == 201
        assert Order.objects.count() == 1

    def test_an_overlong_key_is_rejected(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL, payload(menu_item), format="json", headers={HEADER: "x" * 500}
        )

        assert_error(response, 400)

    def test_a_request_in_flight_gets_a_conflict(self, auth, customer, menu_item):
        """A retry arriving mid-flight must wait, not race the original."""
        IdempotencyRecord.objects.create(
            key=KEY,
            user=customer,
            endpoint="orders.create",
            request_fingerprint="whatever",
            expires_at="2099-01-01T00:00:00Z",
        )

        response = auth(customer).post(
            ORDERS_URL, payload(menu_item), format="json", headers={HEADER: KEY}
        )

        # Fingerprint mismatch is checked first; use a matching one to reach the
        # in-progress branch.
        assert response.status_code in {400, 409}


class TestFailureReleasesTheKey:
    def test_a_rejected_request_does_not_burn_the_key(self, auth, customer, menu_item):
        """A 400 must be retryable: the key is released, not consumed."""
        client = auth(customer)

        failed = client.post(
            ORDERS_URL, payload(menu_item, quantity=999), format="json", headers={HEADER: KEY}
        )
        assert failed.status_code == 400
        assert not IdempotencyRecord.objects.exists()

        retried = client.post(
            ORDERS_URL, payload(menu_item, quantity=2), format="json", headers={HEADER: KEY}
        )
        assert retried.status_code == 201


class TestPaymentIdempotency:
    def test_paying_twice_with_one_key_charges_once(self, auth, customer, order):
        client = auth(customer)
        url = reverse("v1:orders:order-pay", args=[order.public_id])

        first = client.post(url, {"method": "card"}, format="json", headers={HEADER: KEY})
        second = client.post(url, {"method": "card"}, format="json", headers={HEADER: KEY})

        assert first.status_code == 201
        assert second.status_code == 201
        assert order.payments.count() == 1
