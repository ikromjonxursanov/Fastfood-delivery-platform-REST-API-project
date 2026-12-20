"""Order serializers.

They validate and represent; they never write. Every mutation goes through
``orders.services`` so the same invariants apply to the API, to Celery tasks and
to management commands.
"""

from decimal import Decimal

from rest_framework import serializers

from menu.models import MenuItem

from .models import Order, OrderItem, OrderStatusHistory, Payment, PromoCode


class OrderItemSerializer(serializers.ModelSerializer):
    """A receipt line, served from the snapshot rather than the live dish."""

    # Named to match the model's local foreign-key column, so DRF reads
    # ``menu_item_id`` directly. Declaring source="menu_item.id" instead would
    # traverse the relation and load the whole MenuItem row for every line -
    # fifty extra queries on a ten-order page.
    menu_item_id = serializers.IntegerField(
        read_only=True,
        allow_null=True,
        help_text="Link to the dish, or null if it no longer exists.",
    )

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "menu_item_id",
            "item_name",
            "item_description",
            "quantity",
            "unit_price",
            "subtotal",
        ]
        read_only_fields = fields


class OrderStatusHistorySerializer(serializers.ModelSerializer):
    changed_by = serializers.CharField(
        source="changed_by.username", read_only=True, allow_null=True
    )

    class Meta:
        model = OrderStatusHistory
        fields = ["id", "from_status", "to_status", "changed_by", "reason", "created_at"]
        read_only_fields = fields


class PaymentSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = Payment
        fields = ["id", "amount", "method", "status", "provider_reference", "paid_at", "created_at"]
        read_only_fields = fields


class OrderSerializer(serializers.ModelSerializer):
    """Canonical read representation of an order."""

    id = serializers.UUIDField(
        source="public_id",
        read_only=True,
        help_text="Public identifier. Use this in URLs; the integer key is internal.",
    )
    customer = serializers.CharField(source="user.username", read_only=True)
    courier = serializers.CharField(
        source="assigned_courier.username", read_only=True, allow_null=True
    )
    promo_code = serializers.CharField(source="promo_code.code", read_only=True, allow_null=True)
    items = OrderItemSerializer(many=True, read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    allowed_next_statuses = serializers.SerializerMethodField(
        help_text="Statuses this order may move to next - lets the UI render only valid actions."
    )

    class Meta:
        model = Order
        fields = [
            "id",
            "customer",
            "courier",
            "status",
            "status_display",
            "allowed_next_statuses",
            "phone_number",
            "delivery_address",
            "delivery_latitude",
            "delivery_longitude",
            "notes",
            "items",
            "promo_code",
            "subtotal_amount",
            "discount_amount",
            "delivery_fee",
            "total_price",
            "estimated_delivery_time",
            "confirmed_at",
            "delivered_at",
            "cancelled_at",
            "cancellation_reason",
            "created_at",
        ]
        read_only_fields = fields

    def get_allowed_next_statuses(self, obj) -> list[str]:
        return sorted(status.value for status in obj.allowed_transitions())


class OrderDetailSerializer(OrderSerializer):
    """Detail view adds the audit trail and payment attempts."""

    status_history = OrderStatusHistorySerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)

    class Meta(OrderSerializer.Meta):
        fields = [*OrderSerializer.Meta.fields, "status_history", "payments"]
        read_only_fields = fields


class OrderItemWriteSerializer(serializers.Serializer):
    """One line of an incoming order.

    ``menu_item`` is a plain integer rather than a ``PrimaryKeyRelatedField``
    on purpose: that field issues one SELECT per line to validate the id, so a
    ten-item cart would cost ten extra round trips before checkout even starts.
    Existence is validated for the whole cart in one query in
    ``OrderCreateSerializer.validate_items``.
    """

    menu_item = serializers.IntegerField(min_value=1, help_text="Dish id.")
    quantity = serializers.IntegerField(min_value=1, max_value=50)


class OrderCreateSerializer(serializers.Serializer):
    """Checkout payload.

    A plain ``Serializer`` rather than a ``ModelSerializer``: the client may only
    supply these seven fields, and listing them explicitly means a new model
    field can never become writable by accident (mass assignment). Every amount
    is computed server-side from the menu.
    """

    phone_number = serializers.CharField(max_length=13)
    delivery_address = serializers.CharField(max_length=250)
    delivery_latitude = serializers.DecimalField(
        max_digits=8,
        decimal_places=6,
        required=False,
        allow_null=True,
        min_value=Decimal("-90"),
        max_value=Decimal("90"),
    )
    delivery_longitude = serializers.DecimalField(
        max_digits=9,
        decimal_places=6,
        required=False,
        allow_null=True,
        min_value=Decimal("-180"),
        max_value=Decimal("180"),
    )
    notes = serializers.CharField(max_length=250, required=False, allow_blank=True)
    promo_code = serializers.CharField(max_length=32, required=False, allow_blank=True)
    items = OrderItemWriteSerializer(many=True)

    def validate_phone_number(self, value):
        from users.models import phone_validator

        phone_validator(value)
        return value

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("An order must contain at least one item.")

        menu_item_ids = [item["menu_item"] for item in items]
        if len(menu_item_ids) != len(set(menu_item_ids)):
            raise serializers.ValidationError(
                "The same dish is listed twice; use the quantity field instead."
            )

        # One query for the whole cart. Availability and stock are *not* checked
        # here: that has to happen under the row lock inside the service, or the
        # answer is stale by the time it is used.
        known = set(MenuItem.objects.filter(pk__in=menu_item_ids).values_list("pk", flat=True))
        unknown = [str(pk) for pk in menu_item_ids if pk not in known]
        if unknown:
            raise serializers.ValidationError(
                {"menu_item": f"No dish with id {', '.join(unknown)}."}
            )
        return items

    def validate(self, attrs):
        latitude = attrs.get("delivery_latitude")
        longitude = attrs.get("delivery_longitude")
        if (latitude is None) != (longitude is None):
            # A half-set coordinate is useless to a dispatch map and would trip
            # the order's check constraint at write time.
            raise serializers.ValidationError(
                {"delivery_latitude": "Latitude and longitude must be supplied together."}
            )
        return attrs


class OrderStatusUpdateSerializer(serializers.Serializer):
    """Status transition request."""

    status = serializers.ChoiceField(choices=Order.Status.choices)
    reason = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
        help_text="Recorded in the order's status history.",
    )


class OrderCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class CourierAssignSerializer(serializers.Serializer):
    courier_id = serializers.IntegerField(help_text="Id of the courier to assign.")


class PaymentCreateSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices)


class PromoValidateSerializer(serializers.Serializer):
    """Request body for checking a promo code before checkout."""

    code = serializers.CharField(max_length=32)
    subtotal = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.00"),
        help_text="Cart subtotal the discount should be calculated against.",
    )


class PromoPreviewSerializer(serializers.Serializer):
    """Response for a successful promo validation."""

    code = serializers.CharField()
    discount_type = serializers.ChoiceField(choices=PromoCode.DiscountType.choices)
    discount_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_after_discount = serializers.DecimalField(max_digits=12, decimal_places=2)
