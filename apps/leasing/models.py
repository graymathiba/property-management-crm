"""Lease, Invoice and Payment models (LEASES, INVOICES, PAYMENTS)."""
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.accounts.models import Tenant
from apps.core.models import TimeStampedModel
from apps.properties.models import Unit


class LeaseStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    ACTIVE = "active", "Active"
    EXPIRED = "expired", "Expired"
    TERMINATED = "terminated", "Terminated"
    RENEWED = "renewed", "Renewed"


class Lease(TimeStampedModel):
    """LEASES table. Binds a tenant to a unit for a term; generates invoices."""

    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="leases"
    )
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="leases")
    start_date = models.DateField()
    end_date = models.DateField()
    rent_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    deposit_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    status = models.CharField(
        max_length=20, choices=LeaseStatus.choices, default=LeaseStatus.DRAFT
    )
    agreement_document = models.FileField(
        upload_to="leases/agreements/", null=True, blank=True
    )
    terms = models.TextField(blank=True)

    class Meta:
        db_table = "leases"
        ordering = ("-start_date",)
        indexes = [
            models.Index(fields=["unit", "status"]),
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["end_date"]),
        ]

    def __str__(self) -> str:
        return f"Lease<{self.tenant_id}:{self.unit_id}>"


class InvoiceStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    ISSUED = "issued", "Issued"
    PARTIALLY_PAID = "partially_paid", "Partially Paid"
    PAID = "paid", "Paid"
    OVERDUE = "overdue", "Overdue"
    CANCELLED = "cancelled", "Cancelled"


class Invoice(TimeStampedModel):
    """INVOICES table. Rent/other charges owed by a tenant for a lease."""

    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="invoices"
    )
    lease = models.ForeignKey(
        Lease, on_delete=models.PROTECT, related_name="invoices", null=True, blank=True
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    due_date = models.DateField()
    status = models.CharField(
        max_length=20, choices=InvoiceStatus.choices, default=InvoiceStatus.DRAFT
    )
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "invoices"
        ordering = ("-due_date",)
        indexes = [models.Index(fields=["status", "due_date"])]

    def __str__(self) -> str:
        return f"Invoice<{self.id} {self.amount}>"

    @property
    def amount_paid(self) -> Decimal:
        return sum(
            (p.amount for p in self.payments.filter(status=PaymentStatus.SUCCESS)),
            Decimal("0.00"),
        )

    @property
    def balance(self) -> Decimal:
        return self.amount - self.amount_paid


class PaymentStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SUCCESS = "success", "Success"
    FAILED = "failed", "Failed"
    REFUNDED = "refunded", "Refunded"


class PaymentMethod(models.TextChoices):
    CARD = "card", "Card"
    BANK_TRANSFER = "bank_transfer", "Bank Transfer"
    MOBILE_MONEY = "mobile_money", "Mobile Money"
    CASH = "cash", "Cash"
    OTHER = "other", "Other"


class Payment(TimeStampedModel):
    """PAYMENTS table. Settles an invoice through a payment gateway/manual entry."""

    invoice = models.ForeignKey(
        Invoice, on_delete=models.PROTECT, related_name="payments"
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    payment_date = models.DateTimeField()
    reference = models.CharField(max_length=128, blank=True, db_index=True)
    gateway = models.CharField(max_length=50, blank=True)
    method = models.CharField(
        max_length=20, choices=PaymentMethod.choices, default=PaymentMethod.OTHER
    )
    status = models.CharField(
        max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.PENDING
    )
    gateway_payload = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "payments"
        ordering = ("-payment_date",)
        indexes = [models.Index(fields=["status", "payment_date"])]

    def __str__(self) -> str:
        return f"Payment<{self.id} {self.amount}>"
