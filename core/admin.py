from django.contrib import admin

from .models import IdempotencyRecord


@admin.register(IdempotencyRecord)
class IdempotencyRecordAdmin(admin.ModelAdmin):
    """Read-only: these rows are an audit trail, never something to hand-edit."""

    list_display = ["key", "user", "endpoint", "state", "response_status", "created_at"]
    list_filter = ["state", "endpoint", "created_at"]
    search_fields = ["key", "user__username"]
    list_select_related = ["user"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
