"""Serializers for the chat subsystem.

Field names intentionally mirror GryChat's JSON wire format so a Flutter-style
client can be dropped in without mapping changes.
"""
from rest_framework import serializers

from apps.chat.models import ChatMessage, ChatProfile, MessageType, derive_room_id


class ChatProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChatProfile
        fields = (
            "id",
            "user",
            "short_code",
            "display_name",
            "avatar",
            "is_online",
            "last_seen_at",
        )
        read_only_fields = ("id", "short_code", "is_online", "last_seen_at")


class ChatPeerSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    email = serializers.EmailField()
    role = serializers.CharField(source="role_name", allow_null=True)
    avatar = serializers.SerializerMethodField()
    shortCode = serializers.SerializerMethodField()
    isOnline = serializers.SerializerMethodField()

    def get_avatar(self, obj):
        avatar = getattr(obj, "avatar", None)
        if not avatar:
            return None
        try:
            return obj.avatar.url
        except ValueError:
            return None

    def get_shortCode(self, obj):
        profile = getattr(obj, "chat_profile", None)
        return profile.short_code if profile else None

    def get_isOnline(self, obj):
        profile = getattr(obj, "chat_profile", None)
        return bool(profile and profile.is_online)


class ChatMessageReadSerializer(serializers.ModelSerializer):
    roomId = serializers.CharField(source="room_id", read_only=True)
    senderId = serializers.SerializerMethodField()
    receiverId = serializers.SerializerMethodField()
    sender = ChatPeerSerializer(read_only=True)
    messageType = serializers.CharField(source="message_type", read_only=True)
    fileName = serializers.CharField(source="file_name", read_only=True)
    mimeType = serializers.CharField(source="mime_type", read_only=True)
    attachmentUrl = serializers.SerializerMethodField()
    attachmentSize = serializers.IntegerField(
        source="attachment_size", read_only=True
    )
    status = serializers.CharField(read_only=True)
    timestamp = serializers.DateTimeField(source="created_at", read_only=True)
    serverTimestamp = serializers.DateTimeField(
        source="server_timestamp", read_only=True
    )
    replyToMessageId = serializers.SerializerMethodField()
    replyToContent = serializers.CharField(
        source="reply_to_content", read_only=True
    )
    replyToSenderId = serializers.SerializerMethodField()
    reactions = serializers.JSONField(read_only=True)
    forwardedFrom = serializers.SerializerMethodField()
    isFavorite = serializers.BooleanField(source="is_favorite", read_only=True)
    clientId = serializers.CharField(source="client_id", read_only=True)
    ticketId = serializers.SerializerMethodField()

    class Meta:
        model = ChatMessage
        fields = (
            "id",
            "roomId",
            "clientId",
            "sender",
            "senderId",
            "receiverId",
            "content",
            "messageType",
            "fileName",
            "mimeType",
            "attachmentUrl",
            "attachmentSize",
            "status",
            "timestamp",
            "serverTimestamp",
            "replyToMessageId",
            "replyToContent",
            "replyToSenderId",
            "reactions",
            "forwardedFrom",
            "isFavorite",
            "ticketId",
        )

    def get_senderId(self, obj):
        return str(obj.sender_id)

    def get_receiverId(self, obj):
        return str(obj.receiver_id)

    def get_attachmentUrl(self, obj):
        if not obj.attachment:
            return None
        request = self.context.get("request")
        url = obj.attachment.url
        return request.build_absolute_uri(url) if request else url

    def get_replyToMessageId(self, obj):
        return str(obj.reply_to_id) if obj.reply_to_id else None

    def get_replyToSenderId(self, obj):
        return str(obj.reply_to_sender_id) if obj.reply_to_sender_id else None

    def get_forwardedFrom(self, obj):
        return str(obj.forwarded_from_id) if obj.forwarded_from_id else None

    def get_ticketId(self, obj):
        return str(obj.ticket_id) if obj.ticket_id else None


class ChatSendSerializer(serializers.Serializer):
    """Wire format accepted by both the REST endpoint and the WebSocket."""

    receiverId = serializers.UUIDField()
    clientId = serializers.CharField(required=False, allow_blank=True, max_length=128)
    content = serializers.CharField(required=False, allow_blank=True)
    messageType = serializers.ChoiceField(
        choices=MessageType.choices,
        required=False,
        default=MessageType.TEXT,
    )
    fileName = serializers.CharField(required=False, allow_blank=True, max_length=255)
    mimeType = serializers.CharField(required=False, allow_blank=True, max_length=120)
    attachmentSize = serializers.IntegerField(
        required=False, allow_null=True, min_value=1
    )
    replyToMessageId = serializers.UUIDField(required=False, allow_null=True)
    ticketId = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        content = attrs.get("content", "")
        message_type = attrs.get("messageType", MessageType.TEXT)
        if not content and message_type == MessageType.TEXT:
            raise serializers.ValidationError(
                {"content": "Message content cannot be empty."}
            )
        return super().validate(attrs)

    def to_service_kwargs(self) -> dict:
        """Map the camelCase wire format onto ChatMessageService.send kwargs."""
        data = self.validated_data
        return {
            "receiver_id": str(data["receiverId"]),
            "client_id": data.get("clientId", ""),
            "content": data.get("content", ""),
            "message_type": data.get("messageType", MessageType.TEXT),
            "file_name": data.get("fileName", ""),
            "mime_type": data.get("mimeType", ""),
            "attachment_size": data.get("attachmentSize"),
            "reply_to_id": (
                str(data["replyToMessageId"]) if data.get("replyToMessageId") else None
            ),
            "ticket_id": str(data["ticketId"]) if data.get("ticketId") else None,
        }


class ChatConversationSerializer(serializers.Serializer):
    """Mirrors GryChat's ``getConversations`` payload."""

    roomId = serializers.CharField()
    peerId = serializers.UUIDField(allow_null=True)
    peer = ChatPeerSerializer(allow_null=True)
    lastMessage = ChatMessageReadSerializer()
    unreadCount = serializers.IntegerField()


class ChatUserResultSerializer(serializers.Serializer):
    userId = serializers.UUIDField()
    displayName = serializers.CharField()
    email = serializers.EmailField()
    role = serializers.CharField(allow_null=True)
    shortCode = serializers.CharField(allow_null=True)
    avatar = serializers.CharField(allow_null=True)


class RoomIdSerializer(serializers.Serializer):
    peerId = serializers.UUIDField()

    def to_representation(self, instance):
        user_id = self.context["request"].user.id
        peer_id = instance
        return {
            "roomId": derive_room_id(str(user_id), str(peer_id)),
            "peerId": str(peer_id),
        }


class ReactionSerializer(serializers.Serializer):
    emoji = serializers.CharField(max_length=16)
    action = serializers.ChoiceField(choices=["add", "remove"], default="add")