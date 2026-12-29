"""Appointment model (APPOINTMENTS) for inspections, viewings and maintenance visits."""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel
from apps.properties.models import Property, Unit


class AppointmentType(models.TextChoices):
    MAINTENANCE = "maintenance", "Maintenance Visit"
    INSPECTION = "inspection", "Property Inspection"
    VIEWING = "viewing", "Unit Viewing"
    MOVE_IN = "move_in", "Move-In"
    MOVE_OUT = "move_out", "Move-Out"


class AppointmentStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Scheduled"
    CONFIRMED = "confirmed", "Confirmed"
    IN_PROGRESS = "in_progress", "In Progress"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"
    NO_SHOW = "no_show", "No-Show"


class Appointment(TimeStampedModel):
    """APPOINTMENTS table. Ties staff, property and optionally a unit to a date."""

    property = models.ForeignKey(
        Property, on_delete=models.PROTECT, related_name="appointments"
    )
    unit = models.ForeignKey(
        Unit,
        on_delete=models.PROTECT,
        related_name="appointments",
        null=True,
        blank=True,
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="appointments",
    )
    title = models.CharField(max_length=255)
    type = models.CharField(
        max_length=20, choices=AppointmentType.choices, default=AppointmentType.VIEWING
    )
    date = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    notes = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=AppointmentStatus.choices,
        default=AppointmentStatus.SCHEDULED,
    )

    class Meta:
        db_table = "appointments"
        ordering = ("date",)
        indexes = [models.Index(fields=["assigned_to", "date"])]

    def __str__(self) -> str:
        return f"Appointment<{self.id} {self.title}>"