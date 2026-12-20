from rest_framework import serializers

from .models import Category, MenuItem, Tag


class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "slug"]
        read_only_fields = ["id", "slug"]


class CategorySerializer(serializers.ModelSerializer):
    item_count = serializers.IntegerField(
        read_only=True,
        help_text="Number of orderable dishes in this category.",
    )

    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "is_active",
            "display_order",
            "item_count",
            "created_at",
        ]
        read_only_fields = ["id", "slug", "item_count", "created_at"]


class MenuItemSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    category_slug = serializers.SlugField(source="category.slug", read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = serializers.PrimaryKeyRelatedField(
        many=True,
        write_only=True,
        required=False,
        queryset=Tag.objects.all(),
        source="tags",
    )
    in_stock = serializers.BooleanField(
        read_only=True,
        help_text="True when the dish can be ordered right now.",
    )

    class Meta:
        model = MenuItem
        fields = [
            "id",
            "category",
            "category_name",
            "category_slug",
            "name",
            "description",
            "price",
            "preparation_time",
            "image",
            "stock",
            "is_available",
            "is_archived",
            "in_stock",
            "tags",
            "tag_ids",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "category_name",
            "category_slug",
            "in_stock",
            "is_archived",
            "created_at",
            "updated_at",
        ]

    def validate_category(self, value):
        if not value.is_active:
            raise serializers.ValidationError("This category is not active.")
        return value
