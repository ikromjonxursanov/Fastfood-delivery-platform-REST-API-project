from rest_framework import serializers

from .models import Category, MenuItem


class CategorySerializer(serializers.ModelSerializer):
    item_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description", "is_active", "item_count", "created_at"]
        read_only_fields = ["id", "slug", "item_count", "created_at"]


class MenuItemSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    in_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = MenuItem
        fields = [
            "id",
            "category",
            "category_name",
            "name",
            "description",
            "price",
            "preparation_time",
            "image",
            "stock",
            "is_available",
            "in_stock",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "category_name", "in_stock", "created_at", "updated_at"]

    def validate_category(self, value):
        if not value.is_active:
            raise serializers.ValidationError("This category is not active.")
        return value
