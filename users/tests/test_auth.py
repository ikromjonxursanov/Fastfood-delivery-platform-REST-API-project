import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from core.exceptions import ErrorCode
from core.testing import assert_error, error_details
from users.factories import TEST_PASSWORD, UserFactory
from users.models import Profile

User = get_user_model()
pytestmark = pytest.mark.django_db


def register_payload(**overrides):
    payload = {
        "username": "newuser",
        "email": "newuser@example.com",
        "password": "StrongPass123!",
        "password2": "StrongPass123!",
        "phone_number": "+998901234567",
        "address": "Tashkent, Chilanzar 9",
    }
    payload.update(overrides)
    return payload


class TestRegistration:
    url = reverse("v1:users:register")

    def test_creates_user_with_customer_profile(self, api):
        response = api.post(self.url, register_payload(), format="json")

        assert response.status_code == 201
        user = User.objects.get(username="newuser")
        assert user.profile.role == Profile.Role.CUSTOMER
        assert user.profile.phone_number == "+998901234567"

    def test_password_is_hashed_and_never_returned(self, api):
        response = api.post(self.url, register_payload(), format="json")

        assert "password" not in str(response.data)
        assert not User.objects.get(username="newuser").password.startswith("StrongPass")

    def test_cannot_self_assign_a_privileged_role(self, api):
        """Role is not a writable field; sending one must be ignored, not honoured."""
        response = api.post(self.url, register_payload(role=Profile.Role.ADMIN), format="json")

        assert response.status_code == 201
        assert User.objects.get(username="newuser").profile.role == Profile.Role.CUSTOMER

    def test_rejects_mismatched_passwords(self, api):
        response = api.post(
            self.url, register_payload(password2="DifferentPass123!"), format="json"
        )

        assert_error(response, 400, ErrorCode.VALIDATION_ERROR)
        assert "password2" in error_details(response)

    def test_rejects_weak_password(self, api):
        response = api.post(
            self.url, register_payload(password="12345", password2="12345"), format="json"
        )

        assert_error(response, 400)
        assert "password" in error_details(response)

    def test_rejects_duplicate_username(self, api, customer):
        response = api.post(self.url, register_payload(username="customer"), format="json")

        assert_error(response, 400)
        assert "username" in error_details(response)

    def test_rejects_duplicate_email_case_insensitively(self, api):
        api.post(self.url, register_payload(), format="json")

        response = api.post(
            self.url,
            register_payload(username="other", email="NEWUSER@example.com"),
            format="json",
        )

        assert_error(response, 400)
        assert "email" in error_details(response)

    def test_rejects_invalid_phone_number(self, api):
        response = api.post(self.url, register_payload(phone_number="901234567"), format="json")

        assert_error(response, 400)
        assert "phone_number" in error_details(response)


class TestLogin:
    url = reverse("v1:users:login")

    def test_returns_a_token_pair(self, api, customer):
        response = api.post(
            self.url, {"username": "customer", "password": TEST_PASSWORD}, format="json"
        )

        assert response.status_code == 200
        assert {"access", "refresh"} <= set(response.data)

    def test_access_token_carries_username_and_role(self, api, manager):
        response = api.post(
            self.url, {"username": "manager", "password": TEST_PASSWORD}, format="json"
        )

        token = AccessToken(response.data["access"])
        assert token["username"] == "manager"
        assert token["role"] == Profile.Role.MANAGER

    def test_wrong_password_is_rejected(self, api, customer):
        response = api.post(self.url, {"username": "customer", "password": "wrong"}, format="json")

        assert_error(response, 401, ErrorCode.AUTHENTICATION_FAILED)

    def test_role_claim_is_not_trusted_for_authorisation(self, api, customer, category):
        """A stale or forged role claim must not grant access.

        The token is minted while the user is a customer; even after the claim
        says otherwise, authorisation re-reads the database.
        """
        token = RefreshToken.for_user(customer).access_token
        token["role"] = Profile.Role.ADMIN
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        response = api.post(
            reverse("v1:menu:menuitem-list"),
            {"category": category.pk, "name": "Hacked", "price": "1.00"},
            format="json",
        )

        assert_error(response, 403, ErrorCode.PERMISSION_DENIED)


class TestTokenRotation:
    def test_refresh_returns_a_new_pair_and_retires_the_old_one(self, api, customer):
        refresh = RefreshToken.for_user(customer)

        first = api.post(
            reverse("v1:users:token-refresh"), {"refresh": str(refresh)}, format="json"
        )
        assert first.status_code == 200
        assert "refresh" in first.data, "rotation must issue a new refresh token"

        # The presented token was blacklisted by the rotation, so replaying a
        # stolen refresh token works at most once.
        replay = api.post(
            reverse("v1:users:token-refresh"), {"refresh": str(refresh)}, format="json"
        )
        assert_error(replay, 401)


class TestProfile:
    url = reverse("v1:users:me")

    def test_anonymous_user_cannot_read_profile(self, api):
        assert_error(api.get(self.url), 401, ErrorCode.NOT_AUTHENTICATED)

    def test_returns_own_profile(self, auth, customer):
        response = auth(customer).get(self.url)

        assert response.status_code == 200
        assert response.data["user"]["username"] == "customer"

    def test_can_update_contact_details(self, auth, customer):
        response = auth(customer).patch(
            self.url, {"address": "Tashkent, Yunusabad 4"}, format="json"
        )

        assert response.status_code == 200
        customer.profile.refresh_from_db()
        assert customer.profile.address == "Tashkent, Yunusabad 4"

    def test_cannot_promote_itself(self, auth, customer):
        response = auth(customer).patch(self.url, {"role": Profile.Role.ADMIN}, format="json")

        assert response.status_code == 200
        customer.profile.refresh_from_db()
        assert customer.profile.role == Profile.Role.CUSTOMER

    def test_service_layer_also_refuses_a_role_change(self, customer):
        """Defence in depth: not only the serializer rejects it."""
        from users import services

        with pytest.raises(ValueError, match="role"):
            services.update_profile(profile=customer.profile, role=Profile.Role.ADMIN)

    def test_there_is_no_endpoint_for_another_users_profile(self, auth, customer, other_customer):
        """/me/ is scoped to request.user, so it has no id to tamper with."""
        response = auth(customer).get(self.url)

        assert response.data["user"]["id"] == customer.id


class TestProfileSignal:
    def test_profile_is_created_for_every_user(self, db):
        user = User.objects.create_user(username="auto", password=TEST_PASSWORD)

        assert Profile.objects.filter(user=user).exists()

    def test_superuser_gets_the_admin_role(self, db):
        superuser = User.objects.create_superuser(
            username="root", email="root@example.com", password=TEST_PASSWORD
        )

        assert superuser.profile.role == Profile.Role.ADMIN

    def test_factory_applies_the_requested_role(self, db):
        assert UserFactory(role=Profile.Role.COURIER).profile.role == Profile.Role.COURIER
