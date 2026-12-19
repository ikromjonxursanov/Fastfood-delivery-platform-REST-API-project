from django.contrib import admin

from .models import Order, OrderItem, OrderStatusHistory, Payment, PromoCode, PromoRedemption


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    # The snapshot is history: it must not be editable from the admin, or a
    # support agent could silently rewrite a past receipt.
    readonly_fields = ["item_name", "unit_price", "subtotal", "reserved_quantity"]
    autocomplete_fields = ["menu_item"]


class OrderStatusHistoryInline(admin.TabularInline):
    model = OrderStatusHistory
    extra = 0
    readonly_fields = ["from_status", "to_status", "changed_by", "reason", "created_at"]
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = [
        "public_id",
        "user",
        "status",
        "total_price",
        "assigned_courier",
        "created_at",
    ]
    list_filter = ["status", "created_at"]
    search_fields = ["public_id", "user__username", "phone_number"]
    readonly_fields = [
        "public_id",
        "subtotal_amount",
        "discount_amount",
        "total_price",
        "estimated_delivery_time",
        "confirmed_at",
        "delivered_at",
        "cancelled_at",
        "created_at",
        "updated_at",
    ]
    list_select_related = ["user", "assigned_courier"]
    inlines = [OrderItemInline, OrderStatusHistoryInline]

    def has_delete_permission(self, request, obj=None):
        """Orders are never deleted - cancellation is the audited alternative."""
        return False


@admin.register(PromoCode)
class PromoCodeAdmin(admin.ModelAdmin):
    list_display = [
        "code",
        "discount_type",
        "value",
        "used_count",
        "usage_limit",
        "is_active",
        "valid_until",
    ]
    list_filter = ["discount_type", "is_active"]
    search_fields = ["code", "description"]
    readonly_fields = ["used_count"]


@admin.register(PromoRedemption)
class PromoRedemptionAdmin(admin.ModelAdmin):
    list_display = ["promo_code", "user", "order", "discount_amount", "created_at"]
    search_fields = ["promo_code__code", "user__username"]
    list_select_related = ["promo_code", "user", "order"]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ["public_id", "order", "amount", "method", "status", "paid_at"]
    list_filter = ["status", "method"]
    search_fields = ["public_id", "provider_reference", "order__public_id"]
    list_select_related = ["order"]
    readonly_fields = ["public_id", "provider_reference", "paid_at"]
