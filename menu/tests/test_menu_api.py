import pytest
from django.urls import reverse

from menu.models import Category, MenuItem

pytestmark = pytest.mark.django_db

ITEMS_URL = reverse("menu:menuitem-list")
CATEGORIES_URL = reverse("menu:category-list")


class TestMenuPermissions:
    """The menu is a public catalogue that only admins may edit."""

    def test_anonymous_user_can_browse_the_menu(self, api, menu_item):
        response = api.get(ITEMS_URL)

        assert response.status_code == 200
        assert response.data["count"] == 1

    def test_customer_cannot_create_a_menu_item(self, auth, customer, category):
        payload = {"category": category.pk, "name": "Pizza", "price": "50000.00", "stock": 5}

        response = auth(customer).post(ITEMS_URL, payload, format="json")

        assert response.status_code == 403
        assert not MenuItem.objects.filter(name="Pizza").exists()

    def test_waiter_cannot_create_a_menu_item(self, auth, waiter, category):
        payload = {"category": category.pk, "name": "Pizza", "price": "50000.00", "stock": 5}

        response = auth(waiter).post(ITEMS_URL, payload, format="json")

        assert response.status_code == 403

    def test_admin_can_create_a_menu_item(self, auth, admin, category):
        payload = {"category": category.pk, "name": "Pizza", "price": "50000.00", "stock": 5}

        response = auth(admin).post(ITEMS_URL, payload, format="json")

        assert response.status_code == 201
        assert MenuItem.objects.filter(name="Pizza").exists()

    def test_customer_cannot_delete_a_menu_item(self, auth, customer, menu_item):
        url = reverse("menu:menuitem-detail", args=[menu_item.pk])

        assert auth(customer).delete(url).status_code == 403

    def test_admin_can_update_a_menu_item(self, auth, admin, menu_item):
        url = reverse("menu:menuitem-detail", args=[menu_item.pk])

        response = auth(admin).patch(url, {"price": "40000.00"}, format="json")

        assert response.status_code == 200
        menu_item.refresh_from_db()
        assert str(menu_item.price) == "40000.00"


class TestMenuFiltering:
    @pytest.fixture(autouse=True)
    def menu(self, category):
        drinks = Category.objects.create(name="Drinks")
        MenuItem.objects.create(category=category, name="Cheeseburger", price=35000, stock=10)
        MenuItem.objects.create(category=category, name="Chicken burger", price=30000, stock=0)
        MenuItem.objects.create(category=drinks, name="Cola", price=10000, stock=50)

    def test_search_by_name(self, api):
        response = api.get(ITEMS_URL, {"search": "burger"})

        assert response.data["count"] == 2

    def test_filter_by_category_slug(self, api):
        response = api.get(ITEMS_URL, {"category__slug": "drinks"})

        assert response.data["count"] == 1
        assert response.data["results"][0]["name"] == "Cola"

    def test_filter_by_price_range(self, api):
        response = api.get(ITEMS_URL, {"price__lte": "30000"})

        assert response.data["count"] == 2

    def test_ordering_by_price(self, api):
        response = api.get(ITEMS_URL, {"ordering": "-price"})

        prices = [item["price"] for item in response.data["results"]]
        assert prices == sorted(prices, reverse=True)

    def test_response_is_paginated(self, api):
        response = api.get(ITEMS_URL)

        assert set(response.data) == {"count", "next", "previous", "results"}


class TestMenuModels:
    def test_slug_is_generated_from_the_name(self, db):
        category = Category.objects.create(name="Hot Drinks")

        assert category.slug == "hot-drinks"

    def test_item_is_out_of_stock_when_stock_is_zero(self, menu_item):
        menu_item.stock = 0

        assert menu_item.in_stock is False

    def test_item_is_out_of_stock_when_disabled(self, menu_item):
        menu_item.is_available = False

        assert menu_item.in_stock is False

    def test_category_exposes_its_item_count(self, api, menu_item):
        response = api.get(CATEGORIES_URL)

        assert response.data["results"][0]["item_count"] == 1
