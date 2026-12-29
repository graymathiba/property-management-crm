"""Serializers for the Scheduling (appointments) module."""
from datetime import timedelta

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.serializers import UserSerializer
from apps.properties.models import Property, Unit
from apps.scheduling.models import Appointment, AppointmentType


class AppointmentSerializer(serializers.ModelSerializer):
    property = serializers.PrimaryKeyRelatedField(read_only=True)
    property_name = serializers.CharField(source="property.name", read_only=True)
    unit = serializers.PrimaryKeyRelatedField(read_only=True)
    unit_number = serializers.CharField(source="unit.unit_number", read_only=True)
    assigned_to = UserSerializer(read_only=True)
    end_date = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = (
            "id",
            "property",
            "property_name",
            "unit",
            "unit_number",
            "assigned_to",
            "title",
            "type",
            "date",
            "duration_minutes",
            "end_date",
            "notes",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(serializers.DateTimeField)
    def get_end_date(self, obj):
        return obj.date + timedelta(minutes=obj.duration_minutes or 30)


class AppointmentCreateSerializer(serializers.Serializer):
    property_id = serializers.PrimaryKeyRelatedField(
        source="property", queryset=Property.objects.all()
    )
    unit_id = serializers.PrimaryKeyRelatedField(
        source="unit", queryset=Unit.objects.all(), required=False, allow_null=True
    )
    assigned_to = serializers.PrimaryKeyRelatedField(
        source="assignee", queryset=User.objects.all()
    )
    title = serializers.CharField(max_length=255)
    type = serializers.ChoiceField(
        choices=AppointmentType.choices, default=AppointmentType.VIEWING
    )
    date = serializers.DateTimeField()
    duration_minutes = serializers.IntegerField(
        required=False, default=30, min_value=1
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class AppointmentUpdateSerializer(serializers.Serializer):
    unit_id = serializers.PrimaryKeyRelatedField(
        source="unit", queryset=Unit.objects.all(), required=False, allow_null=True
    )
    assigned_to = serializers.PrimaryKeyRelatedField(
        source="assignee", queryset=User.objects.all(), required=False
    )
    title = serializers.CharField(max_length=255, required=False)
    type = serializers.ChoiceField(choices=AppointmentType.choices, required=False)
    date = serializers.DateTimeField(required=False)
    duration_minutes = serializers.IntegerField(required=False, min_value=1)
    notes = serializers.CharField(required=False, allow_blank=True)


class RescheduleSerializer(serializers.Serializer):
    date = serializers.DateTimeField()
    duration_minutes = serializers.IntegerField(required=False, min_value=1)


class AvailabilityResultSerializer(serializers.Serializer):
    assigned_to = serializers.UUIDField()
    date = serializers.DateField()
    is_available = serializers.BooleanField()
    requested_start = serializers.DateTimeField()
    requested_duration_minutes = serializers.IntegerField()
    blocking_appointment = AppointmentSerializer(allow_null=True)
    busy = serializers.ListField(child=serializers.DictField())