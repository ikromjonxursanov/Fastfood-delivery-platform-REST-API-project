"""Order endpoints.

Views stay thin on purpose: parse the request, authorise it, call a service,
serialise the result. There is no business logic, no ORM write and no
transaction management in this file - which means reading ``services.py`` is
enough to know what the system actually does.
"""

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    extend_schema,
    extend_schema_view,
)
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.idempotency import HEADER as IDEMPOTENCY_HEADER
from core.idempotency import IdempotentCreateMixin
from core.schema import error_responses
from users.permissions import IsOrderParticipant, IsStaffMember

from . import selectors, services
from .filters import OrderFilter
from .models import Order
from .serializers import (
    CourierAssignSerializer,
    OrderCancelSerializer,
    OrderCreateSerializer,
    OrderDetailSerializer,
    OrderSerializer,
    OrderStatusUpdateSerializer,
    PaymentCreateSerializer,
    PaymentSerializer,
    PromoPreviewSerializer,
    PromoValidateSerializer,
)

User = get_user_model()

IDEMPOTENCY_PARAMETER = OpenApiParameter(
    name=IDEMPOTENCY_HEADER,
    location=OpenApiParameter.HEADER,
    required=False,
    type=str,
    description=(
        "Client-generated unique key (a UUID is ideal). Retrying with the same key "
        "returns the original response instead of creating a second order. Strongly "
        "recommended for every checkout."
    ),
)


