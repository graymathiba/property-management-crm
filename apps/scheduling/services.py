"""Appointment scheduling: availability checks and lifecycle.

Appointments belong to a property (optionally a unit) and are assigned to a
staff member. Availability is enforced per assignee: two blocking
(scheduled/confirmed) appointments may never overlap in time.
"""
from datetime import date as date_cls
from datetime import datetime, time, timedelta
from typing import Any, Dict, Optional

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import RoleSlug, User
from apps.core.exceptions import (
    ConflictError,
    PermissionDeniedError,
    ResourceNotFound,
)
from apps.leasing.models import Lease, LeaseStatus
from apps.notifications.models import NotificationType
from apps.notifications.services import NotificationService
from apps.scheduling.models import Appointment, AppointmentStatus

# Statuses that still occupy the calendar (block availability).
BLOCKING_STATUSES = (AppointmentStatus.SCHEDULED, AppointmentStatus.CONFIRMED)

STATUS_TRANSITIONS = {
    AppointmentStatus.SCHEDULED: {
        AppointmentStatus.CONFIRMED,
        AppointmentStatus.CANCELLED,
    },
    AppointmentStatus.CONFIRMED: {
        AppointmentStatus.COMPLETED,
        AppointmentStatus.CANCELLED,
        AppointmentStatus.NO_SHOW,
    },
    AppointmentStatus.COMPLETED: set(),
    AppointmentStatus.CANCELLED: {AppointmentStatus.SCHEDULED},
    AppointmentStatus.NO_SHOW: {AppointmentStatus.SCHEDULED},
}


