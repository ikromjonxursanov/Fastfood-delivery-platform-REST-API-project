from django.contrib import admin

from .models import Category, MenuItem, Tag


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "display_order", "is_active", "created_at"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ["name"]}
    list_editable = ["display_order", "is_active"]


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ["name"]}


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ["name", "category", "price", "stock", "is_available", "is_archived"]
    list_filter = ["is_available", "is_archived", "category", "tags"]
    search_fields = ["name", "description"]
    list_editable = ["price", "stock", "is_available"]
    list_select_related = ["category"]
    autocomplete_fields = ["category"]
    filter_horizontal = ["tags"]