@extend_schema_view(
    list=extend_schema(
        summary="List orders",
        description=(
            "Returns the caller's own orders. Staff see every order; couriers see only "
            "the orders assigned to them. Visibility is enforced by the queryset, so "
            "there is no parameter that can widen it."
        ),
        responses={200: OrderSerializer(many=True), **error_responses(401, 429)},
    ),
    retrieve=extend_schema(
        summary="Order detail",
        description="Includes the full status history and payment attempts.",
        responses={200: OrderDetailSerializer, **error_responses(401, 403, 404)},
    ),
    create=extend_schema(
        summary="Place an order",
        description=(
            "Creates an order, snapshots each line's name and price, reserves stock and "
            "optionally applies a promo code - all in one transaction.\n\n"
            "Send an `Idempotency-Key` header so a retry or double-click cannot create "
            "a second order."
        ),
        parameters=[IDEMPOTENCY_PARAMETER],
        responses={201: OrderDetailSerializer, **error_responses(400, 401, 409, 429)},
        examples=[
            OpenApiExample(
                "Checkout",
                value={
                    "phone_number": "+998901112233",
                    "delivery_address": "Tashkent, Amir Temur 15",
                    "notes": "Ring the bell twice",
                    "promo_code": "WELCOME10",
                    "items": [{"menu_item": 1, "quantity": 2}, {"menu_item": 6, "quantity": 1}],
                },
                request_only=True,
            )
        ],
    ),
)
@extend_schema(tags=["orders"])
class OrderViewSet(
    IdempotentCreateMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """Orders are never edited or deleted - they move through the status workflow.

    That is what keeps sales history intact: there is no endpoint that can
    rewrite an order's totals after the fact.
    """

    queryset = Order.objects.none()  # declared for schema generation only
    permission_classes = [IsAuthenticated, IsOrderParticipant]
    filterset_class = OrderFilter
    search_fields = ["public_id", "phone_number", "delivery_address", "items__item_name"]
    ordering_fields = ["created_at", "total_price", "status"]
    ordering = ["-created_at"]
    # Addressed by UUID: order ids must not be enumerable.
    lookup_field = "public_id"
    lookup_url_kwarg = "public_id"
    idempotency_endpoint = "orders.create"

    def get_queryset(self):
        if self.action == "retrieve":
            return selectors.order_detail_for(self.request.user)
        return selectors.orders_for(self.request.user)

    def get_serializer_class(self):
        return {
            "create": OrderCreateSerializer,
            "retrieve": OrderDetailSerializer,
            "set_status": OrderStatusUpdateSerializer,
            "cancel": OrderCancelSerializer,
            "assign_courier": CourierAssignSerializer,
            "pay": PaymentCreateSerializer,
        }.get(self.action, OrderSerializer)

    def get_throttles(self):
        # Checkout mutates inventory and is the most abuse-prone endpoint here.
        if self.action in {"create", "pay"}:
            self.throttle_scope = "checkout" if self.action == "create" else "payment"
        return super().get_throttles()

    # ------------------------------------------------------------------ create

    def create(self, request, *args, **kwargs):
        return self.run_idempotent_action(request, lambda: self._create(request))

    def _create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        order = services.create_order(
            user=request.user,
            phone_number=data["phone_number"],
            delivery_address=data["delivery_address"],
            delivery_latitude=data.get("delivery_latitude"),
            delivery_longitude=data.get("delivery_longitude"),
            notes=data.get("notes", ""),
            promo_code=data.get("promo_code") or None,
            items=[
                {"menu_item_id": item["menu_item"], "quantity": item["quantity"]}
                for item in data["items"]
            ],
        )

        output = OrderDetailSerializer(
            selectors.order_detail_for(request.user).get(pk=order.pk),
            context=self.get_serializer_context(),
        )
        return Response(output.data, status=status.HTTP_201_CREATED)

    # ----------------------------------------------------------------- actions

    def _respond_with(self, order):
        """Re-read through the selector so the response is fully hydrated."""
        serializer = OrderDetailSerializer(
            selectors.order_detail_for(self.request.user).get(pk=order.pk),
            context=self.get_serializer_context(),
        )
        return Response(serializer.data)

    @extend_schema(
        summary="Cancel an order",
        description=(
            "Cancels the order and returns its reserved portions to stock.\n\n"
            "A customer may cancel while the order is `pending` or `confirmed`; once the "
            "kitchen starts cooking only staff may cancel. An invalid attempt returns "
            "`409` with `allowed_statuses`."
        ),
        request=OrderCancelSerializer,
        responses={200: OrderDetailSerializer, **error_responses(400, 401, 403, 404, 409)},
    )
    @action(detail=True, methods=["post"])
    def cancel(self, request, public_id=None):
        order = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.cancel_order(
            order_id=order.pk,
            actor=request.user,
            reason=serializer.validated_data.get("reason", ""),
        )
        return self._respond_with(order)

    @extend_schema(
        summary="Change order status",
        description=(
            "Moves the order along the workflow "
            "`pending -> confirmed -> preparing -> on_the_way -> delivered`.\n\n"
            "Staff may make any valid transition; a courier may only mark an order "
            "assigned to them as `delivered`. An invalid jump returns `409` and lists "
            "the allowed statuses in `error.details.allowed_statuses`."
        ),
        request=OrderStatusUpdateSerializer,
        responses={200: OrderDetailSerializer, **error_responses(400, 401, 403, 404, 409)},
    )
    @action(detail=True, methods=["patch"], url_path="status")
    def set_status(self, request, public_id=None):
        order = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.transition_order(
            order_id=order.pk,
            new_status=serializer.validated_data["status"],
            actor=request.user,
            reason=serializer.validated_data.get("reason", ""),
        )
        return self._respond_with(order)

    @extend_schema(
        summary="Assign a courier (staff)",
        request=CourierAssignSerializer,
        responses={200: OrderDetailSerializer, **error_responses(400, 401, 403, 404, 409)},
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="assign-courier",
        permission_classes=[IsAuthenticated, IsStaffMember],
    )
    def assign_courier(self, request, public_id=None):
        order = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        courier = get_object_or_404(
            User.objects.select_related("profile"),
            pk=serializer.validated_data["courier_id"],
        )
        services.assign_courier(order_id=order.pk, courier=courier, actor=request.user)
        return self._respond_with(order)

    @extend_schema(
        summary="Pay for an order",
        description=(
            "Records a payment. At most one payment per order can succeed - enforced by "
            "a partial unique index, so a double submit cannot double charge. A "
            "successful payment also confirms a `pending` order.\n\n"
            "Accepts `Idempotency-Key`."
        ),
        parameters=[IDEMPOTENCY_PARAMETER],
        request=PaymentCreateSerializer,
        responses={201: PaymentSerializer, **error_responses(400, 401, 403, 404, 409, 429)},
    )
    @action(detail=True, methods=["post"])
    def pay(self, request, public_id=None):
        order = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        method = serializer.validated_data["method"]

        def handler():
            payment = services.pay_order(order_id=order.pk, method=method, actor=request.user)
            return Response(
                PaymentSerializer(payment, context=self.get_serializer_context()).data,
                status=status.HTTP_201_CREATED,
            )

        from core.idempotency import run_idempotent

        return run_idempotent(
            request=request, endpoint=f"orders.pay:{order.public_id}", handler=handler
        )


@extend_schema(
    tags=["promo"],
    summary="Validate a promo code",
    description=(
        "Checks a code against a cart subtotal and returns the discount it would give, "
        "without consuming a redemption. Lets the cart show the discount before "
        "checkout.\n\n"
        "Invalid, expired and unknown codes all return the same `PROMO_INVALID`-family "
        "error on purpose, so the endpoint cannot be used to enumerate valid codes. It "
        "is rate limited for the same reason."
    ),
    request=PromoValidateSerializer,
    responses={200: PromoPreviewSerializer, **error_responses(400, 401, 429)},
)
class PromoValidateView(GenericAPIView):
    serializer_class = PromoValidateSerializer
    permission_classes = [IsAuthenticated]
    throttle_scope = "promo"

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subtotal = serializer.validated_data["subtotal"]

        promo, discount = services.resolve_promo_code(
            code=serializer.validated_data["code"],
            user=request.user,
            subtotal=subtotal,
            lock=False,
        )

        # Rendered through the output serializer rather than returned as a raw
        # dict: DRF's JSON encoder turns a bare Decimal into a float, which
        # would make this the one endpoint that reports money as 8000.0 instead
        # of "8000.00". Money is a string everywhere in this API.
        output = PromoPreviewSerializer(
            {
                "code": promo.code,
                "discount_type": promo.discount_type,
                "discount_amount": discount,
                "subtotal": subtotal,
                "total_after_discount": subtotal - discount,
            }
        )
        return Response(output.data)
