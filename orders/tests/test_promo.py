"""Promo codes: discount maths, eligibility rules and abuse resistance."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from core.exceptions import ErrorCode
from core.testing import assert_error
from orders.factories import PromoCodeFactory
from orders.models import PromoCode, PromoRedemption

pytestmark = pytest.mark.django_db

VALIDATE_URL = reverse("v1:orders:promo-validate")
ORDERS_URL = reverse("v1:orders:order-list")


def checkout_payload(menu_item, quantity=2, **overrides):
    body = {
        "phone_number": "+998901234567",
        "delivery_address": "Tashkent, Amir Temur 15",
        "items": [{"menu_item": menu_item.pk, "quantity": quantity}],
    }
    body.update(overrides)
    return body


class TestDiscountMaths:
    def test_percentage_discount(self, customer):
        promo = PromoCodeFactory(discount_type=PromoCode.DiscountType.PERCENT, value=Decimal("10"))

        assert promo.discount_for(Decimal("70000.00")) == Decimal("7000.00")

    def test_percentage_discount_is_capped(self, customer):
        promo = PromoCodeFactory(
            discount_type=PromoCode.DiscountType.PERCENT,
            value=Decimal("50"),
            max_discount_amount=Decimal("5000.00"),
        )

        assert promo.discount_for(Decimal("70000.00")) == Decimal("5000.00")

    def test_fixed_discount(self, customer):
        promo = PromoCodeFactory(
            discount_type=PromoCode.DiscountType.FIXED, value=Decimal("15000.00")
        )

        assert promo.discount_for(Decimal("70000.00")) == Decimal("15000.00")

    def test_a_fixed_discount_never_exceeds_the_subtotal(self, customer):
        """An unclamped discount would make the total negative and fail the
        order's check constraint with a 500 instead of a sensible receipt."""
        promo = PromoCodeFactory(
            discount_type=PromoCode.DiscountType.FIXED, value=Decimal("99000.00")
        )

        assert promo.discount_for(Decimal("70000.00")) == Decimal("70000.00")

    def test_rounding_is_to_the_cent(self, customer):
        promo = PromoCodeFactory(
            discount_type=PromoCode.DiscountType.PERCENT, value=Decimal("33.33")
        )

        discount = promo.discount_for(Decimal("100.00"))
        assert discount == Decimal("33.33")
        assert discount.as_tuple().exponent == -2


