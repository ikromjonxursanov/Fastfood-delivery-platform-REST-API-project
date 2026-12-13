from django.contrib import admin

from .models import Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ["unit_price", "subtotal"]
    autocomplete_fields = ["menu_item"]


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["id", "user", "status", "total_price", "estimated_delivery_time", "created_at"]
    list_filter = ["status", "created_at"]
    search_fields = ["id", "user__username", "phone_number"]
    readonly_fields = ["total_price", "estimated_delivery_time", "created_at", "updated_at"]
    list_select_related = ["user"]
    inlines = [OrderItemInline]
