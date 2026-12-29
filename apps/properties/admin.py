from django.contrib import admin

from apps.properties.models import Property, Unit


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "country", "manager", "created_at")
    list_filter = ("country", "city")
    search_fields = ("name", "address_line", "city")
    raw_id_fields = ("manager",)


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ("unit_number", "property", "type", "rent_amount", "status")
    list_filter = ("status", "type")
    search_fields = ("unit_number", "property__name")
    raw_id_fields = ("property",)