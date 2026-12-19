import pytest
from django.urls import reverse

from core.exceptions import ErrorCode
from core.testing import assert_error
from menu.factories import CategoryFactory, MenuItemFactory, TagFactory
from menu.models import Category, MenuItem

pytestmark = pytest.mark.django_db

ITEMS_URL = reverse("v1:menu:menuitem-list")
CATEGORIES_URL = reverse("v1:menu:category-list")


class TestMenuPermissions:
    """The menu is a public catalogue that only admins may edit."""

    @staticmethod
    def payload(category):
        return {"category": category.pk, "name": "Pizza", "price": "50000.00", "stock": 5}

    def test_anonymous_user_can_browse_the_menu(self, api, menu_item):
        response = api.get(ITEMS_URL)

        assert response.status_code == 200
        assert response.data["count"] == 1

    def test_customer_cannot_create_a_menu_item(self, auth, customer, category):
        response = auth(customer).post(ITEMS_URL, self.payload(category), format="json")

        assert_error(response, 403, ErrorCode.PERMISSION_DENIED)
        assert not MenuItem.objects.filter(name="Pizza").exists()

    def test_manager_cannot_create_a_menu_item(self, auth, manager, category):
        """Managers run the kitchen; the catalogue is the owner's responsibility."""
        assert_error(auth(manager).post(ITEMS_URL, self.payload(category), format="json"), 403)

    def test_courier_cannot_create_a_menu_item(self, auth, courier, category):
        assert_error(auth(courier).post(ITEMS_URL, self.payload(category), format="json"), 403)

    def test_admin_can_create_a_menu_item(self, auth, admin, category):
        response = auth(admin).post(ITEMS_URL, self.payload(category), format="json")

        assert response.status_code == 201
        assert MenuItem.objects.filter(name="Pizza").exists()

    def test_admin_can_update_a_menu_item(self, auth, admin, menu_item):
        url = reverse("v1:menu:menuitem-detail", args=[menu_item.pk])

        response = auth(admin).patch(url, {"price": "40000.00"}, format="json")

        assert response.status_code == 200
        menu_item.refresh_from_db()
        assert str(menu_item.price) == "40000.00"

    def test_customer_cannot_delete_a_menu_item(self, auth, customer, menu_item):
        url = reverse("v1:menu:menuitem-detail", args=[menu_item.pk])

        assert_error(auth(customer).delete(url), 403)

    def test_rejects_an_item_in_an_inactive_category(self, auth, admin):
        inactive = CategoryFactory(name="Retired", is_active=False)

        response = auth(admin).post(ITEMS_URL, self.payload(inactive), format="json")

        assert_error(response, 400)


class TestSoftDelete:
    """Dishes are archived, never hard-deleted: order history references them."""

    def test_delete_archives_instead_of_removing(self, auth, admin, menu_item):
        url = reverse("v1:menu:menuitem-detail", args=[menu_item.pk])

        assert auth(admin).delete(url).status_code == 204

        menu_item.refresh_from_db()
        assert menu_item.is_archived is True
        assert menu_item.is_available is False

    def test_archived_dishes_disappear_from_the_public_menu(self, api, auth, admin, menu_item):
        auth(admin).delete(reverse("v1:menu:menuitem-detail", args=[menu_item.pk]))

        assert api.get(ITEMS_URL).data["count"] == 0

    def test_admins_still_see_archived_dishes(self, auth, admin, menu_item):
        client = auth(admin)
        client.delete(reverse("v1:menu:menuitem-detail", args=[menu_item.pk]))

        assert client.get(ITEMS_URL).data["count"] == 1

    def test_archiving_a_category_archives_its_dishes(self, auth, admin, menu_item, category):
        auth(admin).delete(reverse("v1:menu:category-detail", args=[category.slug]))

        menu_item.refresh_from_db()
        category.refresh_from_db()
        assert category.is_active is False
        assert menu_item.is_archived is True

    def test_dishes_in_an_inactive_category_are_hidden(self, api, menu_item, category):
        Category.objects.filter(pk=category.pk).update(is_active=False)

        assert api.get(ITEMS_URL).data["count"] == 0


