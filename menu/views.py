"""Menu endpoints: a public, cached, heavily filtered catalogue."""

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import viewsets
from rest_framework.response import Response

from core.schema import error_responses
from users.permissions import IsAdminOrReadOnly, is_admin

from . import cache as menu_cache
from . import selectors, services
from .filters import CategoryFilter, MenuItemFilter
from .serializers import CategorySerializer, MenuItemSerializer


class CachedListMixin:
    """Serve the list action from Redis, keyed by the full query string.

    Caching the *serialized payload* rather than the queryset is deliberate:
    serialization, not the query, is the expensive half of a menu response, and
    a cached queryset would still re-run it on every request.

    Only anonymous and customer traffic is served from cache - staff must always
    see their own writes immediately, and they are a handful of users.
    """

    cache_namespace = None

    def list(self, request, *args, **kwargs):
        if is_admin(request.user):
            return super().list(request, *args, **kwargs)

        key = menu_cache.build_key(self.cache_namespace, request)
        payload, hit = menu_cache.get_or_set(
            key, lambda: super(CachedListMixin, self).list(request, *args, **kwargs).data
        )
        response = Response(payload)
        # Lets the frontend (and any CDN) see which responses were cached.
        response["X-Cache"] = "HIT" if hit else "MISS"
        return response


@extend_schema_view(
    list=extend_schema(
        summary="List menu categories",
        description=(
            "Public. Returns active categories with the number of orderable dishes in "
            "each. Cached for a short TTL and invalidated on any menu write."
        ),
        responses={200: CategorySerializer(many=True), **error_responses(429)},
    ),
    retrieve=extend_schema(
        summary="Category detail", responses={200: CategorySerializer, **error_responses(404)}
    ),
    create=extend_schema(
        summary="Create a category (admin)",
        responses={201: CategorySerializer, **error_responses(400, 401, 403)},
    ),
    update=extend_schema(
        summary="Replace a category (admin)",
        responses={200: CategorySerializer, **error_responses(400, 401, 403, 404)},
    ),
    partial_update=extend_schema(
        summary="Update a category (admin)",
        responses={200: CategorySerializer, **error_responses(400, 401, 403, 404)},
    ),
    destroy=extend_schema(
        summary="Archive a category (admin)",
        description=(
            "Soft delete: the category and its dishes are hidden from the menu but "
            "remain referenced by historical orders."
        ),
        responses={204: None, **error_responses(401, 403, 404)},
    ),
)
@extend_schema(tags=["menu"])
class CategoryViewSet(CachedListMixin, viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_class = CategoryFilter
    search_fields = ["name", "description"]
    ordering_fields = ["display_order", "name", "created_at"]
    ordering = ["display_order", "name"]
    lookup_field = "slug"
    cache_namespace = "categories"

    def get_queryset(self):
        return selectors.categories(include_hidden=is_admin(self.request.user))

    def perform_create(self, serializer):
        services.save_menu_object(None, serializer.save)

    def perform_update(self, serializer):
        services.save_menu_object(serializer.instance, serializer.save)

    def perform_destroy(self, instance):
        services.archive_category(category=instance)


@extend_schema_view(
    list=extend_schema(
        summary="List dishes",
        description=(
            "Public, paginated, filterable catalogue. Combine any of the parameters "
            "below; `search` matches name and description."
        ),
        parameters=[
            OpenApiParameter(
                "search",
                description="Free-text search over dish name and description.",
                required=False,
                type=str,
            ),
            OpenApiParameter(
                "ordering",
                description="`price`, `name`, `preparation_time`, `created_at`; prefix with `-` to reverse.",
                required=False,
                type=str,
            ),
        ],
        responses={200: MenuItemSerializer(many=True), **error_responses(429)},
    ),
    retrieve=extend_schema(
        summary="Dish detail", responses={200: MenuItemSerializer, **error_responses(404)}
    ),
    create=extend_schema(
        summary="Create a dish (admin)",
        responses={201: MenuItemSerializer, **error_responses(400, 401, 403)},
    ),
    update=extend_schema(
        summary="Replace a dish (admin)",
        responses={200: MenuItemSerializer, **error_responses(400, 401, 403, 404)},
    ),
    partial_update=extend_schema(
        summary="Update a dish (admin)",
        responses={200: MenuItemSerializer, **error_responses(400, 401, 403, 404)},
    ),
    destroy=extend_schema(
        summary="Archive a dish (admin)",
        description="Soft delete; historical orders keep their own name and price snapshot.",
        responses={204: None, **error_responses(401, 403, 404)},
    ),
)
@extend_schema(tags=["menu"])
class MenuItemViewSet(CachedListMixin, viewsets.ModelViewSet):
    serializer_class = MenuItemSerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_class = MenuItemFilter
    search_fields = ["name", "description"]
    ordering_fields = ["price", "name", "preparation_time", "created_at"]
    ordering = ["name"]
    cache_namespace = "items"

    def get_queryset(self):
        return selectors.menu_items(include_hidden=is_admin(self.request.user))

    def perform_create(self, serializer):
        services.save_menu_object(None, serializer.save)

    def perform_update(self, serializer):
        services.save_menu_object(serializer.instance, serializer.save)

    def perform_destroy(self, instance):
        services.archive_menu_item(menu_item=instance)
