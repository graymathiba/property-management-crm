from django.contrib import admin

from apps.notifications.models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "type", "channel", "read_status", "created_at")
    list_filter = ("type", "channel", "read_status")
    search_fields = ("user__email", "title")