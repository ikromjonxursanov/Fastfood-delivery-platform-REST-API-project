"""Every failure path must produce the same envelope - this is the frontend contract."""

import pytest
from django.urls import reverse
from rest_framework.exceptions import NotFound, Throttled, ValidationError

from core.exceptions import ErrorCode, api_exception_handler
from core.testing import assert_error, error_details

pytestmark = pytest.mark.django_db


class TestEnvelopeShape:
    def test_every_error_has_the_same_four_keys(self, api):
        response = api.get(reverse("v1:orders:order-list"))

        payload = assert_error(response, 401, ErrorCode.NOT_AUTHENTICATED)
        assert set(payload) == {"code", "message", "details", "request_id"}
        assert response.data["success"] is False

    def test_missing_credentials_is_401_not_403(self, api):
        assert_error(api.get(reverse("v1:orders:order-list")), 401, ErrorCode.NOT_AUTHENTICATED)

    def test_insufficient_role_is_403(self, auth, customer, category):
        response = auth(customer).post(
            reverse("v1:menu:menuitem-list"),
            {"category": category.pk, "name": "Pizza", "price": "1.00"},
            format="json",
        )

        assert_error(response, 403, ErrorCode.PERMISSION_DENIED)

    def test_unknown_resource_is_404(self, auth, customer):
        response = auth(customer).get(
            reverse("v1:menu:menuitem-detail", args=[999_999]),
        )

        assert_error(response, 404, ErrorCode.NOT_FOUND)

    def test_wrong_method_is_405(self, auth, customer):
        response = auth(customer).delete(reverse("v1:orders:order-list"))

        assert_error(response, 405, ErrorCode.METHOD_NOT_ALLOWED)

    def test_validation_errors_are_keyed_by_field(self, api):
        response = api.post(reverse("v1:users:register"), {}, format="json")

        details = error_details(response)
        assert_error(response, 400, ErrorCode.VALIDATION_ERROR)
        assert {"username", "email", "password", "password2"} <= set(details)
        assert isinstance(details["username"], list)

    def test_message_is_a_displayable_sentence(self, api):
        response = api.post(reverse("v1:users:register"), {}, format="json")

        message = response.data["error"]["message"]
        assert isinstance(message, str) and message.strip()

    def test_request_id_matches_the_response_header(self, api):
        response = api.get(reverse("v1:orders:order-list"))

        assert response.data["error"]["request_id"] == response["X-Request-ID"]


class TestHandlerUnit:
    """Exercise the handler directly for paths a client cannot easily trigger."""

    def _handle(self, exc):
        return api_exception_handler(exc, {"view": None, "request": None})

    def test_unhandled_exception_becomes_a_generic_500(self):
        response = self._handle(RuntimeError("boom: secret connection string"))

        assert response.status_code == 500
        assert response.data["error"]["code"] == ErrorCode.INTERNAL_SERVER_ERROR
        # The internal message must never reach the client.
        assert "secret connection string" not in str(response.data)

    def test_throttling_exposes_retry_after(self):
        response = self._handle(Throttled(wait=42.0))

        assert response.status_code == 429
        assert response.data["error"]["code"] == ErrorCode.THROTTLED
        assert response.data["error"]["details"]["retry_after_seconds"] == 43
        assert response["Retry-After"] == "43"

    def test_nested_validation_errors_are_preserved(self):
        exc = ValidationError({"items": {0: ["Only 2 left."]}})

        response = self._handle(exc)

        assert response.data["error"]["details"]["items"] == {"0": ["Only 2 left."]}
        assert response.data["error"]["message"] == "Only 2 left."

    def test_list_detail_lands_under_non_field_errors(self):
        response = self._handle(NotFound(["gone"]))

        assert response.data["error"]["details"]["non_field_errors"] == ["gone"]


class TestThrottlingContract:
    def test_auth_scope_returns_429_with_the_shared_envelope(self, api, throttle_rates):
        """Register/login are the brute-force surface; the limit must actually bite."""
        throttle_rates(auth="2/hour")
        url = reverse("v1:users:login")
        payload = {"username": "nobody", "password": "nope"}

        statuses = [api.post(url, payload, format="json").status_code for _ in range(4)]

        assert statuses[-1] == 429
        response = api.post(url, payload, format="json")
        assert_error(response, 429, ErrorCode.THROTTLED)
        assert int(response["Retry-After"]) > 0


class TestThrottleResilience:
    """A cache outage must not take the API down with it."""

    def test_requests_are_allowed_when_the_throttle_backend_misbehaves(
        self, api, menu_item, monkeypatch
    ):
        # django-redis with IGNORE_EXCEPTIONS returns None rather than the
        # supplied default, which DRF then calls len() on.
        monkeypatch.setattr(
            "rest_framework.throttling.SimpleRateThrottle.cache.get", lambda *a, **kw: None
        )

        assert api.get(reverse("v1:menu:menuitem-list")).status_code == 200


class TestPostCommitSideEffects:
    """A committed write must not be reported as a failure.

    Anything scheduled with ``transaction.on_commit`` runs after the database
    has already accepted the write. If it raises, the client sees a 500 for work
    that actually succeeded - and retries it, colliding with the order, stock
    reservation and promo redemption the "failed" request already created.
    """

    def test_a_dead_broker_does_not_fail_a_successful_checkout(
        self, auth, customer, menu_item, monkeypatch, django_capture_on_commit_callbacks
    ):
        from orders import tasks

        def broker_down(*args, **kwargs):
            raise ConnectionError("Error 61 connecting to 127.0.0.1:6379. Connection refused.")

        monkeypatch.setattr(tasks.send_order_created_notification, "delay", broker_down)

        with django_capture_on_commit_callbacks(execute=True):
            response = auth(customer).post(
                reverse("v1:orders:order-list"),
                {
                    "phone_number": "+998901234567",
                    "delivery_address": "Tashkent",
                    "items": [{"menu_item": menu_item.pk, "quantity": 1}],
                },
                format="json",
            )

        assert response.status_code == 201
        menu_item.refresh_from_db()
        assert menu_item.stock == 9, "the reservation must still have been applied"

    def test_the_dropped_enqueue_is_logged_as_an_error(self, caplog):
        """Swallowed, but never silent: on-call has to be able to see it."""
        import logging

        from core.enqueue import safe_delay

        class DeadTask:
            name = "orders.tasks.send_order_created_notification"

            def delay(self, *args, **kwargs):
                raise ConnectionError("broker down")

        with caplog.at_level(logging.ERROR, logger="core.enqueue"):
            assert safe_delay(DeadTask(), 42) is None

        assert "Failed to enqueue task" in caplog.text
        assert any(
            getattr(record, "event", None) == "task_enqueue_failed" for record in caplog.records
        )
