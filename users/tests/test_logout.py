import pytest
from django.urls import reverse
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import RefreshToken

from core.exceptions import ErrorCode
from core.testing import assert_error

pytestmark = pytest.mark.django_db


class TestLogout:
    url = reverse("v1:users:logout")

    def test_blacklists_the_refresh_token(self, auth, customer):
        refresh = RefreshToken.for_user(customer)

        response = auth(customer).post(self.url, {"refresh": str(refresh)}, format="json")

        assert response.status_code == 204
        assert BlacklistedToken.objects.filter(token__jti=refresh["jti"]).exists()

    def test_blacklisted_token_cannot_be_refreshed(self, auth, customer):
        refresh = RefreshToken.for_user(customer)
        client = auth(customer)
        client.post(self.url, {"refresh": str(refresh)}, format="json")

        response = client.post(
            reverse("v1:users:token-refresh"), {"refresh": str(refresh)}, format="json"
        )

        assert_error(response, 401)

    def test_requires_a_refresh_token(self, auth, customer):
        assert_error(
            auth(customer).post(self.url, {}, format="json"), 400, ErrorCode.VALIDATION_ERROR
        )

    def test_cannot_revoke_someone_elses_token(self, auth, customer, other_customer):
        """A refresh token is a credential: only its owner may revoke it.

        Otherwise anyone holding a leaked token could force-log-out that account.
        """
        victim_token = RefreshToken.for_user(other_customer)

        response = auth(customer).post(self.url, {"refresh": str(victim_token)}, format="json")

        assert_error(response, 400)
        assert not BlacklistedToken.objects.filter(token__jti=victim_token["jti"]).exists()
