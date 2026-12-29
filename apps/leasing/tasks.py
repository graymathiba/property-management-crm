"""Scheduled jobs for leases, invoices and payments.

Each job is idempotent and safe to run repeatedly. They are invoked by Celery
beat (see ``config/celery.py``) or manually via ``task.delay()`` / a shell.
"""
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.leasing.models import Invoice, InvoiceStatus, Lease, LeaseStatus
from apps.notifications.models import NotificationType
from apps.notifications.services import NotificationService
from apps.properties.models import UnitStatus


@shared_task
def mark_expired_leases() -> int:
    """Flip active leases past their end date to EXPIRED and free their units."""
    today = timezone.localdate()
    expired = 0
    for lease in Lease.objects.select_related("unit", "tenant__user").filter(
        status=LeaseStatus.ACTIVE, end_date__lt=today
    ):
        lease.status = LeaseStatus.EXPIRED
        lease.save(update_fields=["status", "updated_at"])
        unit = lease.unit
        still_active = Lease.objects.filter(
            unit=unit, status=LeaseStatus.ACTIVE
        ).exists()
        if not still_active:
            unit.status = UnitStatus.VACANT
            unit.save(update_fields=["status", "updated_at"])
        NotificationService.notify(
            lease.tenant.user,
            type=NotificationType.LEASE_EXPIRY,
            title="Lease ended",
            message=f"Your lease for unit {unit.unit_number} ended on {lease.end_date}.",
            payload={"leaseId": str(lease.id), "unitId": str(unit.id)},
        )
        expired += 1
    return expired


@shared_task
def refresh_overdue_invoices() -> int:
    """Mark past-due, unpaid invoices as OVERDUE."""
    from apps.leasing.services import InvoiceService

    return InvoiceService.refresh_overdue()


@shared_task
def send_lease_expiry_alerts(days: int = 30) -> int:
    """Warn managers (and tenants) about active leases expiring within ``days``."""
    today = timezone.localdate()
    horizon = today + timedelta(days=days)
    alerts = 0
    qs = Lease.objects.select_related("unit__property__manager", "tenant__user").filter(
        status=LeaseStatus.ACTIVE,
        end_date__gte=today,
        end_date__lte=horizon,
    )
    for lease in qs:
        days_left = (lease.end_date - today).days
        message = (
            f"Lease for unit {lease.unit.unit_number} expires in "
            f"{days_left} day(s) on {lease.end_date}."
        )
        payload = {"leaseId": str(lease.id), "endDate": str(lease.end_date)}
        manager = lease.unit.property.manager
        if manager is not None:
            NotificationService.notify(
                manager,
                type=NotificationType.LEASE_EXPIRY,
                title="Lease expiring soon",
                message=message,
                payload=payload,
            )
        NotificationService.notify(
            lease.tenant.user,
            type=NotificationType.LEASE_EXPIRY,
            title="Your lease is expiring soon",
            message=message,
            payload=payload,
        )
        alerts += 1
    return alerts


@shared_task
def send_rent_reminders(days_ahead: int = 3) -> int:
    """Remind tenants of unpaid invoices due within ``days_ahead``."""
    today = timezone.localdate()
    horizon = today + timedelta(days=days_ahead)
    reminders = 0
    qs = Invoice.objects.select_related("tenant__user").filter(
        status__in=[InvoiceStatus.ISSUED, InvoiceStatus.PARTIALLY_PAID],
        due_date__gte=today,
        due_date__lte=horizon,
    )
    for invoice in qs:
        balance = invoice.balance
        if balance <= 0:
            continue
        NotificationService.notify(
            invoice.tenant.user,
            type=NotificationType.RENT_REMINDER,
            title="Rent due soon",
            message=f"Your outstanding balance of {balance} is due on {invoice.due_date}.",
            payload={"invoiceId": str(invoice.id), "balance": str(balance)},
        )
        reminders += 1
    return reminders
