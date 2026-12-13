from django.db.models import Count
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import filters, viewsets

from users.permissions import IsAdminOrReadOnly

from .models import Category, MenuItem
from .serializers import CategorySerializer, MenuItemSerializer


@extend_schema(tags=["menu"])
class CategoryViewSet(viewsets.ModelViewSet):
    """Menu categories. Readable by anyone, editable by admins only."""

    serializer_class = CategorySerializer
    permission_classes = [IsAdminOrReadOnly]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["is_active"]
    search_fields = ["name", "description"]
    ordering_fields = ["name", "created_at"]
    ordering = ["name"]
    lookup_field = "slug"

    def get_queryset(self):
        return Category.objects.annotate(item_count=Count("items"))


@extend_schema(tags=["menu"])
class MenuItemViewSet(viewsets.ModelViewSet):
    """Dishes on the menu. Readable by anyone, editable by admins only."""

    serializer_class = MenuItemSerializer
    permission_classes = [IsAdminOrReadOnly]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = {
        "category": ["exact"],
        "category__slug": ["exact"],
        "is_available": ["exact"],
        "price": ["gte", "lte"],
    }
    search_fields = ["name", "description"]
    ordering_fields = ["price", "name", "preparation_time", "created_at"]
    ordering = ["category__name", "name"]

    def get_queryset(self):
        # select_related avoids one extra query per item for ``category_name``.
        return MenuItem.objects.select_related("category")
