"""WebSocket consumer that replicates GryChat's Socket.IO event protocol.

Server-side GryChat handlers  ->  consumer methods
-----------------------------------------------
register                          -> connect + presence announce
sendMessage                       -> handle_send_message
messageAck/messageError           -> out events to the sender
newMessage                        -> out event to the receiver's user group
getMessages / messagesHistory     -> handle_get_messages
getConversations / conversations  -> handle_get_conversations
typingStatus                      -> handle_typing_status
readReceipt                       -> handle_read_receipt
reaction                          -> handle_reaction
join-room                         -> client convenience (1:1 rooms are derived)

Envelope: every frame is ``{"event": <name>, "data": {...}}``.
"""
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.utils import timezone

from apps.chat.serializers import (
    ChatConversationSerializer,
    ChatMessageReadSerializer,
    ChatSendSerializer,
)
from apps.chat.services import (
    ChatAuthorizationService,
    ChatMessageService,
    ChatPresenceService,
)

logger = logging.getLogger("apps.chat.ws")


def _message_dict(message) -> dict:
    return ChatMessageReadSerializer(message).data


class ChatConsumer(AsyncJsonWebsocketConsumer):
    # Channels maps ``type='chat.new_message'`` to ``chat_new_message``.
    # Event names below intentionally match GryChat's wire protocol.

    async def connect(self):
        self.user = self.scope.get("chat_user")
        if self.user is None or getattr(self.user, "is_authenticated", False) is False:
            await self.close(code=4401)
            return
        self.user_group = f"user_{self.user.id}"
        await self.channel_layer.group_add(self.user_group, self.channel_name)
        await self.channel_layer.group_add("presence", self.channel_name)
        await database_sync_to_async(ChatPresenceService.set_online)(self.user)
        await self.accept()
        await self.channel_layer.group_send(
            "presence",
            {
                "type": "presence.joined",
                "user_id": str(self.user.id),
                "display_name": self.user.name,
            },
        )

    async def disconnect(self, code):
        if not hasattr(self, "user") or self.user is None:
            return
        try:
            await self.channel_layer.group_discard(self.user_group, self.channel_name)
            await self.channel_layer.group_discard("presence", self.channel_name)
            await database_sync_to_async(ChatPresenceService.set_offline)(self.user)
            await self.channel_layer.group_send(
                "presence",
                {"type": "presence.left", "user_id": str(self.user.id)},
            )
        except Exception:  # pragma: no cover
            logger.exception("disconnect cleanup failed")

    async def receive_json(self, content, **kwargs):
        event = content.get("event")
        data = content.get("data") or {}
        handle = {
            "send_message": self.handle_send_message,
            "get_messages": self.handle_get_messages,
            "get_conversations": self.handle_get_conversations,
            "typing_status": self.handle_typing_status,
            "read_receipt": self.handle_read_receipt,
            "reaction": self.handle_reaction,
            "join_room": self.handle_join_room,
            "ping": self.handle_ping,
        }.get(event)

        if handle is None:
            await self.send_json({"event": "error", "data": {"message": f"Unknown event: {event}"}})
            return
        try:
            await handle(data or {})
        except Exception as exc:
            logger.warning("WS handler %s failed: %s", event, exc, exc_info=True)
            await self.send_json(
                {"event": "message_error", "data": {"id": data.get("clientId"), "error": str(exc)}}
            )

    # -- handle:send_message -------------------------------------------------
    async def handle_send_message(self, data):
        serializer = ChatSendSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data

        message, created = await database_sync_to_async(ChatMessageService.send)(
            self.user, **serializer.to_service_kwargs()
        )
        message_dict = _message_dict(message)
        await self.send_json(
            {
                "event": "message_ack",
                "data": {
                    "id": payload.get("clientId") or str(message.id),
                    "messageId": str(message.id),
                    "status": message.status,
                    "serverTimestamp": message.server_timestamp.isoformat(),
                },
            }
        )
        if created:
            await self.channel_layer.group_send(
                f"user_{message.receiver_id}",
                {"type": "chat.new_message", "message": message_dict},
            )

    async def chat_new_message(self, event):
        await self.send_json({"event": "new_message", "data": event["message"]})

    # -- handle:get_messages -------------------------------------------------
    async def handle_get_messages(self, data):
        room_id = data.get("roomId")
        limit = data.get("limit", 50)
        messages = await database_sync_to_async(ChatMessageService.history)(
            self.user, room_id, limit
        )
        await self.send_json(
            {
                "event": "messages_history",
                "data": {"roomId": room_id, "messages": [_message_dict(m) for m in messages]},
            }
        )

    # -- handle:get_conversations --------------------------------------------
    async def handle_get_conversations(self, data):
        conversations = await database_sync_to_async(self._build_conversations)()
        await self.send_json(
            {"event": "conversations", "data": {"conversations": conversations}}
        )

    def _build_conversations(self):
        from apps.accounts.models import User

        rows = ChatMessageService.conversations(self.user)
        conversations = []
        for row in rows:
            peer = None
            if row["peerId"]:
                peer = (
                    User.objects.select_related("role")
                    .filter(id=row["peerId"])
                    .first()
                )
            conversations.append(
                ChatConversationSerializer(
                    {
                        "roomId": row["roomId"],
                        "peerId": row["peerId"],
                        "peer": peer,
                        "lastMessage": row["lastMessage"],
                        "unreadCount": row["unreadCount"],
                    }
                ).data
            )
        return conversations

    # -- handle:typing_status -------------------------------------------------
    async def handle_typing_status(self, data):
        room_id = data.get("roomId")
        is_typing = bool(data.get("isTyping"))
        peer = await database_sync_to_async(
            ChatAuthorizationService.resolve_peer
        )(self.user, room_id)
        await self.channel_layer.group_send(
            f"user_{peer.id}",
            {
                "type": "chat.typing",
                "roomId": room_id,
                "userId": str(self.user.id),
                "isTyping": is_typing,
            },
        )

    async def chat_typing(self, event):
        await self.send_json(
            {
                "event": "typing_status",
                "data": {
                    "roomId": event["roomId"],
                    "userId": event["userId"],
                    "isTyping": event["isTyping"],
                },
            }
        )

    # -- handle:read_receipt --------------------------------------------------
    async def handle_read_receipt(self, data):
        room_id = data.get("roomId")
        updated = await database_sync_to_async(ChatMessageService.mark_room_read)(
            self.user, room_id
        )
        peer = await database_sync_to_async(
            ChatAuthorizationService.resolve_peer
        )(self.user, room_id)
        await self.channel_layer.group_send(
            f"user_{peer.id}",
            {
                "type": "chat.read_receipt",
                "roomId": room_id,
                "userId": str(self.user.id),
                "count": updated,
            },
        )
        await self.send_json(
            {"event": "read_receipt_ack", "data": {"roomId": room_id, "updated": updated}}
        )

    async def chat_read_receipt(self, event):
        await self.send_json(
            {
                "event": "read_receipt",
                "data": {
                    "roomId": event["roomId"],
                    "userId": event["userId"],
                    "count": event["count"],
                },
            }
        )

    # -- handle:reaction ------------------------------------------------------
    async def handle_reaction(self, data):
        message = await database_sync_to_async(ChatMessageService.toggle_reaction)(
            self.user,
            data.get("messageId"),
            data.get("emoji", ""),
            data.get("action", "add"),
        )
        peer_id = message.receiver_id if message.sender_id == self.user.id else message.sender_id
        await self.channel_layer.group_send(
            f"user_{peer_id}",
            {
                "type": "chat.reaction",
                "messageId": str(message.id),
                "senderId": str(self.user.id),
                "emoji": data.get("emoji", ""),
                "action": data.get("action", "add"),
            },
        )
        await self.send_json(
            {"event": "reaction_ack", "data": {"messageId": str(message.id), "reactions": message.reactions}}
        )

    async def chat_reaction(self, event):
        await self.send_json(
            {
                "event": "reaction",
                "data": {
                    "messageId": event["messageId"],
                    "senderId": event["senderId"],
                    "emoji": event["emoji"],
                    "action": event["action"],
                },
            }
        )

    # -- handle:join_room -----------------------------------------------------
    async def handle_join_room(self, data):
        room_id = data.get("roomId")
        await database_sync_to_async(ChatAuthorizationService.resolve_peer)(self.user, room_id)
        await self.send_json(
            {"event": "room_joined", "data": {"roomId": room_id}}
        )

    async def handle_ping(self, data):
        await self.send_json(
            {"event": "pong", "data": {"ts": timezone.now().isoformat()}}
        )

    # -- presence (group broadcasts, forwarded to this socket) ----------------
    async def presence_joined(self, event):
        await self.send_json({"event": "presence:joined", "data": event})

    async def presence_left(self, event):
        await self.send_json({"event": "presence:left", "data": event})