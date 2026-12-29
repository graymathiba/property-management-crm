"""REST endpoints for the chat subsystem.

These mirror the Socket.IO events so clients (and non-realtime integrations)
can operate over plain HTTP:

- GET  /api/v1/chat/conversations/          -> getConversations
- GET  /api/v1/chat/rooms/{room_id}/messages/ -> getMessages
- POST /api/v1/chat/messages/               -> sendMessage
- POST /api/v1/chat/rooms/{room_id}/read/   -> readReceipt
- POST /api/v1/chat/messages/{id}/reaction/ -> reaction
- GET  /api/v1/chat/rooms/with/{peer_id}/   -> derive room + authorization
- GET  /api/v1/chat/users/?q=               -> searchUsers
- GET  /api/v1/chat/profile/me/             -> short code + presence
"""
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated

from apps.accounts.models import User
from apps.chat.models import derive_room_id
from apps.chat.serializers import (
    ChatMessageReadSerializer,
    ChatSendSerializer,
    ChatProfileSerializer,
    ReactionSerializer,
)
from apps.chat.services import (
    ChatAuthorizationService,
    ChatMessageService,
    ChatPresenceService,
    ShortCodeService,
)
from apps.core.responses import created, ok

channel_layer = get_channel_layer()


def _broadcast(user_group: str, event_type: str, payload: dict) -> None:
    async_to_sync(channel_layer.group_send)(
        user_group, {"type": event_type, **payload}
    )


@extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["Chat"])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def conversations_view(request):
    rows = ChatMessageService.conversations(request.user)
    payload = []
    for row in rows:
        peer = User.objects.select_related("role").filter(id=row["peerId"]).first()
        payload.append(
            {
                "roomId": row["roomId"],
                "peerId": row["peerId"],
                "peer": peer,
                "lastMessage": row["lastMessage"],
                "unreadCount": row["unreadCount"],
            }
        )
    from apps.chat.serializers import ChatConversationSerializer

    return ok(ChatConversationSerializer(payload, many=True).data)


@extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["Chat"])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def room_messages_view(request, room_id):
    limit = int(request.query_params.get("limit", 50))
    messages = ChatMessageService.history(request.user, room_id, limit)
    return ok(
        {
            "roomId": room_id,
            "messages": ChatMessageReadSerializer(messages, many=True).data,
        }
    )


@extend_schema(request=ChatSendSerializer, responses={201: OpenApiTypes.OBJECT}, tags=["Chat"])
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def send_message_view(request):
    serializer = ChatSendSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    message, was_created = ChatMessageService.send(
        request.user, **serializer.to_service_kwargs()
    )
    data = ChatMessageReadSerializer(message).data
    if was_created:
        _broadcast(f"user_{message.receiver_id}", "chat.new_message", {"message": data})
        return created(data)
    return ok(data)


@extend_schema(request=None, responses={200: OpenApiTypes.OBJECT}, tags=["Chat"])
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def room_read_view(request, room_id):
    updated = ChatMessageService.mark_room_read(request.user, room_id)
    peer = ChatAuthorizationService.resolve_peer(request.user, room_id)
    _broadcast(
        f"user_{peer.id}",
        "chat.read_receipt",
        {"roomId": room_id, "userId": str(request.user.id), "count": updated},
    )
    return ok({"roomId": room_id, "updated": updated})


@extend_schema(
    request=ReactionSerializer, responses={200: OpenApiTypes.OBJECT}, tags=["Chat"]
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def reaction_view(request, message_id):
    serializer = ReactionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    emoji = serializer.validated_data["emoji"]
    action = serializer.validated_data["action"]
    message = ChatMessageService.toggle_reaction(request.user, message_id, emoji, action)
    peer_id = (
        message.receiver_id if message.sender_id == request.user.id else message.sender_id
    )
    _broadcast(
        f"user_{peer_id}",
        "chat.reaction",
        {
            "messageId": str(message.id),
            "senderId": str(request.user.id),
            "emoji": emoji,
            "action": action,
        },
    )
    return ok({"messageId": str(message.id), "reactions": message.reactions})


@extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["Chat"])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def room_with_peer_view(request, peer_id):
    peer = get_object_or_404(User.objects.select_related("role"), id=peer_id)
    ChatAuthorizationService.assert_can_message(request.user, peer)
    return ok(
        {
            "roomId": derive_room_id(str(request.user.id), str(peer.id)),
            "peerId": str(peer.id),
        }
    )


@extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["Chat"])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def search_users_view(request):
    results = ChatPresenceService.search_users(request.user, request.query_params.get("q", ""))
    return ok(results)


@extend_schema(responses={200: ChatProfileSerializer}, tags=["Chat"])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_profile_view(request):
    profile = ShortCodeService.get_or_create(request.user)
    return ok(ChatProfileSerializer(profile).data)