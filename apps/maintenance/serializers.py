"""Serializers for Maintenance tickets and their message threads."""
from rest_framework import serializers

from apps.accounts.models import Tenant, User
from apps.accounts.serializers import TenantSerializer, UserSerializer
from apps.maintenance.models import MaintenanceTicket, Message, TicketPriority
from apps.properties.models import Unit


class MaintenanceTicketSerializer(serializers.ModelSerializer):
    tenant = TenantSerializer(read_only=True)
    unit = serializers.PrimaryKeyRelatedField(read_only=True)
    unit_number = serializers.CharField(source="unit.unit_number", read_only=True)
    property_name = serializers.CharField(source="unit.property.name", read_only=True)
    assigned_to = UserSerializer(read_only=True)
    messages_count = serializers.SerializerMethodField()

    class Meta:
        model = MaintenanceTicket
        fields = (
            "id",
            "tenant",
            "unit",
            "unit_number",
            "property_name",
            "assigned_to",
            "title",
            "description",
            "priority",
            "status",
            "photos",
            "resolution_notes",
            "resolved_at",
            "messages_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "tenant",
            "unit",
            "assigned_to",
            "status",
            "resolved_at",
            "created_at",
            "updated_at",
        )

    def get_messages_count(self, obj) -> int:
        return obj.messages.count()

    def validate_priority(self, value):
        if value not in TicketPriority.values:
            raise serializers.ValidationError("Unknown priority.")
        return value


class TicketCreateSerializer(serializers.Serializer):
    unit_id = serializers.PrimaryKeyRelatedField(
        source="unit", queryset=Unit.objects.all()
    )
    tenant_id = serializers.PrimaryKeyRelatedField(
        source="tenant",
        queryset=Tenant.objects.all(),
        required=False,
        allow_null=True,
    )
    title = serializers.CharField(max_length=255)
    description = serializers.CharField()
    priority = serializers.ChoiceField(
        choices=TicketPriority.choices, default=TicketPriority.MEDIUM
    )
    photos = serializers.JSONField(required=False)


class TicketAssignSerializer(serializers.Serializer):
    assigned_to = serializers.PrimaryKeyRelatedField(
        source="assignee", queryset=User.objects.all()
    )


class TicketStatusUpdateSerializer(serializers.Serializer):
    status = serializers.CharField()
    resolution_notes = serializers.CharField(required=False, allow_blank=True)


class TicketMessageSerializer(serializers.ModelSerializer):
    sender = UserSerializer(read_only=True)
    receiver = UserSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Message
        fields = (
            "id",
            "sender",
            "receiver",
            "content",
            "attachments",
            "read_at",
            "created_at",
        )
        read_only_fields = fields


class TicketMessageCreateSerializer(serializers.Serializer):
    content = serializers.CharField(required=False, allow_blank=True)
    attachments = serializers.JSONField(required=False)