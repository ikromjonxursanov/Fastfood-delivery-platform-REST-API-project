from django.contrib import admin

from .models import Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    """Roles are assigned here - this is the only place a role can change."""

    list_display = ["user", "role", "phone_number", "created_at"]
    list_filter = ["role", "created_at"]
    search_fields = ["user__username", "user__email", "phone_number"]
    autocomplete_fields = ["user"]
    readonly_fields = ["created_at", "updated_at"]
    list_select_related = ["user"]
