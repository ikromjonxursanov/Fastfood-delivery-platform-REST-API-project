"""Menu caching: it must speed reads up without ever serving stale data."""

import pytest
from django.urls import reverse

from menu import cache as menu_cache
from menu.factories import MenuItemFactory

pytestmark = pytest.mark.django_db

ITEMS_URL = reverse("v1:menu:menuitem-list")


class TestCacheBehaviour:
    def test_first_read_misses_and_second_hits(self, api, menu_item):
        assert api.get(ITEMS_URL)["X-Cache"] == "MISS"
        assert api.get(ITEMS_URL)["X-Cache"] == "HIT"

    def test_a_cache_hit_costs_no_queries(self, api, menu_item, django_assert_num_queries):
        api.get(ITEMS_URL)

        with django_assert_num_queries(0):
            response = api.get(ITEMS_URL)

        assert response["X-Cache"] == "HIT"
        assert response.data["count"] == 1

    def test_different_filters_are_cached_separately(self, api, category):
        MenuItemFactory(category=category, name="Cola", price="10000.00")
        MenuItemFactory(category=category, name="Burger", price="35000.00")

        assert api.get(ITEMS_URL, {"price_max": "20000"}).data["count"] == 1
        # A different query string must not be answered from the first entry.
        assert api.get(ITEMS_URL).data["count"] == 2

    def test_admin_reads_bypass_the_cache(self, auth, admin, menu_item):
        """Staff must always see their own writes immediately."""
        client = auth(admin)

        assert client.get(ITEMS_URL).get("X-Cache") is None

    def test_a_write_invalidates_the_cache(
        self, api, auth, admin, category, menu_item, django_capture_on_commit_callbacks
    ):
        assert api.get(ITEMS_URL).data["count"] == 1

        # Invalidation runs in transaction.on_commit, which never fires inside
        # the test's enclosing transaction - capture and run it explicitly.
        with django_capture_on_commit_callbacks(execute=True):
            response = auth(admin).post(
                ITEMS_URL,
                {"category": category.pk, "name": "Pizza", "price": "50000.00", "stock": 3},
                format="json",
            )
        assert response.status_code == 201

        refreshed = api.get(ITEMS_URL)
        assert refreshed["X-Cache"] == "MISS"
        assert refreshed.data["count"] == 2

    def test_archiving_invalidates_the_cache(
        self, api, auth, admin, menu_item, django_capture_on_commit_callbacks
    ):
        assert api.get(ITEMS_URL).data["count"] == 1

        with django_capture_on_commit_callbacks(execute=True):
            auth(admin).delete(reverse("v1:menu:menuitem-detail", args=[menu_item.pk]))

        assert api.get(ITEMS_URL).data["count"] == 0


class TestCacheVersioning:
    def test_invalidation_bumps_the_version(self):
        first = menu_cache.get_version()

        assert menu_cache.invalidate() == first + 1

    def test_the_key_changes_with_the_version(self, rf):
        request = rf.get(ITEMS_URL, {"price_max": "1000"})
        before = menu_cache.build_key("items", request)

        menu_cache.invalidate()

        assert menu_cache.build_key("items", request) != before

    def test_keys_differ_per_query_string(self, rf):
        """Otherwise one filter's result would be served for another's."""
        a = menu_cache.build_key("items", rf.get(ITEMS_URL, {"price_max": "1000"}))
        b = menu_cache.build_key("items", rf.get(ITEMS_URL, {"price_max": "2000"}))

        assert a != b


class TestCacheResilience:
    def test_a_dead_cache_still_serves_correct_data(self, api, menu_item, monkeypatch):
        """Redis is an optimisation. Losing it must cost latency, not correctness."""
        monkeypatch.setattr("menu.cache.cache.get", lambda *a, **kw: None)
        monkeypatch.setattr("menu.cache.cache.set", lambda *a, **kw: None)

        response = api.get(ITEMS_URL)

        assert response.status_code == 200
        assert response.data["count"] == 1
        assert response["X-Cache"] == "MISS"
