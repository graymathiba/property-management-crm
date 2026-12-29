from django.contrib import admin

from apps.maintenance.models import MaintenanceTicket, Message


class TicketMessageInline(admin.TabularInline):
    model = Message
    extra = 0
    fields = ("sender", "receiver", "content", "read_at", "created_at")
    readonly_fields = ("created_at",)


@admin.register(MaintenanceTicket)
class TicketAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "unit",
        "tenant",
        "priority",
        "status",
        "assigned_to",
        "created_at",
    )
    list_filter = ("status", "priority")
    search_fields = ("title", "description", "unit__unit_number", "unit__property__name")
    raw_id_fields = ("tenant", "unit", "assigned_to")
    date_hierarchy = "created_at"
    inlines = (TicketMessageInline,)


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "sender", "receiver", "ticket", "created_at", "read_at")
    list_filter = ("read_at",)
    raw_id_fields = ("sender", "receiver", "ticket")
    date_hierarchy = "created_at"