"""Database-level guarantees.

Serializer validators only protect the API. These constraints also cover the
shell, the admin, data migrations and raw ``.update()`` calls - every other way
a row can be written.
"""

import pytest
from django.db import IntegrityError, transaction

from menu.factories import CategoryFactory, MenuItemFactory
from menu.models import MenuItem

pytestmark = pytest.mark.django_db


class TestMenuItemConstraints:
    def test_price_cannot_be_negative(self, category):
        with (
            pytest.raises(IntegrityError, match="menuitem_price_non_negative"),
            transaction.atomic(),
        ):
            MenuItem.objects.create(category=category, name="Broken", price="-1.00")

    def test_existing_price_cannot_be_updated_to_negative(self, menu_item):
        with (
            pytest.raises(IntegrityError, match="menuitem_price_non_negative"),
            transaction.atomic(),
        ):
            MenuItem.objects.filter(pk=menu_item.pk).update(price="-5.00")

    def test_preparation_time_must_be_positive(self, category):
        with (
            pytest.raises(IntegrityError, match="menuitem_prep_time_positive"),
            transaction.atomic(),
        ):
            MenuItemFactory(category=category, preparation_time=0)

    def test_stock_cannot_go_negative(self, menu_item):
        with pytest.raises(IntegrityError), transaction.atomic():
            MenuItem.objects.filter(pk=menu_item.pk).update(stock=-1)

    def test_name_is_unique_within_a_category(self, category):
        MenuItemFactory(category=category, name="Cheeseburger")

        with (
            pytest.raises(IntegrityError, match="unique_item_name_per_category"),
            transaction.atomic(),
        ):
            MenuItemFactory(category=category, name="Cheeseburger")

    def test_the_same_name_is_allowed_in_another_category(self, category):
        MenuItemFactory(category=category, name="Cheeseburger")
        other = CategoryFactory(name="Specials")

        assert MenuItemFactory(category=other, name="Cheeseburger").pk


class TestMoneyPrecision:
    def test_price_is_stored_as_exact_decimal(self, category):
        """Decimal, not float: 0.1 + 0.2 must be 0.30 to the cent."""
        from decimal import Decimal

        item = MenuItemFactory(category=category, price=Decimal("0.10"))
        other = MenuItemFactory(category=category, price=Decimal("0.20"))
        item.refresh_from_db()
        other.refresh_from_db()

        assert item.price + other.price == Decimal("0.30")
        assert isinstance(item.price, Decimal)
