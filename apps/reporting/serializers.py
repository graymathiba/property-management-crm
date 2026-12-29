"""Response serializers documenting the analytics payloads."""
from rest_framework import serializers

MONEY = {"max_digits": 14, "decimal_places": 2}


class OccupancyBlockSerializer(serializers.Serializer):
    total_units = serializers.IntegerField()
    occupied = serializers.IntegerField()
    vacant = serializers.IntegerField()
    maintenance = serializers.IntegerField()
    occupancy_rate = serializers.FloatField()


class InvoiceMoneySerializer(serializers.Serializer):
    billed = serializers.DecimalField(**MONEY)
    collected = serializers.DecimalField(**MONEY)
    outstanding = serializers.DecimalField(**MONEY)


class MaintenanceBlockSerializer(serializers.Serializer):
    open = serializers.IntegerField()
    resolved = serializers.IntegerField()
    urgent_open = serializers.IntegerField()


class AppointmentBlockSerializer(serializers.Serializer):
    upcoming = serializers.IntegerField()


class DashboardSerializer(serializers.Serializer):
    properties = serializers.IntegerField()
    units = serializers.IntegerField()
    tenants = serializers.IntegerField()
    occupancy = OccupancyBlockSerializer()
    leases = serializers.DictField(child=serializers.IntegerField())
    invoices = InvoiceMoneySerializer()
    collected_total = serializers.DecimalField(**MONEY)
    collected_this_month = serializers.DecimalField(**MONEY)
    maintenance = MaintenanceBlockSerializer()
    appointments = AppointmentBlockSerializer()


class OccupancyTotalsSerializer(serializers.Serializer):
    total_units = serializers.IntegerField()
    occupied = serializers.IntegerField()
    vacant = serializers.IntegerField()
    occupancy_rate = serializers.FloatField()


class OccupancyItemSerializer(serializers.Serializer):
    property_id = serializers.UUIDField()
    property_name = serializers.CharField()
    total_units = serializers.IntegerField()
    occupied = serializers.IntegerField()
    vacant = serializers.IntegerField()
    maintenance = serializers.IntegerField()
    occupancy_rate = serializers.FloatField()


class OccupancyReportSerializer(serializers.Serializer):
    totals = OccupancyTotalsSerializer()
    items = OccupancyItemSerializer(many=True)


class RevenuePointSerializer(serializers.Serializer):
    period = serializers.DateField()
    amount = serializers.DecimalField(**MONEY)


class RevenueReportSerializer(serializers.Serializer):
    start = serializers.DateField(allow_null=True)
    end = serializers.DateField(allow_null=True)
    interval = serializers.CharField()
    total = serializers.DecimalField(**MONEY)
    points = RevenuePointSerializer(many=True)
    by_method = serializers.DictField(child=serializers.DecimalField(**MONEY))


class ArrearsBucketSerializer(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    count = serializers.IntegerField()
    amount = serializers.DecimalField(**MONEY)


class ArrearsDebtorSerializer(serializers.Serializer):
    tenant_id = serializers.UUIDField()
    tenant_name = serializers.CharField()
    outstanding = serializers.DecimalField(**MONEY)


class ArrearsReportSerializer(serializers.Serializer):
    total_outstanding = serializers.DecimalField(**MONEY)
    buckets = ArrearsBucketSerializer(many=True)
    debtors = ArrearsDebtorSerializer(many=True)


class MaintenanceReportSerializer(serializers.Serializer):
    by_status = serializers.DictField(child=serializers.IntegerField())
    by_priority = serializers.DictField(child=serializers.IntegerField())
    total = serializers.IntegerField()
    resolved = serializers.IntegerField()
    avg_resolution_hours = serializers.FloatField(allow_null=True)


class LeaseReportSerializer(serializers.Serializer):
    by_status = serializers.DictField(child=serializers.IntegerField())
    expiring_30 = serializers.IntegerField()
    expiring_60 = serializers.IntegerField()
    expiring_90 = serializers.IntegerField()