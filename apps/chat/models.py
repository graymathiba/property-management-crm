"""Chat domain models.

The schema mirrors GryChat's ``ChatMessage`` semantics:
deterministic room ids, a client-controllable id for pending-message retries,
an explicit status lifecycle (sending -> sent -> read / failed), reply
metadata, emoji reactions, forwarding and optional attachment metadata.
"""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


def derive_room_id(user_a_id: str, user_b_id: str) -> str:
    """Deterministic canonical room id — sorted pair joined with '_'."""
    if not user_a_id or not user_b_id:
        raise ValueError("Room participants cannot be empty.")
    a, b = sorted((str(user_a_id), str(user_b_id)))
    return f"{a}_{b}"


def room_participants(room_id: str) -> list[str]:
    """Split a derived room id back into its two participant ids."""
    return room_id.split("_")


def is_valid_room_id(room_id: str, sender_id: str, receiver_id: str) -> bool:
    """Security check applied to every stored/ingested message, mirroring
    GryChat's ``validateRoomId``."""
    return room_id == derive_room_id(sender_id, receiver_id)


class ChatProfile(TimeStampedModel):
    """Per-user chat identity: permanent short code + presence (user_profiles)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_profile",
    )
    short_code = models.CharField(max_length=16, unique=True, db_index=True)
    display_name = models.CharField(max_length=120)
    avatar = models.URLField(blank=True)
    is_online = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "chat_profiles"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.display_name} ({self.short_code})"


class MessageType(models.TextChoices):
    TEXT = "text", "Text"
    IMAGE = "image", "Image"
    AUDIO = "audio", "Audio"
    VIDEO = "video", "Video"
    FILE = "file", "File"
    APPLICATION_PDF = "application/pdf", "PDF"


class MessageStatus(models.TextChoices):
    SENDING = "sending", "Sending"
    SENT = "sent", "Sent"
    READ = "read", "Read"
    FAILED = "failed", "Failed"


class ChatMessage(TimeStampedModel):
    """MESSAGES equivalent — 1:1 support chat, mirroring GryChat's model."""

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_sent_messages",
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_received_messages",
    )
    room_id = models.CharField(max_length=256, db_index=True)
    client_id = models.CharField(max_length=128, blank=True, db_index=True)
    content = models.TextField(blank=True)
    message_type = models.CharField(
        max_length=20, choices=MessageType.choices, default=MessageType.TEXT
    )
    file_name = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=120, blank=True)
    attachment = models.FileField(upload_to="chat/attachments/", null=True, blank=True)
    attachment_size = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=MessageStatus.choices, default=MessageStatus.SENT
    )
    server_timestamp = models.DateTimeField(null=True, blank=True)
    reply_to = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        related_name="replies",
        null=True,
        blank=True,
    )
    reply_to_content = models.CharField(max_length=512, blank=True)
    reply_to_sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="+",
        null=True,
        blank=True,
    )
    reactions = models.JSONField(default=dict, blank=True)
    forwarded_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        related_name="forwards",
        null=True,
        blank=True,
    )
    is_favorite = models.BooleanField(default=False)
    ticket = models.ForeignKey(
        "maintenance.MaintenanceTicket",
        on_delete=models.SET_NULL,
        related_name="chat_messages",
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "chat_messages"
        ordering = ("created_at",)
        indexes = [
            models.Index(fields=["room_id", "-created_at"]),
            models.Index(fields=["sender", "-created_at"]),
            models.Index(fields=["receiver", "status", "-created_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(sender=models.F("receiver")),
                name="chat_no_self_message",
            )
        ]

    def __str__(self) -> str:
        return f"ChatMessage<{self.id} {self.sender_id}->{self.receiver_id}>"

    def validate_room(self) -> bool:
        return is_valid_room_id(self.room_id, self.sender_id, self.receiver_id)

    def participant_ids(self) -> list[str]:
        return [str(self.sender_id), str(self.receiver_id)]

    def toggle_reaction(self, user_id: str, emoji: str, action: str = "add") -> bool:
        """Mutate reactions in place like GryChat's toggleReaction.
        Returns True if the reaction was toggled."""
        reactions = dict(self.reactions or {})
        users = list(reactions.get(emoji, []))
        should_remove = (
            action == "remove"
            or (action != "add" and user_id in users)
        )
        if should_remove:
            if user_id in users:
                users.remove(user_id)
            if users:
                reactions[emoji] = users
            else:
                reactions.pop(emoji, None)
            changed = True
        else:
            if user_id not in users:
                users.append(user_id)
                reactions[emoji] = users
                changed = True
            else:
                changed = False
        self.reactions = reactions
        return changed