class TestValidationEndpoint:
    def test_returns_the_discount_without_consuming_it(self, auth, customer):
        PromoCodeFactory(code="WELCOME10", value=Decimal("10"))

        response = auth(customer).post(
            VALIDATE_URL, {"code": "WELCOME10", "subtotal": "70000.00"}, format="json"
        )

        assert response.status_code == 200
        assert response.data["discount_amount"] == "7000.00"
        assert response.data["total_after_discount"] == "63000.00"
        assert PromoCode.objects.get(code="WELCOME10").used_count == 0

    def test_the_code_is_case_insensitive(self, auth, customer):
        PromoCodeFactory(code="WELCOME10", value=Decimal("10"))

        response = auth(customer).post(
            VALIDATE_URL, {"code": "welcome10", "subtotal": "10000.00"}, format="json"
        )

        assert response.status_code == 200

    def test_an_unknown_code_is_rejected(self, auth, customer):
        response = auth(customer).post(
            VALIDATE_URL, {"code": "NOPE", "subtotal": "10000.00"}, format="json"
        )

        assert_error(response, 400, ErrorCode.PROMO_INVALID)

    def test_a_disabled_code_is_indistinguishable_from_an_unknown_one(self, auth, customer):
        """Otherwise the endpoint becomes an oracle for enumerating real codes."""
        PromoCodeFactory(code="DISABLED", is_active=False)
        client = auth(customer)

        disabled = client.post(
            VALIDATE_URL, {"code": "DISABLED", "subtotal": "10000.00"}, format="json"
        )
        unknown = client.post(
            VALIDATE_URL, {"code": "NEVEREXISTED", "subtotal": "10000.00"}, format="json"
        )

        assert disabled.data["error"]["code"] == unknown.data["error"]["code"]
        assert disabled.data["error"]["message"] == unknown.data["error"]["message"]

    def test_an_expired_code_is_rejected(self, auth, customer):
        PromoCodeFactory(
            code="EXPIRED",
            valid_from=timezone.now() - timedelta(days=10),
            valid_until=timezone.now() - timedelta(days=1),
        )

        response = auth(customer).post(
            VALIDATE_URL, {"code": "EXPIRED", "subtotal": "10000.00"}, format="json"
        )

        assert_error(response, 400, ErrorCode.PROMO_EXPIRED)

    def test_a_future_code_is_rejected(self, auth, customer):
        PromoCodeFactory(code="SOON", valid_from=timezone.now() + timedelta(days=1))

        response = auth(customer).post(
            VALIDATE_URL, {"code": "SOON", "subtotal": "10000.00"}, format="json"
        )

        assert_error(response, 400, ErrorCode.PROMO_EXPIRED)

    def test_the_minimum_order_amount_is_enforced(self, auth, customer):
        PromoCodeFactory(code="BIGSPEND", min_order_amount=Decimal("100000.00"))

        response = auth(customer).post(
            VALIDATE_URL, {"code": "BIGSPEND", "subtotal": "10000.00"}, format="json"
        )

        assert_error(response, 400, ErrorCode.PROMO_NOT_ELIGIBLE)
        assert response.data["error"]["details"]["min_order_amount"] == "100000.00"

    def test_an_exhausted_code_is_rejected(self, auth, customer):
        promo = PromoCodeFactory(code="SOLDOUT", usage_limit=1)
        PromoCode.objects.filter(pk=promo.pk).update(used_count=1)

        response = auth(customer).post(
            VALIDATE_URL, {"code": "SOLDOUT", "subtotal": "10000.00"}, format="json"
        )

        assert_error(response, 400, ErrorCode.PROMO_EXHAUSTED)

    def test_requires_authentication(self, api):
        """Per-user limits are meaningless without an identity."""
        assert_error(api.post(VALIDATE_URL, {"code": "X", "subtotal": "1.00"}, format="json"), 401)

    def test_is_rate_limited(self, auth, customer, throttle_rates):
        """Guessing codes must be slow."""
        throttle_rates(promo="3/hour")
        client = auth(customer)
        body = {"code": "GUESS", "subtotal": "10000.00"}

        statuses = [client.post(VALIDATE_URL, body, format="json").status_code for _ in range(5)]

        assert 429 in statuses


class TestPromoAtCheckout:
    def test_a_valid_code_reduces_the_total(self, auth, customer, menu_item):
        PromoCodeFactory(code="SAVE10", value=Decimal("10"))

        response = auth(customer).post(
            ORDERS_URL, checkout_payload(menu_item, promo_code="SAVE10"), format="json"
        )

        assert response.status_code == 201
        assert response.data["subtotal_amount"] == "70000.00"
        assert response.data["discount_amount"] == "7000.00"
        assert response.data["total_price"] == "63000.00"
        assert response.data["promo_code"] == "SAVE10"

    def test_checkout_consumes_one_redemption(self, auth, customer, menu_item):
        promo = PromoCodeFactory(code="SAVE10", value=Decimal("10"))

        auth(customer).post(
            ORDERS_URL, checkout_payload(menu_item, promo_code="SAVE10"), format="json"
        )

        promo.refresh_from_db()
        assert promo.used_count == 1
        assert PromoRedemption.objects.filter(promo_code=promo, user=customer).count() == 1

    def test_the_per_user_limit_is_enforced(self, auth, customer, menu_item):
        PromoCodeFactory(code="ONEEACH", value=Decimal("10"), per_user_limit=1)
        client = auth(customer)

        first = client.post(
            ORDERS_URL, checkout_payload(menu_item, quantity=1, promo_code="ONEEACH"), format="json"
        )
        second = client.post(
            ORDERS_URL, checkout_payload(menu_item, quantity=1, promo_code="ONEEACH"), format="json"
        )

        assert first.status_code == 201
        assert_error(second, 400, ErrorCode.PROMO_EXHAUSTED)

    def test_another_customer_can_still_use_it(self, auth, customer, other_customer, menu_item):
        PromoCodeFactory(code="ONEEACH", value=Decimal("10"), per_user_limit=1)

        auth(customer).post(
            ORDERS_URL, checkout_payload(menu_item, quantity=1, promo_code="ONEEACH"), format="json"
        )
        response = auth(other_customer).post(
            ORDERS_URL, checkout_payload(menu_item, quantity=1, promo_code="ONEEACH"), format="json"
        )

        assert response.status_code == 201

    def test_an_invalid_code_blocks_the_whole_checkout(self, auth, customer, menu_item):
        """Fail loudly: silently dropping the discount would overcharge."""
        response = auth(customer).post(
            ORDERS_URL, checkout_payload(menu_item, promo_code="NOPE"), format="json"
        )

        assert_error(response, 400, ErrorCode.PROMO_INVALID)
        menu_item.refresh_from_db()
        assert menu_item.stock == 10, "a failed checkout must not reserve stock"

    def test_a_blank_code_is_simply_ignored(self, auth, customer, menu_item):
        response = auth(customer).post(
            ORDERS_URL, checkout_payload(menu_item, promo_code=""), format="json"
        )

        assert response.status_code == 201
        assert response.data["discount_amount"] == "0.00"


