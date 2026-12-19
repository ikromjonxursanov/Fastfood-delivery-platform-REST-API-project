"""Shared pytest fixtures.

Object construction lives in ``<app>/factories.py`` (factory_boy); this module
only wires those factories into fixtures and handles cross-cutting test state.
"""

import pytest
from django.core.cache import cache
from rest_framework.settings import api_settings
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from menu.factories import CategoryFactory, MenuItemFactory
from users.factories import UserFactory
from users.models import Profile


@pytest.fixture(autouse=True)
def reset_cache():
    """Throttle counters and cached menu payloads must not leak between tests."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def throttle_rates(monkeypatch):
    """Override throttle rates for a single test.

    ``settings.REST_FRAMEWORK`` cannot be used: DRF snapshots
    ``SimpleRateThrottle.THROTTLE_RATES`` as a class attribute at import time, so
    a settings override is read too late to have any effect.
    """

    def _set(**rates):
        monkeypatch.setattr(
            SimpleRateThrottle,
            "THROTTLE_RATES",
            {**api_settings.DEFAULT_THROTTLE_RATES, **rates},
        )

    return _set


# ------------------------------------------------------------------------ clients


@pytest.fixture
def api():
    """An unauthenticated client. It stays anonymous for the whole test."""
    return APIClient()


@pytest.fixture
def auth():
    """Return a *new* client authenticated as ``user``.

    Deliberately not the shared ``api`` client: mutating one client in place
    makes ``api`` silently inherit the last authentication, which quietly turns
    "anonymous cannot see this" assertions into tautologies.
    """

    def _auth(user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    return _auth


@pytest.fixture
def jwt_client():
    """A client authenticated with a real JWT rather than ``force_authenticate``.

    Needed wherever the token itself is under test (claims, rotation, blacklist);
    ``force_authenticate`` bypasses the authentication class entirely.
    """

    def _client(user):
        from rest_framework_simplejwt.tokens import RefreshToken

        client = APIClient()
        access = RefreshToken.for_user(user).access_token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        return client

    return _client


# -------------------------------------------------------------------------- users


@pytest.fixture
def customer(db):
    return UserFactory(username="customer")


@pytest.fixture
def other_customer(db):
    """A second customer, used to prove cross-account access is impossible."""
    return UserFactory(username="intruder")


@pytest.fixture
def courier(db):
    return UserFactory(username="courier", role=Profile.Role.COURIER)


@pytest.fixture
def other_courier(db):
    return UserFactory(username="courier2", role=Profile.Role.COURIER)


@pytest.fixture
def manager(db):
    return UserFactory(username="manager", role=Profile.Role.MANAGER)


@pytest.fixture
def admin(db):
    return UserFactory(username="owner", role=Profile.Role.ADMIN)


# --------------------------------------------------------------------------- menu


@pytest.fixture
def category(db):
    return CategoryFactory(name="Burgers", description="Beef and chicken burgers")


@pytest.fixture
def menu_item(category):
    return MenuItemFactory(
        category=category,
        name="Cheeseburger",
        price="35000.00",
        stock=10,
        preparation_time=10,
    )
