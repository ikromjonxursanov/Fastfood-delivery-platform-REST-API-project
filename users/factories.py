"""Test object factories.

They live in the app rather than under ``tests/`` so that any app's tests can
build a user without importing across test packages.
"""

import factory
from django.contrib.auth import get_user_model

from .models import Profile

User = get_user_model()

TEST_PASSWORD = "StrongPass123!"


class UserFactory(factory.django.DjangoModelFactory):
    """Create a user with a hashed password and the requested role.

    The profile row itself is created by the ``post_save`` signal, so the
    factory updates that row instead of creating a competing one.
    """

    class Meta:
        model = User

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda obj: f"{obj.username}@example.com")
    first_name = "Test"
    last_name = "User"

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        role = kwargs.pop("role", Profile.Role.CUSTOMER)
        password = kwargs.pop("password", TEST_PASSWORD)
        # create_user() hashes the password; objects.create() would store it raw.
        user = model_class.objects.create_user(*args, password=password, **kwargs)
        Profile.objects.filter(user=user).update(role=role)
        user.profile.refresh_from_db()
        return user


class CustomerFactory(UserFactory):
    username = factory.Sequence(lambda n: f"customer{n}")


class CourierFactory(UserFactory):
    username = factory.Sequence(lambda n: f"courier{n}")

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        kwargs.setdefault("role", Profile.Role.COURIER)
        return super()._create(model_class, *args, **kwargs)


class ManagerFactory(UserFactory):
    username = factory.Sequence(lambda n: f"manager{n}")

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        kwargs.setdefault("role", Profile.Role.MANAGER)
        return super()._create(model_class, *args, **kwargs)


class AdminFactory(UserFactory):
    username = factory.Sequence(lambda n: f"admin{n}")

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        kwargs.setdefault("role", Profile.Role.ADMIN)
        return super()._create(model_class, *args, **kwargs)
