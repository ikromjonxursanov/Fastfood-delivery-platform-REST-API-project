import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db

HEALTH_URL = reverse("v1:core:health")


class TestHealthEndpoint:
    def test_is_public(self, api):
        """An orchestrator probe has no credentials - it must still get an answer."""
        response = api.get(HEALTH_URL)

        assert response.status_code == 200
        assert response.data["status"] == "ok"

    def test_reports_every_component(self, api):
        components = api.get(HEALTH_URL).data["components"]

        assert set(components) == {"database", "cache"}
        assert all(component["status"] == "ok" for component in components.values())
        assert all("latency_ms" in component for component in components.values())

    def test_returns_503_when_the_cache_is_unreachable(self, api, monkeypatch):
        """django-redis swallows connection errors, so a failed round-trip is the signal."""
        monkeypatch.setattr("core.views.cache.get", lambda *a, **kw: None)

        response = api.get(HEALTH_URL)

        assert response.status_code == 503
        assert response.data["status"] == "degraded"
        assert response.data["components"]["cache"]["status"] == "error"
        assert response.data["components"]["database"]["status"] == "ok"

    def test_returns_503_when_the_database_is_unreachable(self, api, monkeypatch):
        def explode():
            raise ConnectionError("could not connect to server")

        monkeypatch.setattr("core.views._check_database", explode)

        response = api.get(HEALTH_URL)

        assert response.status_code == 503
        assert response.data["components"]["database"]["status"] == "error"
        assert "ConnectionError" in response.data["components"]["database"]["error"]

    def test_is_not_throttled(self, api):
        """Probes run every few seconds; a rate limit here would cause false alarms."""
        for _ in range(80):
            assert api.get(HEALTH_URL).status_code == 200