class TestPromoConstraints:
    def test_used_count_cannot_exceed_the_usage_limit(self, db):
        promo = PromoCodeFactory(usage_limit=2)

        with (
            pytest.raises(IntegrityError, match="promo_used_count_within_limit"),
            transaction.atomic(),
        ):
            PromoCode.objects.filter(pk=promo.pk).update(used_count=3)

    def test_a_percentage_above_100_is_rejected(self, db):
        with pytest.raises(IntegrityError, match="promo_percent_at_most_100"), transaction.atomic():
            PromoCodeFactory(discount_type=PromoCode.DiscountType.PERCENT, value=Decimal("150"))

    def test_the_validity_window_must_be_ordered(self, db):
        now = timezone.now()

        with (
            pytest.raises(IntegrityError, match="promo_valid_window_ordered"),
            transaction.atomic(),
        ):
            PromoCodeFactory(valid_from=now, valid_until=now - timedelta(days=1))

    def test_one_promo_per_order(self, db, order, customer):
        promo = PromoCodeFactory(code="DOUBLE")
        PromoRedemption.objects.create(
            promo_code=promo, user=customer, order=order, discount_amount=Decimal("1.00")
        )

        with pytest.raises(IntegrityError), transaction.atomic():
            PromoRedemption.objects.create(
                promo_code=promo,
                user=customer,
                order=order,
                discount_amount=Decimal("1.00"),
            )

    def test_the_code_is_stored_upper_cased(self, db):
        assert PromoCodeFactory(code=" welcome10 ").code == "WELCOME10"


class TestDiscountIntegrity:
    def test_the_order_total_identity_is_enforced_by_the_database(self, order):
        """total = subtotal - discount + delivery_fee, checked in Postgres."""
        from orders.models import Order

        with (
            pytest.raises(IntegrityError, match="order_total_matches_components"),
            transaction.atomic(),
        ):
            Order.objects.filter(pk=order.pk).update(total_price=Decimal("1.00"))

    def test_the_discount_cannot_exceed_the_subtotal(self, order):
        from orders.models import Order

        with (
            pytest.raises(IntegrityError, match="order_discount_not_above_subtotal"),
            transaction.atomic(),
        ):
            Order.objects.filter(pk=order.pk).update(
                discount_amount=Decimal("999999.00"), total_price=Decimal("0.00")
            )


class TestMoneyRepresentation:
    """Money must be a JSON string everywhere.

    A float cannot represent 0.1 exactly, so any amount that crosses the wire as
    a JSON number can come back a cent off. One endpoint breaking the convention
    is worse than none doing it, because the client stops checking.
    """

    def test_promo_preview_returns_strings(self, auth, customer):
        PromoCodeFactory(code="WELCOME10", value=Decimal("10"))

        response = auth(customer).post(
            VALIDATE_URL, {"code": "WELCOME10", "subtotal": "80000.00"}, format="json"
        )

        payload = response.json()
        assert payload["discount_amount"] == "8000.00"
        assert payload["subtotal"] == "80000.00"
        assert payload["total_after_discount"] == "72000.00"

    def test_order_amounts_are_strings(self, auth, customer, menu_item):
        response = auth(customer).post(ORDERS_URL, checkout_payload(menu_item), format="json")

        payload = response.json()
        for field in ["subtotal_amount", "discount_amount", "delivery_fee", "total_price"]:
            assert isinstance(payload[field], str), (
                f"{field} must be a string, got {payload[field]!r}"
            )

    def test_menu_prices_are_strings(self, api, menu_item):
        payload = api.get(reverse("v1:menu:menuitem-list")).json()

        assert payload["results"][0]["price"] == "35000.00"
