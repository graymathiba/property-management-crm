"""Notification model (NOTIFICATIONS) for in-app, email, SMS and push alerts."""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class NotificationType(models.TextChoices):
    INVOICE = "invoice", "Invoice"
    RENT_REMINDER = "rent_reminder", "Rent Reminder"
    LEASE_EXPIRY = "lease_expiry", "Lease Expiry"
    MAINTENANCE = "maintenance", "Maintenance"
    MESSAGE = "message", "Message"
    APPOINTMENT = "appointment", "Appointment"
    ANNOUNCEMENT = "announcement", "System Announcement"
    PAYMENT = "payment", "Payment"


class NotificationChannel(models.TextChoices):
    EMAIL = "email", "Email"
    SMS = "sms", "SMS"
    PUSH = "push", "Push"
    IN_APP = "in_app", "In-App"


class Notification(TimeStampedModel):
    """NOTIFICATIONS table. One row per (user, channel) delivery."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    type = models.CharField(
        max_length=30, choices=NotificationType.choices, default=NotificationType.ANNOUNCEMENT
    )
    channel = models.CharField(
        max_length=20,
        choices=NotificationChannel.choices,
        default=NotificationChannel.IN_APP,
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    payload = models.JSONField(default=dict, blank=True)
    read_status = models.BooleanField(default=False, db_index=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notifications"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["user", "read_status"])]

    def __str__(self) -> str:
        return f"Notification<{self.id} {self.type}>"