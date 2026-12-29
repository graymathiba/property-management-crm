from django.contrib import admin

from apps.scheduling.models import Appointment


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "property",
        "unit",
        "type",
        "date",
        "duration_minutes",
        "status",
        "assigned_to",
    )
    list_filter = ("status", "type")
    search_fields = ("title", "property__name", "unit__unit_number", "notes")
    raw_id_fields = ("property", "unit", "assigned_to")
    date_hierarchy = "date"
    ordering = ("-date",)