"""Chat business logic.

This mirrors GryChat's service layer (chat_service / server handlers):
short-code identity, participant-only room access, message persistence with
the GryChat status lifecycle, presence, history and conversation aggregation.
"""
from typing import Any, Dict, List, Optional

from django.db import models, transaction
from django.utils import timezone

from apps.accounts.models import RoleSlug, User
from apps.chat.models import (
    ChatMessage,
    ChatProfile,
    MessageStatus,
    MessageType,
    derive_room_id,
    is_valid_room_id,
    room_participants,
)
from apps.core.exceptions import (
    ConflictError,
    PermissionDeniedError,
    ResourceNotFound,
)
from apps.leasing.models import Lease, LeaseStatus
from apps.notifications.models import NotificationType
from apps.notifications.services import NotificationService


# ---------------------------------------------------------------------------
# Short codes (GryChat-compatible FNV-1a -> base36)
# ---------------------------------------------------------------------------
def _imul32(a: int, b: int) -> int:
    return (a * b) & 0xFFFFFFFF


class ShortCodeService:
    @staticmethod
    def derive(user_id: str, salt: str = "") -> str:
        input_str = f"{user_id}:{salt}" if salt else user_id
        hash_val = 0x811C9DC5
        for ch in input_str:
            hash_val ^= ord(ch)
            hash_val = _imul32(hash_val, 0x01000193)
        hash_val ^= hash_val >> 16
        hash_val = _imul32(hash_val, 0x85EBCA6B)
        hash_val ^= hash_val >> 13
        hash_val = _imul32(hash_val, 0xC2B2AE35)
        hash_val ^= hash_val >> 16

        digits = "0123456789abcdefghijklmnopqrstuvwxyz"
        number = hash_val % 1679616  # 36 ** 4
        code = "".join(
            digits[(number // (36 ** power)) % 36] for power in (3, 2, 1, 0)
        ).upper()
        return f"GRY-{code}"

    @staticmethod
    @transaction.atomic
    def get_or_create(user: User) -> ChatProfile:
        profile, created = ChatProfile.objects.select_for_update().get_or_create(
            user=user,
            defaults={
                "display_name": user.name,
                "short_code": ShortCodeService.derive(str(user.id)),
            },
        )
        if not created:
            return profile
        # Resolve short-code collisions (same retry contract as GryChat backend).
        for attempt in range(1, 11):
            if not ChatProfile.objects.filter(
                short_code=profile.short_code
            ).exclude(pk=profile.pk).exists():
                return profile
            profile.short_code = ShortCodeService.derive(str(user.id), str(attempt))
        profile.save(update_fields=["short_code"])
        return profile


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------
class ChatAuthorizationService:
    """Who may message whom (Tenant<->Manager, Tenant<->Support, Manager<->Support)."""

    @staticmethod
    def _tenant_leases_with_manager(tenant_user: User, manager: User) -> bool:
        return Lease.objects.filter(
            tenant__user=tenant_user,
            unit__property__manager=manager,
            status=LeaseStatus.ACTIVE,
        ).exists()

    @classmethod
    def can_message(cls, sender: User, receiver: User) -> bool:
        if sender.is_superuser or receiver.is_superuser:
            return True
        s_role, r_role = sender.role_name, receiver.role_name

        if s_role == RoleSlug.TENANT:
            if r_role == RoleSlug.SUPPORT_AGENT:
                return True
            if r_role == RoleSlug.PROPERTY_MANAGER:
                return cls._tenant_leases_with_manager(sender, receiver)
            return False

        if s_role == RoleSlug.SUPPORT_AGENT:
            return r_role in (RoleSlug.TENANT, RoleSlug.PROPERTY_MANAGER)

        if s_role == RoleSlug.PROPERTY_MANAGER:
            if r_role == RoleSlug.SUPPORT_AGENT:
                return True
            if r_role == RoleSlug.TENANT:
                return cls._tenant_leases_with_manager(receiver, sender)
            return False

        return False

    @staticmethod
    def assert_can_message(sender: User, receiver: User) -> None:
        if not ChatAuthorizationService.can_message(sender, receiver):
            raise PermissionDeniedError(
                "Messaging between these users is not permitted."
            )

    @staticmethod
    def resolve_peer(user: User, room_id: str) -> User:
        parts = room_participants(room_id)
        if str(user.id) not in parts:
            raise PermissionDeniedError("You are not a participant of this room.")
        peer_id = parts[0] if parts[1] == str(user.id) else parts[1]
        peer = User.objects.filter(id=peer_id).first()
        if peer is None:
            raise ResourceNotFound("Peer not found.")
        if not ChatAuthorizationService.can_message(user, peer):
            raise PermissionDeniedError("Messaging between these users is not permitted.")
        return peer


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------
def _peer_user(user: User, message: ChatMessage) -> User:
    return message.receiver if message.sender_id == user.id else message.sender


class ChatMessageService:
    VALID_TYPES = {t.value for t in MessageType}

    @staticmethod
    @transaction.atomic
    def send(
        sender: User,
        receiver_id: str,
        *,
        client_id: str = "",
        content: str = "",
        message_type: str = MessageType.TEXT,
        file_name: str = "",
        mime_type: str = "",
        attachment=None,
        attachment_size: Optional[int] = None,
        reply_to_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
    ) -> tuple[ChatMessage, bool]:
        """Create a message (idempotent via client_id). Returns (message, created)."""
        receiver = User.objects.filter(id=receiver_id).first()
        if receiver is None:
            raise ResourceNotFound("Receiver not found.")
        ChatAuthorizationService.assert_can_message(sender, receiver)

        if message_type not in ChatMessageService.VALID_TYPES:
            message_type = MessageType.TEXT
        if not content and attachment is None and message_type == MessageType.TEXT:
            raise ConflictError("Message content cannot be empty.")

        if client_id:
            existing = ChatMessage.objects.filter(
                client_id=client_id, sender=sender
            ).first()
            if existing:
                return existing, False

        room_id = derive_room_id(str(sender.id), str(receiver.id))

        reply_to = None
        reply_to_content = ""
        reply_to_sender = None
        if reply_to_id:
            reply_to = ChatMessage.objects.filter(id=reply_to_id).first()
            if reply_to and str(reply_to.sender_id) in room_participants(room_id):
                reply_to_content = reply_to.content[:512]
                reply_to_sender = reply_to.sender

        now = timezone.now()
        message = ChatMessage.objects.create(
            sender=sender,
            receiver=receiver,
            room_id=room_id,
            client_id=client_id,
            content=content,
            message_type=message_type,
            file_name=file_name,
            mime_type=mime_type,
            attachment=attachment,
            attachment_size=attachment_size,
            status=MessageStatus.SENT,
            server_timestamp=now,
            reply_to=reply_to,
            reply_to_content=reply_to_content,
            reply_to_sender=reply_to_sender,
            ticket_id=ticket_id,
        )
        NotificationService.notify(
            receiver,
            type=NotificationType.MESSAGE,
            title=f"New message from {sender.name}",
            message=(content or f"[{message_type}]")[:250],
            payload={
                "roomId": room_id,
                "messageId": str(message.id),
                "senderId": str(sender.id),
            },
        )
        return message, True

    @staticmethod
    def history(user: User, room_id: str, limit: int = 50) -> List[ChatMessage]:
        ChatAuthorizationService.resolve_peer(user, room_id)
        limit = min(max(limit, 1), 100)
        messages = (
            ChatMessage.objects.filter(room_id=room_id)
            .select_related("sender", "receiver", "reply_to", "reply_to_sender")
            .order_by("-created_at")[:limit]
        )
        return list(reversed(messages))

    @staticmethod
    def conversations(user: User) -> List[Dict[str, Any]]:
        """Aggregate the latest message + unread count per room (getConversations)."""
        rooms = (
            ChatMessage.objects.filter(models.Q(sender=user) | models.Q(receiver=user))
            .values_list("room_id", flat=True)
            .distinct()
        )
        result = []
        for room_id in rooms:
            last = (
                ChatMessage.objects.filter(room_id=room_id)
                .select_related("sender", "receiver")
                .order_by("-created_at")
                .first()
            )
            if last is None:
                continue
            peer = _peer_user(user, last)
            unread = ChatMessage.objects.filter(
                receiver=user, room_id=room_id, status=MessageStatus.SENT
            ).count()
            result.append(
                {
                    "roomId": room_id,
                    "peerId": str(peer.id) if peer else None,
                    "lastMessage": last,
                    "unreadCount": unread,
                    "lastActivity": last.created_at,
                }
            )
        result.sort(key=lambda item: item["lastActivity"], reverse=True)
        return result

    @staticmethod
    @transaction.atomic
    def mark_room_read(user: User, room_id: str) -> int:
        ChatAuthorizationService.resolve_peer(user, room_id)
        updated = ChatMessage.objects.filter(
            receiver=user, room_id=room_id, status=MessageStatus.SENT
        ).update(status=MessageStatus.READ)
        if updated:
            ChatProfile.objects.filter(user=user).update(is_online=True)
        return updated

    @staticmethod
    @transaction.atomic
    def toggle_reaction(
        user: User, message_id: str, emoji: str, action: str = "add"
    ) -> ChatMessage:
        message = ChatMessage.objects.filter(id=message_id).first()
        if message is None:
            raise ResourceNotFound("Message not found.")
        if str(user.id) not in message.participant_ids():
            raise PermissionDeniedError("You are not a participant of this message.")
        if not message.toggle_reaction(str(user.id), emoji[:16], action):
            return message
        message.save(update_fields=["reactions", "updated_at"])
        return message

    @staticmethod
    def mark_favorite(user: User, message_id: str, value: bool) -> ChatMessage:
        message = ChatMessage.objects.filter(id=message_id).first()
        if message is None:
            raise ResourceNotFound("Message not found.")
        if str(user.id) not in message.participant_ids():
            raise PermissionDeniedError("You are not a participant of this message.")
        message.is_favorite = value
        message.save(update_fields=["is_favorite", "updated_at"])
        return message


class ChatPresenceService:
    @classmethod
    def set_online(cls, user: User) -> ChatProfile:
        profile = ShortCodeService.get_or_create(user)
        ChatProfile.objects.filter(pk=profile.pk).update(
            is_online=True, last_seen_at=timezone.now()
        )
        profile.refresh_from_db()
        return profile

    @classmethod
    def set_offline(cls, user: User) -> None:
        ChatProfile.objects.filter(user=user).update(
            is_online=False, last_seen_at=timezone.now()
        )

    @staticmethod
    def search_users(user: User, query: str) -> List[Dict[str, Any]]:
        """Search staff/peers to start a conversation (searchUsers)."""
        q = query.strip()
        if len(q) < 2:
            return []
        matches = (
            User.objects.select_related("role", "chat_profile")
            .filter(
                models.Q(name__icontains=q)
                | models.Q(email__icontains=q)
                | models.Q(chat_profile__short_code__icontains=q)
            )
            .exclude(pk=user.pk)
        )[:20]
        results = []
        for candidate in matches:
            if not ChatAuthorizationService.can_message(user, candidate):
                continue
            profile = getattr(candidate, "chat_profile", None)
            results.append(
                {
                    "userId": str(candidate.id),
                    "displayName": candidate.name,
                    "email": candidate.email,
                    "role": candidate.role_name,
                    "shortCode": profile.short_code if profile else "",
                    "avatar": profile.avatar if profile else "",
                }
            )
        return results