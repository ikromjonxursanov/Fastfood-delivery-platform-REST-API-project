"""Infrastructure endpoints."""

import time

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import HealthSerializer


def _probe(fn):
    """Run a dependency check and report latency instead of just a boolean.

    Latency matters: a database that answers in 3 seconds is "up" but the
    service is not healthy, and a load balancer needs to see that difference.
    """
    started = time.monotonic()
    try:
        fn()
    except Exception as exc:
        return {
            "status": "error",
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
            "error": f"{type(exc).__name__}: {exc}",
        }
    return {"status": "ok", "latency_ms": round((time.monotonic() - started) * 1000, 2)}


def _check_database():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()


def _check_cache():
    key = "core:health:probe"
    cache.set(key, "1", 10)
    # django-redis runs with IGNORE_EXCEPTIONS, so a dead Redis returns None
    # rather than raising - the read-back is what actually detects the outage.
    if cache.get(key) != "1":
        raise RuntimeError("cache round-trip failed")


@extend_schema(
    tags=["health"],
    summary="Liveness and readiness probe",
    description=(
        "Verifies database and cache connectivity. Returns `200` when every "
        "component answers and `503` when any of them does not, so it can be wired "
        "directly into a container healthcheck or load balancer probe."
    ),
    responses={200: HealthSerializer, 503: HealthSerializer},
    auth=[],
)
class HealthView(APIView):
    """Public, unauthenticated, unthrottled - probes run far more often than users."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        components = {
            "database": _probe(_check_database),
            "cache": _probe(_check_cache),
        }
        healthy = all(component["status"] == "ok" for component in components.values())
        return Response(
            {
                "status": "ok" if healthy else "degraded",
                "version": settings.SPECTACULAR_SETTINGS["VERSION"],
                "components": components,
            },
            status=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        )
