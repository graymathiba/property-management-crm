"""Serializers for Leases, Invoices and Payments."""
from decimal import Decimal

from rest_framework import serializers

from apps.accounts.models import Tenant
from apps.accounts.serializers import TenantSerializer
from apps.leasing.models import (
    Invoice,
    Lease,
    Payment,
    PaymentMethod,
)
from apps.properties.models import Unit


class LeaseSerializer(serializers.ModelSerializer):
    tenant = TenantSerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(
        source="tenant", queryset=Tenant.objects.all(), write_only=True
    )
    unit_id = serializers.PrimaryKeyRelatedField(
        source="unit", queryset=Unit.objects.all(), write_only=True
    )
    unit_number = serializers.CharField(source="unit.unit_number", read_only=True)
    property_id = serializers.UUIDField(source="unit.property_id", read_only=True)
    property_name = serializers.CharField(source="unit.property.name", read_only=True)
    monthly_invoiced = serializers.SerializerMethodField()

    class Meta:
        model = Lease
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "unit_id",
            "unit_number",
            "property_id",
            "property_name",
            "start_date",
            "end_date",
            "rent_amount",
            "deposit_amount",
            "status",
            "agreement_document",
            "terms",
            "monthly_invoiced",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "status", "created_at", "updated_at")

    def get_monthly_invoiced(self, obj) -> Decimal:
        return obj.rent_amount

    def validate(self, attrs):
        attrs = super().validate(attrs)
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end <= start:
            raise serializers.ValidationError(
                {"end_date": "End date must be after the start date."}
            )
        return attrs


class InvoiceSerializer(serializers.ModelSerializer):
    tenant = TenantSerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(
        source="tenant", queryset=Tenant.objects.all(), write_only=True
    )
    lease_id = serializers.PrimaryKeyRelatedField(
        source="lease",
        queryset=Lease.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    amount_paid = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )
    balance = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = Invoice
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "lease",
            "lease_id",
            "amount",
            "amount_paid",
            "balance",
            "due_date",
            "status",
            "description",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "status", "lease", "created_at", "updated_at")


class PaymentSerializer(serializers.ModelSerializer):
    invoice_id = serializers.PrimaryKeyRelatedField(
        source="invoice", queryset=Invoice.objects.all(), write_only=True
    )
    tenant_name = serializers.CharField(source="invoice.tenant.user.name", read_only=True)

    class Meta:
        model = Payment
        fields = (
            "id",
            "invoice_id",
            "tenant_name",
            "amount",
            "payment_date",
            "reference",
            "gateway",
            "method",
            "status",
            "gateway_payload",
            "created_at",
        )
        read_only_fields = (
            "id",
            "payment_date",
            "gateway",
            "status",
            "gateway_payload",
            "created_at",
        )


class RecordPaymentSerializer(serializers.Serializer):
    """Staff recording a settled payment (cash / bank / mobile money)."""

    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    method = serializers.ChoiceField(choices=PaymentMethod.choices, default=PaymentMethod.OTHER)
    reference = serializers.CharField(required=False, allow_blank=True, max_length=128)
    gateway = serializers.CharField(required=False, allow_blank=True, max_length=50)


class CheckoutSerializer(serializers.Serializer):
    """Initialize a gateway checkout for an invoice balance."""

    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, min_value=Decimal("0.01")
    )
    method = serializers.ChoiceField(choices=PaymentMethod.choices, default=PaymentMethod.CARD)
    gateway = serializers.CharField(required=False, allow_blank=True, max_length=50)


class GenerateInvoicesSerializer(serializers.Serializer):
    through = serializers.DateField(
        required=False, help_text="Generate monthly invoices up to this date."
    )