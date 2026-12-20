"""Unit tests for the RBAC helpers.

They are tested directly as well as through the endpoints, because they are the
single decision point every view delegates to.
"""

import pytest
from django.contrib.auth.models import AnonymousUser

from users import permissions, selectors
from users.factories import UserFactory
from users.models import Profile

pytestmark = pytest.mark.django_db


class TestGetRole:
    def test_anonymous_has_no_role(self):
        assert permissions.get_role(AnonymousUser()) is None

    def test_none_has_no_role(self):
        assert permissions.get_role(None) is None

    @pytest.mark.parametrize(
        "role",
        [Profile.Role.CUSTOMER, Profile.Role.COURIER, Profile.Role.MANAGER, Profile.Role.ADMIN],
    )
    def test_the_profile_role_is_returned(self, role):
        assert permissions.get_role(UserFactory(role=role)) == role

    def test_a_superuser_is_always_an_admin(self, django_user_model):
        """So a fresh superuser can manage the API before anyone edits its profile."""
        superuser = django_user_model.objects.create_superuser(
            username="root2", email="root2@example.com", password="x"
        )
        Profile.objects.filter(user=superuser).update(role=Profile.Role.CUSTOMER)

        assert permissions.get_role(superuser) == Profile.Role.ADMIN

    def test_a_user_without_a_profile_degrades_to_customer(self, customer):
        """Fail closed: a missing profile must never imply elevated access."""
        customer.profile.delete()
        customer.refresh_from_db()

        assert permissions.get_role(customer) == Profile.Role.CUSTOMER


class TestRolePredicates:
    def test_staff_means_admin_or_manager(self, admin, manager, courier, customer):
        assert permissions.is_staff_member(admin)
        assert permissions.is_staff_member(manager)
        assert not permissions.is_staff_member(courier)
        assert not permissions.is_staff_member(customer)

    def test_internal_includes_couriers(self, admin, manager, courier, customer):
        assert permissions.is_internal(courier)
        assert permissions.is_internal(manager)
        assert not permissions.is_internal(customer)

    def test_admin_is_narrower_than_staff(self, admin, manager):
        assert permissions.is_admin(admin)
        assert not permissions.is_admin(manager)

    def test_anonymous_is_nothing(self):
        anonymous = AnonymousUser()

        assert not permissions.is_admin(anonymous)
        assert not permissions.is_staff_member(anonymous)
        assert not permissions.is_courier(anonymous)


class TestProfileProperties:
    def test_role_properties(self, admin, manager, courier):
        assert admin.profile.is_admin
        assert manager.profile.is_manager
        assert courier.profile.is_courier
        assert manager.profile.is_staff_member
        assert not courier.profile.is_staff_member

    def test_str_shows_the_role(self, manager):
        assert str(manager.profile) == "manager (Manager)"


class TestSelectors:
    def test_couriers_lists_only_active_couriers(self, courier, customer, manager):
        inactive = UserFactory(username="gone", role=Profile.Role.COURIER, is_active=False)

        usernames = {user.username for user in selectors.couriers()}

        assert usernames == {"courier"}
        assert inactive.username not in usernames

    def test_get_profile_for_joins_the_user_row(self, customer, django_assert_num_queries):
        with django_assert_num_queries(1):
            profile = selectors.get_profile_for(customer)
            assert profile.user.username == "customer"
