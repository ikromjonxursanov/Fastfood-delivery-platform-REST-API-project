from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from menu.models import Category, MenuItem
from users.models import Profile

User = get_user_model()


def make_user(username, role=Profile.Role.CUSTOMER, **kwargs):
    user = User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="StrongPass123!",
        **kwargs,
    )
    # The profile is created by a signal; here we only set the role under test.
    Profile.objects.filter(user=user).update(role=role)
    user.profile.refresh_from_db()
    return user


@pytest.fixture(autouse=True)
def reset_throttles():
    """Throttle counters are stored per IP, so clear them between tests."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def customer(db):
    return make_user("customer")


@pytest.fixture
def other_customer(db):
    return make_user("intruder")


@pytest.fixture
def waiter(db):
    return make_user("waiter", role=Profile.Role.WAITER)


@pytest.fixture
def admin(db):
    return make_user("manager", role=Profile.Role.ADMIN)


@pytest.fixture
def auth(api):
    """Authenticate the shared API client as the given user."""

    def _auth(user):
        api.force_authenticate(user=user)
        return api

    return _auth


@pytest.fixture
def category(db):
    return Category.objects.create(name="Burgers", description="Beef and chicken burgers")


@pytest.fixture
def menu_item(category):
    return MenuItem.objects.create(
        category=category,
        name="Cheeseburger",
        price=Decimal("35000.00"),
        stock=10,
        preparation_time=10,
    )
