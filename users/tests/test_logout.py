import pytest
from django.urls import reverse
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import RefreshToken

pytestmark = pytest.mark.django_db


class TestLogout:
    url = reverse("users:logout")

    def test_blacklists_the_refresh_token(self, auth, customer):
        refresh = RefreshToken.for_user(customer)

        response = auth(customer).post(self.url, {"refresh": str(refresh)}, format="json")

        assert response.status_code == 205
        assert BlacklistedToken.objects.filter(token__jti=refresh["jti"]).exists()

    def test_blacklisted_token_cannot_be_refreshed(self, auth, customer):
        refresh = RefreshToken.for_user(customer)
        client = auth(customer)
        client.post(self.url, {"refresh": str(refresh)}, format="json")

        response = client.post(
            reverse("users:token-refresh"), {"refresh": str(refresh)}, format="json"
        )

        assert response.status_code == 401

    def test_requires_a_refresh_token(self, auth, customer):
        assert auth(customer).post(self.url, {}, format="json").status_code == 400
