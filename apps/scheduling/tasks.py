"""Scheduled jobs for appointments."""
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.notifications.models import NotificationType
from apps.notifications.services import NotificationService
from apps.scheduling.models import Appointment, AppointmentStatus


@shared_task
def send_appointment_reminders(hours_ahead: int = 24) -> int:
    """Notify assignees about appointments starting within ``hours_ahead``."""
    now = timezone.now()
    horizon = now + timedelta(hours=hours_ahead)
    reminders = 0
    qs = Appointment.objects.select_related("assigned_to").filter(
        status__in=[AppointmentStatus.SCHEDULED, AppointmentStatus.CONFIRMED],
        date__gte=now,
        date__lte=horizon,
    )
    for appointment in qs:
        NotificationService.notify(
            appointment.assigned_to,
            type=NotificationType.APPOINTMENT,
            title="Upcoming appointment",
            message=f"'{appointment.title}' on {timezone.localtime(appointment.date):%Y-%m-%d %H:%M}.",
            payload={"appointmentId": str(appointment.id)},
        )
        reminders += 1
    return reminders
