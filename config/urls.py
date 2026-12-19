from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    # Every endpoint lives under an explicit version prefix. Nothing is served
    # from an unversioned path, so no client can accidentally depend on one.
    path("api/v1/", include("config.api.v1", namespace="v1")),
]

if getattr(settings, "EXPOSE_API_DOCS", True):
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path(
            "api/docs/",
            SpectacularSwaggerView.as_view(url_name="schema"),
            name="swagger-ui",
        ),
        path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    ]

if settings.DEBUG:
    # In production nginx serves these directly from the shared volume.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
