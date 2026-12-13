import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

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
    url = reverse("users:register")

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

    def test_rejects_mismatched_passwords(self, api):
        response = api.post(
            self.url, register_payload(password2="DifferentPass123!"), format="json"
        )

        assert response.status_code == 400
        assert "password2" in response.data

    def test_rejects_weak_password(self, api):
        payload = register_payload(password="12345", password2="12345")

        response = api.post(self.url, payload, format="json")

        assert response.status_code == 400
        assert "password" in response.data

    def test_rejects_duplicate_username(self, api, customer):
        response = api.post(self.url, register_payload(username="customer"), format="json")

        assert response.status_code == 400
        assert "username" in response.data

    def test_rejects_invalid_phone_number(self, api):
        response = api.post(self.url, register_payload(phone_number="901234567"), format="json")

        assert response.status_code == 400
        assert "phone_number" in response.data


class TestLogin:
    def test_token_contains_username_and_role(self, api, waiter):
        from rest_framework_simplejwt.tokens import AccessToken

        response = api.post(
            reverse("users:login"),
            {"username": "waiter", "password": "StrongPass123!"},
            format="json",
        )

        assert response.status_code == 200
        token = AccessToken(response.data["access"])
        assert token["username"] == "waiter"
        assert token["role"] == Profile.Role.WAITER

    def test_wrong_password_is_rejected(self, api, customer):
        response = api.post(
            reverse("users:login"),
            {"username": "customer", "password": "wrong"},
            format="json",
        )

        assert response.status_code == 401


class TestProfile:
    url = reverse("users:me")

    def test_anonymous_user_cannot_read_profile(self, api):
        assert api.get(self.url).status_code == 401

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

    def test_cannot_promote_itself_to_admin(self, auth, customer):
        """The role is read-only, so privilege escalation via PATCH is impossible."""
        response = auth(customer).patch(self.url, {"role": Profile.Role.ADMIN}, format="json")

        assert response.status_code == 200
        customer.profile.refresh_from_db()
        assert customer.profile.role == Profile.Role.CUSTOMER


class TestProfileSignal:
    def test_profile_is_created_for_every_user(self):
        user = User.objects.create_user(username="auto", password="StrongPass123!")

        assert Profile.objects.filter(user=user).exists()

    def test_superuser_gets_the_admin_role(self):
        superuser = User.objects.create_superuser(
            username="root", email="root@example.com", password="StrongPass123!"
        )

        assert superuser.profile.role == Profile.Role.ADMIN
