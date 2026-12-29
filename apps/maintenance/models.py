"""Maintenance ticket and messaging models (MAINTENANCE_TICKETS, MESSAGES)."""
from django.conf import settings
from django.db import models

from apps.accounts.models import Tenant
from apps.core.models import TimeStampedModel
from apps.properties.models import Unit


class TicketPriority(models.TextChoices):
    LOW = "low", "Low"
    MEDIUM = "medium", "Medium"
    HIGH = "high", "High"
    URGENT = "urgent", "Urgent"


class TicketStatus(models.TextChoices):
    OPEN = "open", "Open"
    ASSIGNED = "assigned", "Assigned"
    IN_PROGRESS = "in_progress", "In Progress"
    RESOLVED = "resolved", "Resolved"
    CLOSED = "closed", "Closed"
    CANCELLED = "cancelled", "Cancelled"


class MaintenanceTicket(TimeStampedModel):
    """MAINTENANCE_TICKETS table. Reported by tenant, assigned to staff."""

    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="maintenance_tickets"
    )
    unit = models.ForeignKey(
        Unit, on_delete=models.PROTECT, related_name="maintenance_tickets"
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="assigned_tickets",
        null=True,
        blank=True,
    )
    title = models.CharField(max_length=255)
    description = models.TextField()
    priority = models.CharField(
        max_length=20,
        choices=TicketPriority.choices,
        default=TicketPriority.MEDIUM,
    )
    status = models.CharField(
        max_length=20, choices=TicketStatus.choices, default=TicketStatus.OPEN
    )
    photos = models.JSONField(default=list, blank=True)
    resolution_notes = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "maintenance_tickets"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["status", "priority"]),
            models.Index(fields=["tenant"]),
            models.Index(fields=["assigned_to"]),
        ]

    def __str__(self) -> str:
        return f"Ticket<{self.id} {self.title}>"


class Message(TimeStampedModel):
    """MESSAGES table. Chat between tenant/manager/support around a ticket."""

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_messages",
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="received_messages",
        null=True,
        blank=True,
        help_text="Optional recipient; ticket threads are multi-party.",
    )
    ticket = models.ForeignKey(
        MaintenanceTicket,
        on_delete=models.CASCADE,
        related_name="messages",
        null=True,
        blank=True,
    )
    content = models.TextField()
    attachments = models.JSONField(default=list, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "messages"
        ordering = ("created_at",)
        indexes = [models.Index(fields=["sender"]), models.Index(fields=["receiver"])]

    def __str__(self) -> str:
        return f"Message<{self.id}>"