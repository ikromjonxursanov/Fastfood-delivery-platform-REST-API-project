from django.db import transaction
from rest_framework import serializers

from menu.models import MenuItem

from .models import Order, OrderItem


class OrderItemSerializer(serializers.ModelSerializer):
    """Read-only representation of a single order line."""

    menu_item_name = serializers.CharField(source="menu_item.name", read_only=True)

    class Meta:
        model = OrderItem
        fields = ["id", "menu_item", "menu_item_name", "quantity", "unit_price", "subtotal"]
        read_only_fields = fields


class OrderItemWriteSerializer(serializers.Serializer):
    """One line of an incoming order payload."""

    menu_item = serializers.PrimaryKeyRelatedField(queryset=MenuItem.objects.all())
    quantity = serializers.IntegerField(min_value=1, max_value=50)


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    customer = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "customer",
            "status",
            "phone_number",
            "delivery_address",
            "items",
            "total_price",
            "estimated_delivery_time",
            "created_at",
        ]
        read_only_fields = fields


class OrderCreateSerializer(serializers.ModelSerializer):
    """Creates an order together with all of its items in a single request."""

    items = OrderItemWriteSerializer(many=True, write_only=True)

    class Meta:
        model = Order
        fields = ["id", "phone_number", "delivery_address", "items"]

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("An order must contain at least one item.")
        menu_item_ids = [item["menu_item"].pk for item in items]
        if len(menu_item_ids) != len(set(menu_item_ids)):
            raise serializers.ValidationError(
                "The same dish is listed twice; use the quantity field instead."
            )
        return items

    @transaction.atomic
    def create(self, validated_data):
        items_data = validated_data.pop("items")

        # Lock the requested dishes for the duration of the transaction so two
        # concurrent orders cannot both sell the last portion. of=("self",) keeps
        # the lock on menu items only: MenuItem.Meta.ordering joins Category, and
        # without it the categories would be locked too. Locking in primary-key
        # order means two orders for the same dishes queue instead of deadlocking.
        locked_items = MenuItem.objects.select_for_update(of=("self",)).order_by("pk").in_bulk(
            [item["menu_item"].pk for item in items_data]
        )

        errors = {}
        for index, item in enumerate(items_data):
            menu_item = locked_items[item["menu_item"].pk]
            if not menu_item.is_available:
                errors[index] = f"'{menu_item.name}' is currently unavailable."
            elif item["quantity"] > menu_item.stock:
                errors[index] = (
                    f"Only {menu_item.stock} portion(s) of '{menu_item.name}' left in stock."
                )
        if errors:
            raise serializers.ValidationError({"items": errors})

        order = Order.objects.create(user=self.context["request"].user, **validated_data)

        order_items = []
        for item in items_data:
            menu_item = locked_items[item["menu_item"].pk]
            order_items.append(
                OrderItem(
                    order=order,
                    menu_item=menu_item,
                    quantity=item["quantity"],
                    unit_price=menu_item.price,
                    subtotal=menu_item.price * item["quantity"],
                )
            )
            menu_item.stock -= item["quantity"]

        OrderItem.objects.bulk_create(order_items)
        MenuItem.objects.bulk_update(locked_items.values(), ["stock"])
        order.refresh_totals()
        return order

    def to_representation(self, instance):
        return OrderSerializer(instance, context=self.context).data


class OrderStatusSerializer(serializers.ModelSerializer):
    """Staff-only status transition."""

    class Meta:
        model = Order
        fields = ["status"]

    def validate_status(self, new_status):
        order = self.instance
        if new_status == order.status:
            raise serializers.ValidationError(f"The order is already '{new_status}'.")
        if not order.can_transition_to(new_status):
            allowed = sorted(
                status.value for status in order.ALLOWED_TRANSITIONS[Order.Status(order.status)]
            )
            allowed_text = ", ".join(allowed) if allowed else "none, the order is final"
            raise serializers.ValidationError(
                f"Cannot change status from '{order.status}' to '{new_status}'. "
                f"Allowed next statuses: {allowed_text}."
            )
        return new_status