class AppointmentService:
    # ------------------------------------------------------------------ scope
    @staticmethod
    def visible_queryset(user):
        qs = Appointment.objects.select_related(
            "property__manager", "unit", "assigned_to"
        )
        if user.is_superuser or user.has_role(
            RoleSlug.SUPER_ADMIN, RoleSlug.SUPPORT_AGENT
        ):
            return qs
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return qs.filter(property__manager=user)
        if user.has_role(RoleSlug.TENANT):
            unit_ids = Lease.objects.filter(
                tenant__user=user, status=LeaseStatus.ACTIVE
            ).values_list("unit_id", flat=True)
            return qs.filter(unit_id__in=unit_ids)
        return qs.filter(assigned_to=user)

    @staticmethod
    def get_appointment(user, appointment_id) -> Appointment:
        appt = (
            AppointmentService.visible_queryset(user)
            .filter(id=appointment_id)
            .first()
        )
        if appt is None:
            raise ResourceNotFound("Appointment not found or not accessible.")
        return appt

    @staticmethod
    def can_manage(user, appt: Appointment) -> bool:
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return True
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return appt.property.manager_id == user.id
        if user.has_role(RoleSlug.SUPPORT_AGENT):
            return True
        return appt.assigned_to_id == user.id

    # ------------------------------------------------------------ availability
    @staticmethod
    def _end_of(appt: Appointment) -> datetime:
        return appt.date + timedelta(minutes=appt.duration_minutes or 30)

    @staticmethod
    def conflicts(
        assignee: User, start: datetime, duration: Optional[int] = None, exclude_id=None
    ) -> Optional[Appointment]:
        """First blocking appointment for ``assignee`` overlapping the slot."""
        duration = duration or 30
        end = start + timedelta(minutes=duration)
        window_start = start - timedelta(days=1)
        qs = Appointment.objects.filter(
            assigned_to=assignee,
            date__gte=window_start,
            date__lt=end,
            status__in=BLOCKING_STATUSES,
        )
        if exclude_id:
            qs = qs.exclude(id=exclude_id)
        for appt in qs:
            if appt.date < end and AppointmentService._end_of(appt) > start:
                return appt
        return None

    @staticmethod
    def assert_available(
        assignee: User,
        start: datetime,
        duration: Optional[int],
        exclude_id=None,
    ) -> None:
        conflict = AppointmentService.conflicts(
            assignee, start, duration, exclude_id
        )
        if conflict is not None:
            conflict_end = AppointmentService._end_of(conflict)
            raise ConflictError(
                f"{assignee.name} already has '{conflict.title}' from "
                f"{timezone.localtime(conflict.date):%Y-%m-%d %H:%M} to "
                f"{timezone.localtime(conflict_end):%H:%M}."
            )

    @staticmethod
    def agenda(user, start, end, assignee_id=None):
        qs = AppointmentService.visible_queryset(user).filter(
            date__gte=start, date__lte=end
        )
        if assignee_id:
            qs = qs.filter(assigned_to_id=assignee_id)
        return qs.order_by("date")

    @staticmethod
    def day_rows(assignee, day: date_cls):
        lo = timezone.make_aware(datetime.combine(day, time.min))
        hi = lo + timedelta(days=1)
        return Appointment.objects.filter(
            assigned_to=assignee, date__gte=lo, date__lt=hi
        ).order_by("date")

    @staticmethod
    def busy_slots(assignee, day: date_cls) -> list[Dict[str, Any]]:
        return [
            {
                "id": str(appt.id),
                "start": appt.date.isoformat(),
                "end": AppointmentService._end_of(appt).isoformat(),
                "title": appt.title,
                "status": appt.status,
            }
            for appt in AppointmentService.day_rows(assignee, day)
            if appt.status in BLOCKING_STATUSES
        ]

    # ---------------------------------------------------------------- writes
    @staticmethod
    def _validate_assignee(assignee: Optional[User]) -> None:
        if assignee is None:
            raise ConflictError("An assignee is required.")
        if not (
            assignee.is_superuser
            or assignee.has_role(RoleSlug.PROPERTY_MANAGER, RoleSlug.SUPPORT_AGENT)
        ):
            raise ConflictError(
                "Appointments can only be assigned to managers or support agents."
            )

    @staticmethod
    def _assert_property_authority(user, property_) -> None:
        if not (
            user.is_superuser
            or user.has_role(RoleSlug.SUPER_ADMIN)
            or property_.manager_id == user.id
        ):
            raise PermissionDeniedError("You do not manage this property.")

    @staticmethod
    @transaction.atomic
    def create(user, payload: Dict[str, Any]) -> Appointment:
        property_ = payload["property"]
        AppointmentService._assert_property_authority(user, property_)

        assignee = payload.pop("assignee")
        AppointmentService._validate_assignee(assignee)

        unit = payload.get("unit")
        if unit and unit.property_id != property_.id:
            raise ConflictError("The unit does not belong to this property.")

        start = payload["date"]
        duration = payload.get("duration_minutes") or 30
        AppointmentService.assert_available(assignee, start, duration)

        appt = Appointment.objects.create(assigned_to=assignee, **payload)
        AppointmentService._notify_created(appt)
        return appt

    @staticmethod
    @transaction.atomic
    def update(user, appt: Appointment, payload: Dict[str, Any]) -> Appointment:
        if not AppointmentService.can_manage(user, appt):
            raise PermissionDeniedError("You cannot edit this appointment.")

        assignee = payload.get("assignee", appt.assigned_to)
        if "assignee" in payload:
            AppointmentService._validate_assignee(assignee)

        unit = payload.get("unit", appt.unit)
        if unit and unit.property_id != appt.property_id:
            raise ConflictError("The unit does not belong to this property.")

        start = payload.get("date", appt.date)
        duration = payload.get("duration_minutes", appt.duration_minutes)
        if (
            assignee.id != appt.assigned_to_id
            or start != appt.date
            or duration != appt.duration_minutes
        ):
            AppointmentService.assert_available(
                assignee, start, duration, exclude_id=appt.id
            )

        previous_assignee_id = appt.assigned_to_id
        previous_date = appt.date
        field_map = {"assignee": "assigned_to"}
        for field in (
            "unit",
            "assignee",
            "title",
            "type",
            "date",
            "duration_minutes",
            "notes",
        ):
            if field in payload:
                setattr(appt, field_map.get(field, field), payload[field])
        appt.save()

        if (
            assignee.id != previous_assignee_id
            or start != previous_date
        ):
            AppointmentService._notify_rescheduled(appt)
        return appt

    @staticmethod
    @transaction.atomic
    def change_status(user, appt: Appointment, status: str) -> Appointment:
        if status not in AppointmentStatus.values:
            raise ConflictError(f"Unknown appointment status: {status}")
        if not AppointmentService.can_manage(user, appt):
            raise PermissionDeniedError(
                "You cannot change this appointment's status."
            )
        if status != appt.status and status not in STATUS_TRANSITIONS.get(
            appt.status, set()
        ):
            raise ConflictError(
                f"Cannot move appointment from '{appt.status}' to '{status}'."
            )
        appt.status = status
        appt.save(update_fields=["status", "updated_at"])
        AppointmentService._notify_status(appt)
        return appt

    @staticmethod
    @transaction.atomic
    def reschedule(
        user,
        appt: Appointment,
        new_date: datetime,
        duration: Optional[int] = None,
    ) -> Appointment:
        if not AppointmentService.can_manage(user, appt):
            raise PermissionDeniedError("You cannot reschedule this appointment.")
        duration = duration or appt.duration_minutes
        AppointmentService.assert_available(
            appt.assigned_to, new_date, duration, exclude_id=appt.id
        )
        appt.date = new_date
        appt.duration_minutes = duration
        if appt.status in (AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW):
            appt.status = AppointmentStatus.SCHEDULED
        appt.save()
        AppointmentService._notify_rescheduled(appt)
        return appt

    # --------------------------------------------------------------- helpers
    @staticmethod
    def tenant_for(appt: Appointment) -> Optional[User]:
        if not appt.unit_id:
            return None
        lease = (
            Lease.objects.filter(unit_id=appt.unit_id, status=LeaseStatus.ACTIVE)
            .select_related("tenant__user")
            .first()
        )
        return lease.tenant.user if lease else None

    @staticmethod
    def _notify_created(appt: Appointment) -> None:
        when = timezone.localtime(appt.date).strftime("%Y-%m-%d %H:%M")
        NotificationService.notify(
            appt.assigned_to,
            type=NotificationType.APPOINTMENT,
            title="New appointment assigned",
            message=f"{appt.title} on {when}",
            payload={"appointmentId": str(appt.id), "date": appt.date.isoformat()},
        )
        tenant = AppointmentService.tenant_for(appt)
        if tenant:
            NotificationService.notify(
                tenant,
                type=NotificationType.APPOINTMENT,
                title="Appointment scheduled",
                message=f"{appt.title} on {when}",
                payload={"appointmentId": str(appt.id)},
            )

    @staticmethod
    def _notify_rescheduled(appt: Appointment) -> None:
        when = timezone.localtime(appt.date).strftime("%Y-%m-%d %H:%M")
        recipients = [appt.assigned_to]
        tenant = AppointmentService.tenant_for(appt)
        if tenant:
            recipients.append(tenant)
        for recipient in recipients:
            NotificationService.notify(
                recipient,
                type=NotificationType.APPOINTMENT,
                title="Appointment rescheduled",
                message=f"{appt.title} moved to {when}",
                payload={"appointmentId": str(appt.id), "date": appt.date.isoformat()},
            )

    @staticmethod
    def _notify_status(appt: Appointment) -> None:
        recipients = [appt.assigned_to]
        tenant = AppointmentService.tenant_for(appt)
        if tenant:
            recipients.append(tenant)
        for recipient in recipients:
            NotificationService.notify(
                recipient,
                type=NotificationType.APPOINTMENT,
                title=f"Appointment {appt.get_status_display().lower()}",
                message=appt.title,
                payload={"appointmentId": str(appt.id), "status": appt.status},
            )