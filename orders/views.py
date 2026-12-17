from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from users.permissions import IsOwnerOrStaff, IsStaffMember, is_staff_member

from .models import Order
from .serializers import OrderCreateSerializer, OrderSerializer, OrderStatusSerializer


@extend_schema(tags=["orders"])
class OrderViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """Customers see and create their own orders; staff see and manage every order.

    Orders are never edited or deleted directly - they move through the status
    workflow instead, which keeps the sales history intact.
    """

    # Declared for schema generation; the real rows come from get_queryset().
    queryset = Order.objects.none()
    permission_classes = [IsAuthenticated, IsOwnerOrStaff]
    filterset_fields = ["status"]
    ordering_fields = ["created_at", "total_price"]
    ordering = ["-created_at"]

    def get_queryset(self):
        queryset = Order.objects.select_related("user").prefetch_related(
            "items__menu_item"
        )
        if is_staff_member(self.request.user):
            return queryset
        return queryset.filter(user=self.request.user)

    def get_serializer_class(self):
        if self.action == "create":
            return OrderCreateSerializer
        if self.action == "set_status":
            return OrderStatusSerializer
        return OrderSerializer

    def get_locked_object(self):
        """Return the order with its row locked until the transaction ends.

        get_object() runs the permission checks; the second read takes the lock
        and gets the current status, so two parallel requests cannot both see
        the old status and both act on it. Call inside transaction.atomic().
        """
        order = self.get_object()
        return Order.objects.select_for_update(of=("self",)).get(pk=order.pk)

    @extend_schema(summary="Cancel an order", request=None, responses={200: OrderSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Cancel an order and return its portions to the menu stock."""
        with transaction.atomic():
            order = self.get_locked_object()
            if not order.can_transition_to(Order.Status.CANCELLED):
                return Response(
                    {
                        "detail": f"An order with status '{order.status}' "
                        "can no longer be cancelled."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            order.cancel()
        return Response(OrderSerializer(order).data)

    @extend_schema(summary="Change the status of an order", responses={200: OrderSerializer})
    @action(
        detail=True,
        methods=["patch"],
        url_path="status",
        permission_classes=[IsAuthenticated, IsStaffMember],
    )
    def set_status(self, request, pk=None):
        """Move an order to the next status. Restaurant staff only."""
        with transaction.atomic():
            # Validation must see the locked, current status, not a stale copy.
            order = self.get_locked_object()
            serializer = self.get_serializer(order, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)

            new_status = serializer.validated_data["status"]
            if new_status == Order.Status.CANCELLED:
                order.cancel()
            else:
                serializer.save()
        order.refresh_from_db()
        return Response(OrderSerializer(order).data)
