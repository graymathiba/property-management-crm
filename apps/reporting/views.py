"""Reporting & analytics endpoints (read-only, role-scoped).

- GET /api/v1/reports/dashboard/     headline KPIs for the caller's scope
- GET /api/v1/reports/occupancy/     per-property occupancy breakdown
- GET /api/v1/reports/revenue/       collected-payments timeline + by method
- GET /api/v1/reports/arrears/       outstanding balances, aging + top debtors
- GET /api/v1/reports/maintenance/   ticket status/priority mix + avg resolution
- GET /api/v1/reports/leases/        lease status mix + upcoming expiries
"""
from django.utils.dateparse import parse_date
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.core.responses import ok
from apps.reporting.serializers import (
    ArrearsReportSerializer,
    DashboardSerializer,
    LeaseReportSerializer,
    MaintenanceReportSerializer,
    OccupancyReportSerializer,
    RevenueReportSerializer,
)
from apps.reporting.services import ReportingService

TAGS = ["Reporting"]


class DashboardView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=DashboardSerializer, tags=TAGS)
    def get(self, request):
        return ok(ReportingService.dashboard(request.user))


class OccupancyView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=OccupancyReportSerializer, tags=TAGS)
    def get(self, request):
        return ok(ReportingService.occupancy(request.user))


class RevenueView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        responses=RevenueReportSerializer,
        tags=TAGS,
        parameters=[
            OpenApiParameter("from", OpenApiTypes.DATE, required=False),
            OpenApiParameter("to", OpenApiTypes.DATE, required=False),
            OpenApiParameter(
                "interval",
                OpenApiTypes.STR,
                required=False,
                enum=["day", "week", "month"],
            ),
        ],
    )
    def get(self, request):
        start = parse_date(request.query_params.get("from") or "")
        end = parse_date(request.query_params.get("to") or "")
        interval = request.query_params.get("interval") or "day"
        return ok(ReportingService.revenue(request.user, start, end, interval))


class ArrearsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=ArrearsReportSerializer, tags=TAGS)
    def get(self, request):
        return ok(ReportingService.arrears(request.user))


class MaintenanceReportView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=MaintenanceReportSerializer, tags=TAGS)
    def get(self, request):
        return ok(ReportingService.maintenance(request.user))


class LeaseReportView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=LeaseReportSerializer, tags=TAGS)
    def get(self, request):
        return ok(ReportingService.leases(request.user))