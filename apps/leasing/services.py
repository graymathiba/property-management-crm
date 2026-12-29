"""Business logic for Leases, Invoices and Payments.

Encapsulates role-scoped visibility, the invoice lifecycle (issue -> partial ->
paid / overdue), recurring monthly invoice generation, payment capture through a
gateway adapter, and notification fan-out on meaningful state changes.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import RoleSlug, Tenant
from apps.core.exceptions import ConflictError, PermissionDeniedError, ResourceNotFound
from apps.leasing.gateways import get_gateway
from apps.leasing.models import (
    Invoice,
    InvoiceStatus,
    Lease,
    LeaseStatus,
    Payment,
    PaymentMethod,
    PaymentStatus,
)
from apps.notifications.models import NotificationType
from apps.notifications.services import NotificationService
from apps.properties.models import Property, Unit, UnitStatus


def _add_months(anchor: date, months: int) -> date:
    month_index = anchor.month - 1 + months
    year = anchor.year + month_index // 12
    month = month_index % 12 + 1
    day = min(anchor.day, [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return date(year, month, day)


class LeaseService:
    @staticmethod
    def visible_queryset(user):
        qs = Lease.objects.select_related(
            "tenant__user", "unit__property"
        )
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return qs
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return qs.filter(unit__property__manager=user)
        if user.has_role(RoleSlug.TENANT):
            return qs.filter(tenant__user=user)
        return qs.none()

    @staticmethod
    def get_lease(user, lease_id: str) -> Lease:
        lease = LeaseService.visible_queryset(user).filter(id=lease_id).first()
        if lease is None:
            raise ResourceNotFound("Lease not found or not accessible.")
        return lease

    @staticmethod
    def can_manage(user, lease: Lease) -> bool:
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return True
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return lease.unit.property.manager_id == user.id
        return False

    @staticmethod
    def _assert_manager(user, lease: Lease) -> None:
        if not LeaseService.can_manage(user, lease):
            raise PermissionDeniedError(
                "You are not the manager of this lease's property."
            )

    @staticmethod
    @transaction.atomic
    def create_lease(user, payload: Dict[str, Any]) -> Lease:
        unit = payload.get("unit")
        if unit is None:
            raise ConflictError("A unit is required to create a lease.")
        # Managers may only create leases for their own units.
        if not user.is_superuser and not user.has_role(RoleSlug.SUPER_ADMIN):
            if unit.property.manager_id != user.id:
                raise PermissionDeniedError("You do not manage this unit's property.")
        # No overlapping active/draft lease for the same unit.
        overlap = Lease.objects.filter(
            unit=unit,
            status__in=[LeaseStatus.DRAFT, LeaseStatus.ACTIVE],
            start_date__lte=payload["end_date"],
            end_date__gte=payload["start_date"],
        ).exists()
        if overlap:
            raise ConflictError("The unit already has an overlapping lease.")
        lease = Lease.objects.create(**payload)
        unit.status = UnitStatus.OCCUPIED
        unit.save(update_fields=["status", "updated_at"])
        return lease

    @staticmethod
    @transaction.atomic
    def update_lease(user, lease: Lease, payload: Dict[str, Any]) -> Lease:
        LeaseService._assert_manager(user, lease)
        payload.pop("status", None)
        for field, value in payload.items():
            setattr(lease, field, value)
        lease.save()
        return lease

    @staticmethod
    @transaction.atomic
    def change_status(user, lease: Lease, status: str) -> Lease:
        LeaseService._assert_manager(user, lease)
        if status not in LeaseStatus.values:
            raise ConflictError(f"Unknown lease status: {status}")
        lease.status = status
        lease.save(update_fields=["status", "updated_at"])
        unit = lease.unit
        if status in (LeaseStatus.EXPIRED, LeaseStatus.TERMINATED):
            has_other = Lease.objects.filter(
                unit=unit, status=LeaseStatus.ACTIVE
            ).exists()
            if not has_other:
                unit.status = UnitStatus.VACANT
                unit.save(update_fields=["status", "updated_at"])
        elif status == LeaseStatus.ACTIVE:
            unit.status = UnitStatus.OCCUPIED
            unit.save(update_fields=["status", "updated_at"])
        return lease

    @staticmethod
    @transaction.atomic
    def renew(user, lease: Lease, months: int = 12, new_rent: Optional[Decimal] = None) -> Lease:
        LeaseService._assert_manager(user, lease)
        start = _add_months(lease.end_date, 1)
        end = _add_months(start, months) - timedelta(days=1)
        lease.status = LeaseStatus.RENEWED
        lease.save(update_fields=["status", "updated_at"])
        renewal = Lease.objects.create(
            tenant=lease.tenant,
            unit=lease.unit,
            start_date=start,
            end_date=end,
            rent_amount=new_rent if new_rent is not None else lease.rent_amount,
            deposit_amount=lease.deposit_amount,
            status=LeaseStatus.ACTIVE,
            terms=lease.terms,
        )
        lease.unit.status = UnitStatus.OCCUPIED
        lease.unit.save(update_fields=["status", "updated_at"])
        return renewal


class InvoiceService:
    @staticmethod
    def visible_queryset(user):
        qs = Invoice.objects.select_related("tenant__user", "lease__unit__property")
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return qs
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return qs.filter(lease__unit__property__manager=user)
        if user.has_role(RoleSlug.TENANT):
            return qs.filter(tenant__user=user)
        return qs.none()

    @staticmethod
    def get_invoice(user, invoice_id: str) -> Invoice:
        invoice = InvoiceService.visible_queryset(user).filter(id=invoice_id).first()
        if invoice is None:
            raise ResourceNotFound("Invoice not found or not accessible.")
        return invoice

    @staticmethod
    def can_manage(user, invoice: Invoice) -> bool:
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return True
        if user.has_role(RoleSlug.PROPERTY_MANAGER) and invoice.lease_id:
            return invoice.lease.unit.property.manager_id == user.id
        return False

    @staticmethod
    def recalculate(invoice: Invoice) -> Invoice:
        """Sync status with payments and the due date."""
        if invoice.status == InvoiceStatus.CANCELLED:
            return invoice
        paid = invoice.amount_paid
        today = timezone.localdate()
        if paid >= invoice.amount and invoice.amount > 0:
            new_status = InvoiceStatus.PAID
        elif paid > 0:
            new_status = InvoiceStatus.PARTIALLY_PAID
        elif invoice.due_date < today:
            new_status = InvoiceStatus.OVERDUE
        else:
            new_status = InvoiceStatus.ISSUED if invoice.status != InvoiceStatus.DRAFT else InvoiceStatus.DRAFT
        if invoice.status != new_status:
            invoice.status = new_status
            invoice.save(update_fields=["status", "updated_at"])
        return invoice

    @staticmethod
    @transaction.atomic
    def issue(invoice: Invoice) -> Invoice:
        if invoice.status == InvoiceStatus.DRAFT:
            invoice.status = InvoiceStatus.ISSUED
            invoice.save(update_fields=["status", "updated_at"])
        NotificationService.notify(
            invoice.tenant.user,
            type=NotificationType.INVOICE,
            title="New invoice issued",
            message=f"Invoice of {invoice.amount} due on {invoice.due_date}.",
            payload={"invoiceId": str(invoice.id), "amount": str(invoice.amount)},
        )
        return invoice

    @staticmethod
    @transaction.atomic
    def generate_monthly(
        user, lease: Lease, through: Optional[date] = None
    ) -> List[Invoice]:
        """Create one invoice per month of the lease term (idempotent)."""
        LeaseService._assert_manager(user, lease)
        through = through or min(lease.end_date, _add_months(timezone.localdate(), 1))
        created: List[Invoice] = []
        cursor = date(lease.start_date.year, lease.start_date.month, lease.start_date.day)
        while cursor <= through and cursor <= lease.end_date:
            due_date = cursor
            exists = Invoice.objects.filter(
                lease=lease, due_date=due_date
            ).exists()
            if not exists:
                invoice = Invoice.objects.create(
                    tenant=lease.tenant,
                    lease=lease,
                    amount=lease.rent_amount,
                    due_date=due_date,
                    status=InvoiceStatus.ISSUED,
                    description=f"Monthly rent for {due_date:%B %Y}",
                )
                created.append(invoice)
                NotificationService.notify(
                    lease.tenant.user,
                    type=NotificationType.INVOICE,
                    title="New invoice issued",
                    message=f"Rent of {invoice.amount} due on {invoice.due_date}.",
                    payload={"invoiceId": str(invoice.id)},
                )
            cursor = _add_months(cursor, 1)
        return created

    @staticmethod
    def refresh_overdue(queryset=None) -> int:
        """Flip past-due, unpaid invoices to OVERDUE (for a scheduled task)."""
        qs = queryset if queryset is not None else Invoice.objects.all()
        return qs.filter(
            status__in=[InvoiceStatus.ISSUED, InvoiceStatus.PARTIALLY_PAID],
            due_date__lt=timezone.localdate(),
        ).update(status=InvoiceStatus.OVERDUE, updated_at=timezone.now())


class PaymentService:
    @staticmethod
    def visible_queryset(user):
        qs = Payment.objects.select_related(
            "invoice__tenant__user", "invoice__lease__unit__property"
        )
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return qs
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return qs.filter(invoice__lease__unit__property__manager=user)
        if user.has_role(RoleSlug.TENANT):
            return qs.filter(invoice__tenant__user=user)
        return qs.none()

    @staticmethod
    def can_pay(user, invoice: Invoice) -> bool:
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return True
        if user.has_role(RoleSlug.TENANT):
            return invoice.tenant.user_id == user.id
        return InvoiceService.can_manage(user, invoice)

    @staticmethod
    def _assert_can_pay(user, invoice: Invoice) -> None:
        if not PaymentService.can_pay(user, invoice):
            raise PermissionDeniedError("You cannot pay this invoice.")

    @staticmethod
    @transaction.atomic
    def record_payment(
        user,
        invoice: Invoice,
        amount: Decimal,
        *,
        method: str = PaymentMethod.OTHER,
        reference: str = "",
        gateway: str = "manual",
        gateway_payload: Optional[Dict[str, Any]] = None,
    ) -> Payment:
        """Record a settled payment and sync the invoice status."""
        PaymentService._assert_can_pay(user, invoice)
        if invoice.status == InvoiceStatus.CANCELLED:
            raise ConflictError("Cannot pay a cancelled invoice.")
        balance = invoice.balance
        if balance <= 0:
            raise ConflictError("This invoice is already fully paid.")
        if amount > balance:
            raise ConflictError(
                f"Payment exceeds the outstanding balance of {balance}."
            )
        payment = Payment.objects.create(
            invoice=invoice,
            amount=amount,
            payment_date=timezone.now(),
            reference=reference or f"PMT-{timezone.now():%Y%m%d%H%M%S}",
            gateway=gateway,
            method=method,
            status=PaymentStatus.SUCCESS,
            gateway_payload=gateway_payload or {},
        )
        InvoiceService.recalculate(invoice)
        NotificationService.notify(
            invoice.tenant.user,
            type=NotificationType.PAYMENT,
            title="Payment received",
            message=f"We received {payment.amount}. Thank you.",
            payload={
                "invoiceId": str(invoice.id),
                "paymentId": str(payment.id),
                "balance": str(invoice.balance),
            },
        )
        return payment

    @staticmethod
    @transaction.atomic
    def initialize_checkout(
        user,
        invoice: Invoice,
        *,
        amount: Optional[Decimal] = None,
        method: str = PaymentMethod.CARD,
        gateway: str = "stripe",
    ) -> Dict[str, Any]:
        """Create a PENDING payment intent through the gateway."""
        PaymentService._assert_can_pay(user, invoice)
        balance = invoice.balance
        if balance <= 0:
            raise ConflictError("This invoice is already fully paid.")
        amount = amount or balance
        if amount > balance:
            raise ConflictError(f"Amount exceeds the outstanding balance of {balance}.")
        reference = f"PMT-{timezone.now():%Y%m%d%H%M%S}-{str(invoice.id)[:8]}"
        adapter = get_gateway(gateway)
        intent = adapter.initialize(
            invoice_id=str(invoice.id),
            amount=amount,
            currency="USD",
            reference=reference,
        )
        payment = Payment.objects.create(
            invoice=invoice,
            amount=amount,
            payment_date=timezone.now(),
            reference=reference,
            gateway=adapter.name,
            method=method,
            status=PaymentStatus.PENDING,
            gateway_payload=intent,
        )
        return {"paymentId": str(payment.id), "checkout": intent}

    @staticmethod
    @transaction.atomic
    def confirm_gateway_payment(reference: str, payload: Dict[str, Any]) -> Payment:
        """Webhook callback: settle a pending payment if the gateway verified it."""
        payment = Payment.objects.filter(reference=reference).first()
        if payment is None:
            raise ResourceNotFound("Payment reference not found.")
        adapter = get_gateway(payment.gateway)
        if not adapter.verify(payload):
            payment.status = PaymentStatus.FAILED
            payment.gateway_payload = {**payment.gateway_payload, "callback": payload}
            payment.save(update_fields=["status", "gateway_payload", "updated_at"])
            raise ConflictError("Gateway did not confirm the payment.")
        if payment.status != PaymentStatus.SUCCESS:
            payment.status = PaymentStatus.SUCCESS
            payment.gateway_payload = {**payment.gateway_payload, "callback": payload}
            payment.save(update_fields=["status", "gateway_payload", "updated_at"])
            InvoiceService.recalculate(payment.invoice)
            NotificationService.notify(
                payment.invoice.tenant.user,
                type=NotificationType.PAYMENT,
                title="Payment confirmed",
                message=f"Your payment of {payment.amount} was confirmed.",
                payload={"invoiceId": str(payment.invoice_id), "paymentId": str(payment.id)},
            )
        return payment