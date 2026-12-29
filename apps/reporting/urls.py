from django.urls import path

from apps.reporting.views import (
    ArrearsView,
    DashboardView,
    LeaseReportView,
    MaintenanceReportView,
    OccupancyView,
    RevenueView,
)

urlpatterns = [
    path("reports/dashboard/", DashboardView.as_view(), name="report-dashboard"),
    path("reports/occupancy/", OccupancyView.as_view(), name="report-occupancy"),
    path("reports/revenue/", RevenueView.as_view(), name="report-revenue"),
    path("reports/arrears/", ArrearsView.as_view(), name="report-arrears"),
    path(
        "reports/maintenance/",
        MaintenanceReportView.as_view(),
        name="report-maintenance",
    ),
    path("reports/leases/", LeaseReportView.as_view(), name="report-leases"),
]