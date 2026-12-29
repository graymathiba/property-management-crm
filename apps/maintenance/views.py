"""REST endpoints for Maintenance tickets.

- GET            /api/v1/tickets/                 list (role-scoped)
- POST           /api/v1/tickets/                 open a ticket (tenant/staff)
- GET            /api/v1/tickets/{id}/            detail
- PATCH          /api/v1/tickets/{id}/            edit title/desc/priority/notes
- POST           /api/v1/tickets/{id}/assign/     assign to manager/support
- POST           /api/v1/tickets/{id}/status/     triage status transition
- POST           /api/v1/tickets/{id}/cancel/     cancel (tenant-owner or staff)
- GET/POST       /api/v1/tickets/{id}/messages/   ticket thread
"""
from rest_framework import exceptions
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.permissions import IsAuthenticated

from apps.core.permissions import ReadOnlyOrPrivileged
from apps.core.responses import created, ok
from apps.core.views import EnvelopeModelViewSet
from apps.maintenance.models import MaintenanceTicket, TicketStatus
from apps.maintenance.serializers import (
    MaintenanceTicketSerializer,
    TicketAssignSerializer,
    TicketCreateSerializer,
    TicketMessageCreateSerializer,
    TicketMessageSerializer,
    TicketStatusUpdateSerializer,
)
from apps.maintenance.services import MaintenanceService, TicketMessageService


class MaintenanceTicketViewSet(EnvelopeModelViewSet):
    queryset = MaintenanceTicket.objects.all()
    serializer_class = MaintenanceTicketSerializer
    permission_classes = [ReadOnlyOrPrivileged]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("title", "description", "unit__unit_number", "unit__property__name")
    ordering_fields = ("created_at", "priority", "status", "resolved_at")
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_permissions(self):
        # Tenants and staff open/triage tickets; the service enforces authority.
        post_actions = {"create", "assign", "status", "cancel", "messages"}
        if self.action in post_actions and self.request.method == "POST":
            return [IsAuthenticated()]
        return super().get_permissions()

    def get_queryset(self):
        qs = MaintenanceService.visible_queryset(self.request.user)
        status_param = self.request.query_params.get("status")
        priority_param = self.request.query_params.get("priority")
        if status_param:
            qs = qs.filter(status=status_param)
        if priority_param:
            qs = qs.filter(priority=priority_param)
        return qs

    def get_object(self):
        return MaintenanceService.get_ticket(self.request.user, self.kwargs["pk"])

    def create(self, request, *args, **kwargs):
        serializer = TicketCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket = MaintenanceService.create_ticket(
            request.user, dict(serializer.validated_data)
        )
        return created(MaintenanceTicketSerializer(ticket).data)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = MaintenanceTicketSerializer(
            instance, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)
        instance = MaintenanceService.update_ticket(
            request.user, instance, dict(serializer.validated_data)
        )
        return ok(MaintenanceTicketSerializer(instance).data)

    def destroy(self, request, *args, **kwargs):
        raise exceptions.MethodNotAllowed(
            "DELETE", detail="Tickets are never deleted; cancel or close them."
        )

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        ticket = self.get_object()
        serializer = TicketAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket = MaintenanceService.assign(
            request.user, ticket, serializer.validated_data["assignee"]
        )
        return ok(MaintenanceTicketSerializer(ticket).data)

    @action(detail=True, methods=["post"])
    def status(self, request, pk=None):
        ticket = self.get_object()
        serializer = TicketStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket = MaintenanceService.change_status(
            request.user,
            ticket,
            serializer.validated_data["status"],
            serializer.validated_data.get("resolution_notes", ""),
        )
        return ok(MaintenanceTicketSerializer(ticket).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        ticket = self.get_object()
        ticket = MaintenanceService.change_status(
            request.user, ticket, TicketStatus.CANCELLED
        )
        return ok(MaintenanceTicketSerializer(ticket).data)

    @action(detail=True, methods=["get", "post"], url_path="messages")
    def messages(self, request, pk=None):
        ticket = self.get_object()
        if request.method == "GET":
            thread = TicketMessageService.thread(request.user, ticket)
            return ok(TicketMessageSerializer(thread, many=True).data)
        serializer = TicketMessageCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        message = TicketMessageService.post(
            request.user,
            ticket,
            serializer.validated_data.get("content", ""),
            serializer.validated_data.get("attachments"),
        )
        return created(TicketMessageSerializer(message).data)