class TestMenuFiltering:
    @pytest.fixture(autouse=True)
    def menu(self, category):
        drinks = CategoryFactory(name="Drinks")
        spicy = TagFactory(name="spicy")
        vegan = TagFactory(name="vegan")
        MenuItemFactory(
            category=category, name="Cheeseburger", price="35000.00", stock=10, tags=[spicy]
        )
        MenuItemFactory(
            category=category,
            name="Chicken burger",
            price="30000.00",
            stock=0,
            preparation_time=25,
        )
        MenuItemFactory(category=drinks, name="Cola", price="10000.00", stock=50, tags=[vegan])

    def test_search_by_name(self, api):
        assert api.get(ITEMS_URL, {"search": "burger"}).data["count"] == 2

    def test_filter_by_category_slug(self, api):
        response = api.get(ITEMS_URL, {"category_slug": "drinks"})

        assert response.data["count"] == 1
        assert response.data["results"][0]["name"] == "Cola"

    def test_filter_by_price_range(self, api):
        assert api.get(ITEMS_URL, {"price_max": "30000"}).data["count"] == 2
        assert api.get(ITEMS_URL, {"price_min": "30000"}).data["count"] == 2
        assert api.get(ITEMS_URL, {"price_min": "20000", "price_max": "31000"}).data["count"] == 1

    def test_filter_by_tag(self, api):
        assert api.get(ITEMS_URL, {"tags": "spicy"}).data["count"] == 1
        assert api.get(ITEMS_URL, {"tags": "spicy,vegan"}).data["count"] == 2

    def test_filter_by_in_stock(self, api):
        """The sold-out burger must not be offered as orderable."""
        response = api.get(ITEMS_URL, {"in_stock": "true"})

        names = {item["name"] for item in response.data["results"]}
        assert names == {"Cheeseburger", "Cola"}

    def test_filter_by_preparation_time(self, api):
        assert api.get(ITEMS_URL, {"prep_time_max": "15"}).data["count"] == 2

    def test_ordering_by_price(self, api):
        prices = [
            item["price"] for item in api.get(ITEMS_URL, {"ordering": "-price"}).data["results"]
        ]

        assert prices == sorted(prices, reverse=True)

    def test_response_is_paginated(self, api):
        response = api.get(ITEMS_URL)

        assert set(response.data) == {"count", "next", "previous", "results"}

    def test_page_size_is_capped(self, api):
        """A client must not be able to turn a list endpoint into a table scan."""
        response = api.get(ITEMS_URL, {"page_size": "100000"})

        assert len(response.data["results"]) <= 100


class TestCategories:
    def test_item_count_only_counts_orderable_dishes(self, api, category):
        MenuItemFactory(category=category, name="Available", stock=5, is_available=True)
        MenuItemFactory(category=category, name="Disabled", stock=5, is_available=False)
        archived = MenuItemFactory(category=category, name="Archived", stock=5)
        MenuItem.objects.filter(pk=archived.pk).update(is_archived=True)

        response = api.get(CATEGORIES_URL)

        # The count must agree with what /menu/items/ actually returns.
        assert response.data["results"][0]["item_count"] == 1

    def test_inactive_categories_are_hidden_from_customers(self, api, category):
        CategoryFactory(name="Retired", is_active=False)

        names = {row["name"] for row in api.get(CATEGORIES_URL).data["results"]}
        assert names == {"Burgers"}


class TestMenuModels:
    def test_slug_is_generated_from_the_name(self, db):
        assert CategoryFactory(name="Hot Drinks").slug == "hot-drinks"

    def test_item_is_out_of_stock_when_stock_is_zero(self, menu_item):
        menu_item.stock = 0

        assert menu_item.in_stock is False

    def test_item_is_out_of_stock_when_disabled(self, menu_item):
        menu_item.is_available = False

        assert menu_item.in_stock is False

    def test_archived_item_is_never_in_stock(self, menu_item):
        menu_item.is_archived = True

        assert menu_item.in_stock is False
