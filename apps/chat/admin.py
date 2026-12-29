from django.contrib import admin

from apps.chat.models import ChatMessage, ChatProfile


@admin.register(ChatProfile)
class ChatProfileAdmin(admin.ModelAdmin):
    list_display = ("display_name", "user", "short_code", "is_online", "last_seen_at")
    search_fields = ("display_name", "short_code", "user__email")
    list_filter = ("is_online",)


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "sender", "receiver", "message_type", "status", "created_at")
    list_filter = ("message_type", "status")
    search_fields = ("content", "room_id", "sender__email", "receiver__email")
    raw_id_fields = ("sender", "receiver", "reply_to", "reply_to_sender", "forwarded_from", "ticket")