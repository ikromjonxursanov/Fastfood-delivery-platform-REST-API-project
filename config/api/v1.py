"""URL map for API version 1.

Keeping the version namespace in its own module means introducing ``v2`` is an
additive change: a new module plus one line in ``config/urls.py``, with ``v1``
left byte-for-byte untouched for existing mobile clients that cannot be forced
to upgrade.
"""

from django.urls import include, path

app_name = "v1"

urlpatterns = [
    path("", include("core.urls")),
    path("auth/", include("users.urls")),
    path("menu/", include("menu.urls")),
    path("orders/", include("orders.urls")),
]
