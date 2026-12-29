"""Reporting & analytics service.

Read-only aggregations computed across the domain apps. Every entry point is
role-scoped: super admins and support agents see the whole portfolio, property
managers see only the properties they manage, and tenants see only their own
leasing/invoice data.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from django.db.models import (
    Avg,
    Count,
    DecimalField,
    DurationField,
    ExpressionWrapper,
    F,
    Q,
    Sum,
)
from django.db.models.functions import Coalesce, TruncDate, TruncMonth, TruncWeek
from django.utils import timezone

from apps.accounts.models import RoleSlug, Tenant
from apps.leasing.models import (
    Invoice,
    InvoiceStatus,
    Lease,
    LeaseStatus,
    Payment,
    PaymentStatus,
)
from apps.maintenance.models import MaintenanceTicket, TicketPriority, TicketStatus
from apps.properties.models import Property, Unit, UnitStatus
from apps.scheduling.models import Appointment, AppointmentStatus

MONEY = Decimal("0.00")
CLOSED_TICKET_STATUSES = (
    TicketStatus.RESOLVED,
    TicketStatus.CLOSED,
    TicketStatus.CANCELLED,
)
OPEN_PAYABLE_EXCLUDE = (InvoiceStatus.PAID, InvoiceStatus.CANCELLED)
TRUNC = {"day": TruncDate, "week": TruncWeek, "month": TruncMonth}
AGE_BUCKETS = (
    ("current", "Not yet due"),
    ("1-30", "1-30 days"),
    ("31-60", "31-60 days"),
    ("61-90", "61-90 days"),
    ("90+", "90+ days"),
)


def _sum(queryset, field: str = "amount") -> Decimal:
    return queryset.aggregate(total=Sum(field))["total"] or MONEY


class ReportingService:
    # ------------------------------------------------------------------ scope
    @staticmethod
    def scoped_property_ids(user) -> Optional[List]:
        """``None`` means global scope (all properties)."""
        if user.is_superuser or user.has_role(
            RoleSlug.SUPER_ADMIN, RoleSlug.SUPPORT_AGENT
        ):
            return None
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return list(
                Property.objects.filter(manager=user, is_deleted=False).values_list(
                    "id", flat=True
                )
            )
        if user.has_role(RoleSlug.TENANT):
            return list(
                Property.objects.filter(
                    units__leases__tenant__user=user, is_deleted=False
                )
                .distinct()
                .values_list("id", flat=True)
            )
        return []

    @staticmethod
    def _scoped(queryset, ids: Optional[List], path: str):
        if ids is None:
            return queryset
        return queryset.filter(**{f"{path}__in": ids})

    @staticmethod
    def _bundle(user) -> Dict[str, Any]:
        ids = ReportingService.scoped_property_ids(user)
        return {
            "ids": ids,
            "properties": ReportingService._scoped(
                Property.objects.filter(is_deleted=False), ids, "id"
            ),
            "units": ReportingService._scoped(Unit.objects.all(), ids, "property_id"),
            "leases": ReportingService._scoped(
                Lease.objects.all(), ids, "unit__property_id"
            ),
            "invoices": ReportingService._scoped(
                Invoice.objects.all(), ids, "lease__unit__property_id"
            ),
            "payments": ReportingService._scoped(
                Payment.objects.all(), ids, "invoice__lease__unit__property_id"
            ),
            "tickets": ReportingService._scoped(
                MaintenanceTicket.objects.all(), ids, "unit__property_id"
            ),
            "appointments": ReportingService._scoped(
                Appointment.objects.all(), ids, "property_id"
            ),
            "tenants": (
                Tenant.objects.all()
                if ids is None
                else Tenant.objects.filter(
                    leases__unit__property_id__in=ids
                ).distinct()
            ),
        }

    @staticmethod
    def _counts_by(queryset, field: str) -> Dict[str, int]:
        return {
            row[field]: row["c"]
            for row in queryset.values(field).annotate(c=Count("id"))
        }

    # --------------------------------------------------------------- dashboard
    @staticmethod
    def dashboard(user) -> Dict[str, Any]:
        b = ReportingService._bundle(user)
        units = b["units"]
        total_units = units.count()
        occupied = units.filter(status=UnitStatus.OCCUPIED).count()
        vacant = units.filter(status=UnitStatus.VACANT).count()
        in_maintenance = units.filter(status=UnitStatus.MAINTENANCE).count()

        open_invoices = b["invoices"].exclude(status__in=OPEN_PAYABLE_EXCLUDE)
        billed = _sum(open_invoices)
        collected_against_open = _sum(
            Payment.objects.filter(
                invoice__in=open_invoices, status=PaymentStatus.SUCCESS
            )
        )
        outstanding = billed - collected_against_open

        total_collected = _sum(b["payments"].filter(status=PaymentStatus.SUCCESS))
        month_start = timezone.now().replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        collected_this_month = _sum(
            b["payments"].filter(
                status=PaymentStatus.SUCCESS, payment_date__gte=month_start
            )
        )

        tickets = b["tickets"]
        open_tickets = tickets.exclude(status__in=CLOSED_TICKET_STATUSES)
        now = timezone.now()

        return {
            "properties": b["properties"].count(),
            "units": total_units,
            "tenants": b["tenants"].count(),
            "occupancy": {
                "total_units": total_units,
                "occupied": occupied,
                "vacant": vacant,
                "maintenance": in_maintenance,
                "occupancy_rate": (
                    round(occupied / total_units, 4) if total_units else 0.0
                ),
            },
            "leases": ReportingService._counts_by(b["leases"], "status"),
            "invoices": {
                "billed": billed,
                "collected": collected_against_open,
                "outstanding": outstanding,
            },
            "collected_total": total_collected,
            "collected_this_month": collected_this_month,
            "maintenance": {
                "open": open_tickets.count(),
                "resolved": tickets.filter(
                    status__in=(TicketStatus.RESOLVED, TicketStatus.CLOSED)
                ).count(),
                "urgent_open": open_tickets.filter(
                    priority=TicketPriority.URGENT
                ).count(),
            },
            "appointments": {
                "upcoming": b["appointments"]
                .filter(
                    date__gte=now,
                    status__in=(
                        AppointmentStatus.SCHEDULED,
                        AppointmentStatus.CONFIRMED,
                    ),
                )
                .count(),
            },
        }

    # --------------------------------------------------------------- occupancy
    @staticmethod
    def occupancy(user) -> Dict[str, Any]:
        b = ReportingService._bundle(user)
        rows = (
            b["properties"]
            .annotate(
                total_units=Count("units"),
                occupied=Count(
                    "units", filter=Q(units__status=UnitStatus.OCCUPIED)
                ),
                vacant=Count("units", filter=Q(units__status=UnitStatus.VACANT)),
                in_maintenance=Count(
                    "units", filter=Q(units__status=UnitStatus.MAINTENANCE)
                ),
            )
            .order_by("name")
        )

        items = []
        totals = {"total_units": 0, "occupied": 0, "vacant": 0}
        for prop in rows:
            rate = (
                round(prop.occupied / prop.total_units, 4)
                if prop.total_units
                else 0.0
            )
            items.append(
                {
                    "property_id": prop.id,
                    "property_name": prop.name,
                    "total_units": prop.total_units,
                    "occupied": prop.occupied,
                    "vacant": prop.vacant,
                    "maintenance": prop.in_maintenance,
                    "occupancy_rate": rate,
                }
            )
            totals["total_units"] += prop.total_units
            totals["occupied"] += prop.occupied
            totals["vacant"] += prop.vacant
        totals["occupancy_rate"] = (
            round(totals["occupied"] / totals["total_units"], 4)
            if totals["total_units"]
            else 0.0
        )
        return {"totals": totals, "items": items}

    # ---------------------------------------------------------------- revenue
    @staticmethod
    def revenue(
        user, start: Optional[date] = None, end: Optional[date] = None, interval: str = "day"
    ) -> Dict[str, Any]:
        if interval not in TRUNC:
            interval = "day"
        b = ReportingService._bundle(user)
        payments = b["payments"].filter(status=PaymentStatus.SUCCESS)
        if start:
            payments = payments.filter(payment_date__date__gte=start)
        if end:
            payments = payments.filter(payment_date__date__lte=end)

        trunc = TRUNC[interval]
        points = [
            {"period": row["period"], "amount": row["amount"]}
            for row in payments.annotate(period=trunc("payment_date"))
            .values("period")
            .annotate(amount=Sum("amount"))
            .order_by("period")
        ]
        by_method = {
            row["method"]: row["amount"]
            for row in payments.values("method").annotate(amount=Sum("amount"))
        }
        return {
            "start": start,
            "end": end,
            "interval": interval,
            "total": _sum(payments),
            "points": points,
            "by_method": by_method,
        }

    # ---------------------------------------------------------------- arrears
    @staticmethod
    def arrears(user) -> Dict[str, Any]:
        b = ReportingService._bundle(user)
        paid_expr = Coalesce(
            Sum("payments__amount", filter=Q(payments__status=PaymentStatus.SUCCESS)),
            Decimal("0.00"),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        )
        invoices = (
            b["invoices"]
            .exclude(status__in=OPEN_PAYABLE_EXCLUDE)
            .annotate(paid=paid_expr)
            .annotate(
                outstanding=ExpressionWrapper(
                    F("amount") - F("paid"),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                )
            )
            .filter(outstanding__gt=0)
            .select_related("tenant__user")
        )

        today = timezone.localdate()
        bucket_amount = {key: MONEY for key, _ in AGE_BUCKETS}
        bucket_count = {key: 0 for key, _ in AGE_BUCKETS}
        debtors: Dict[Any, Decimal] = defaultdict(lambda: MONEY)
        debtor_names: Dict[Any, str] = {}
        total_outstanding = MONEY

        for invoice in invoices:
            amount = invoice.outstanding
            days = (today - invoice.due_date).days
            if days <= 0:
                key = "current"
            elif days <= 30:
                key = "1-30"
            elif days <= 60:
                key = "31-60"
            elif days <= 90:
                key = "61-90"
            else:
                key = "90+"
            bucket_amount[key] += amount
            bucket_count[key] += 1
            debtors[invoice.tenant_id] += amount
            debtor_names[invoice.tenant_id] = invoice.tenant.user.name
            total_outstanding += amount

        top_debtors = sorted(
            (
                {
                    "tenant_id": tenant_id,
                    "tenant_name": debtor_names[tenant_id],
                    "outstanding": amount,
                }
                for tenant_id, amount in debtors.items()
            ),
            key=lambda row: row["outstanding"],
            reverse=True,
        )[:10]

        return {
            "total_outstanding": total_outstanding,
            "buckets": [
                {"key": key, "label": label, "count": bucket_count[key], "amount": bucket_amount[key]}
                for key, label in AGE_BUCKETS
            ],
            "debtors": top_debtors,
        }

    # ------------------------------------------------------------ maintenance
    @staticmethod
    def maintenance(user) -> Dict[str, Any]:
        tickets = ReportingService._bundle(user)["tickets"]
        resolved = tickets.filter(resolved_at__isnull=False).annotate(
            duration=ExpressionWrapper(
                F("resolved_at") - F("created_at"), output_field=DurationField()
            )
        )
        average = resolved.aggregate(avg=Avg("duration"))["avg"]
        return {
            "by_status": ReportingService._counts_by(tickets, "status"),
            "by_priority": ReportingService._counts_by(tickets, "priority"),
            "total": tickets.count(),
            "resolved": tickets.filter(
                status__in=(TicketStatus.RESOLVED, TicketStatus.CLOSED)
            ).count(),
            "avg_resolution_hours": (
                round(average.total_seconds() / 3600, 2) if average else None
            ),
        }

    # ----------------------------------------------------------------- leases
    @staticmethod
    def leases(user) -> Dict[str, Any]:
        leases = ReportingService._bundle(user)["leases"]
        today = timezone.localdate()

        def expiring_within(days: int) -> int:
            return leases.filter(
                status=LeaseStatus.ACTIVE,
                end_date__gte=today,
                end_date__lte=today + timedelta(days=days),
            ).count()

        return {
            "by_status": ReportingService._counts_by(leases, "status"),
            "expiring_30": expiring_within(30),
            "expiring_60": expiring_within(60),
            "expiring_90": expiring_within(90),
        }