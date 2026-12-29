"""Notification business logic: create deliveries across channels."""
from typing import Any, Dict, Optional

from django.utils import timezone

from apps.notifications.models import (
    Notification,
    NotificationChannel,
    NotificationType,
)


class NotificationService:
    @staticmethod
    def notify(
        user,
        type: str = NotificationType.ANNOUNCEMENT,
        title: str = "",
        message: str = "",
        channel: str = NotificationChannel.IN_APP,
        payload: Optional[Dict[str, Any]] = None,
        delivered: bool = True,
    ) -> Notification:
        return Notification.objects.create(
            user=user,
            type=type,
            channel=channel,
            title=title,
            message=message,
            payload=payload or {},
            delivered_at=timezone.now() if delivered else None,
        )

    @staticmethod
    def notify_many(
        users,
        type: str,
        title: str,
        message: str,
        payload: Optional[Dict[str, Any]] = None,
    ):
        created = []
        for user in users:
            created.append(
                NotificationService.notify(
                    user, type=type, title=title, message=message, payload=payload
                )
            )
        return created

    @staticmethod
    def mark_read(notification: Notification) -> Notification:
        notification.read_status = True
        notification.save(update_fields=["read_status", "updated_at"])
        return notification

    @staticmethod
    def mark_all_read(user) -> int:
        return Notification.objects.filter(
            user=user, read_status=False
        ).update(read_status=True, updated_at=timezone.now())