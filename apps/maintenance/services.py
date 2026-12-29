"""Business logic for Maintenance tickets and ticket-scoped messaging.

Encapsulates role-scoped visibility, the ticket triage lifecycle
(open -> assigned -> in_progress -> resolved -> closed, plus cancel/reopen),
assignment to staff, and a multi-party thread per ticket with notification
fan-out.
"""
from typing import Any, Dict, List, Optional

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import RoleSlug, User
from apps.core.exceptions import (
    ConflictError,
    PermissionDeniedError,
    ResourceNotFound,
)
from apps.leasing.models import Lease, LeaseStatus
from apps.maintenance.models import (
    MaintenanceTicket,
    Message,
    TicketPriority,
    TicketStatus,
)
from apps.notifications.models import NotificationType
from apps.notifications.services import NotificationService

# Allowed ticket status transitions.
STATUS_TRANSITIONS: Dict[str, set] = {
    TicketStatus.OPEN: {
        TicketStatus.ASSIGNED,
        TicketStatus.IN_PROGRESS,
        TicketStatus.RESOLVED,
        TicketStatus.CANCELLED,
    },
    TicketStatus.ASSIGNED: {
        TicketStatus.IN_PROGRESS,
        TicketStatus.OPEN,
        TicketStatus.CANCELLED,
    },
    TicketStatus.IN_PROGRESS: {
        TicketStatus.RESOLVED,
        TicketStatus.ASSIGNED,
        TicketStatus.CANCELLED,
    },
    TicketStatus.RESOLVED: {TicketStatus.CLOSED, TicketStatus.IN_PROGRESS},
    TicketStatus.CLOSED: {TicketStatus.OPEN},
    TicketStatus.CANCELLED: set(),
}


class MaintenanceService:
    @staticmethod
    def visible_queryset(user):
        qs = MaintenanceTicket.objects.select_related(
            "tenant__user", "unit__property__manager", "assigned_to"
        )
        if user.is_superuser or user.has_role(
            RoleSlug.SUPER_ADMIN, RoleSlug.SUPPORT_AGENT
        ):
            return qs
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return qs.filter(unit__property__manager=user)
        if user.has_role(RoleSlug.TENANT):
            return qs.filter(tenant__user=user)
        return qs.none()

    @staticmethod
    def get_ticket(user, ticket_id: str) -> MaintenanceTicket:
        ticket = MaintenanceService.visible_queryset(user).filter(id=ticket_id).first()
        if ticket is None:
            raise ResourceNotFound("Ticket not found or not accessible.")
        return ticket

    @staticmethod
    def can_manage(user, ticket: MaintenanceTicket) -> bool:
        """Who may triage: admins, the property's manager, or the assignee."""
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return True
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return ticket.unit.property.manager_id == user.id
        return ticket.assigned_to_id == user.id

    @staticmethod
    @transaction.atomic
    def create_ticket(user, payload: Dict[str, Any]) -> MaintenanceTicket:
        unit = payload.get("unit")
        if unit is None:
            raise ConflictError("A unit is required to open a ticket.")

        if user.has_role(RoleSlug.TENANT) and not user.is_superuser:
            tenant = getattr(user, "tenant_profile", None)
            if tenant is None:
                raise PermissionDeniedError("No tenant profile for this account.")
            active_lease = Lease.objects.filter(
                tenant=tenant, unit=unit, status=LeaseStatus.ACTIVE
            ).exists()
            if not active_lease:
                raise PermissionDeniedError(
                    "You can only report issues for units you actively lease."
                )
            payload["tenant"] = tenant
        else:
            if not (
                user.is_superuser
                or user.has_role(RoleSlug.SUPER_ADMIN)
                or unit.property.manager_id == user.id
            ):
                raise PermissionDeniedError("You do not manage this unit's property.")
            if payload.get("tenant") is None:
                raise ConflictError("tenant is required when staff open a ticket.")

        payload.pop("unit_id", None)
        ticket = MaintenanceTicket.objects.create(**payload)

        manager = ticket.unit.property.manager
        if manager and manager.id != user.id:
            NotificationService.notify(
                manager,
                type=NotificationType.MAINTENANCE,
                title=f"New {ticket.get_priority_display()} ticket",
                message=ticket.title,
                payload={
                    "ticketId": str(ticket.id),
                    "priority": ticket.priority,
                    "unitId": str(ticket.unit_id),
                },
            )
        tenant_user = ticket.tenant.user
        if tenant_user.id != user.id:
            NotificationService.notify(
                tenant_user,
                type=NotificationType.MAINTENANCE,
                title="Maintenance ticket opened",
                message=ticket.title,
                payload={"ticketId": str(ticket.id)},
            )
        return ticket

    @staticmethod
    @transaction.atomic
    def update_ticket(
        user, ticket: MaintenanceTicket, payload: Dict[str, Any]
    ) -> MaintenanceTicket:
        if not MaintenanceService.can_manage(user, ticket):
            raise PermissionDeniedError("You cannot edit this ticket.")
        for field in ("title", "description", "priority", "photos", "resolution_notes"):
            if field in payload:
                setattr(ticket, field, payload[field])
        ticket.save()
        return ticket

    @staticmethod
    @transaction.atomic
    def assign(
        user, ticket: MaintenanceTicket, assignee: Optional[User]
    ) -> MaintenanceTicket:
        if not MaintenanceService.can_manage(user, ticket):
            raise PermissionDeniedError("You cannot assign this ticket.")
        if assignee is None:
            raise ConflictError("An assignee is required.")
        if not (
            assignee.is_superuser
            or assignee.has_role(RoleSlug.PROPERTY_MANAGER, RoleSlug.SUPPORT_AGENT)
        ):
            raise ConflictError(
                "Tickets can only be assigned to managers or support agents."
            )
        ticket.assigned_to = assignee
        if ticket.status == TicketStatus.OPEN:
            ticket.status = TicketStatus.ASSIGNED
        ticket.save(update_fields=["assigned_to", "status", "updated_at"])

        if assignee.id != user.id:
            NotificationService.notify(
                assignee,
                type=NotificationType.MAINTENANCE,
                title="Ticket assigned to you",
                message=ticket.title,
                payload={"ticketId": str(ticket.id), "priority": ticket.priority},
            )
        if ticket.tenant.user_id != user.id:
            NotificationService.notify(
                ticket.tenant.user,
                type=NotificationType.MAINTENANCE,
                title="Your ticket was assigned",
                message=f"{ticket.title} is now being handled.",
                payload={"ticketId": str(ticket.id)},
            )
        return ticket

    @staticmethod
    @transaction.atomic
    def change_status(
        user,
        ticket: MaintenanceTicket,
        status: str,
        resolution_notes: str = "",
    ) -> MaintenanceTicket:
        if status not in TicketStatus.values:
            raise ConflictError(f"Unknown ticket status: {status}")

        # Tenants may only cancel their own tickets; everyone else must triage.
        is_own_tenant_cancel = (
            user.has_role(RoleSlug.TENANT)
            and ticket.tenant.user_id == user.id
            and status == TicketStatus.CANCELLED
        )
        if not MaintenanceService.can_manage(user, ticket) and not is_own_tenant_cancel:
            raise PermissionDeniedError("You cannot change this ticket's status.")

        if status != ticket.status and status not in STATUS_TRANSITIONS.get(
            ticket.status, set()
        ):
            raise ConflictError(
                f"Cannot move ticket from '{ticket.status}' to '{status}'."
            )

        ticket.status = status
        if resolution_notes:
            ticket.resolution_notes = resolution_notes
        if status == TicketStatus.RESOLVED:
            ticket.resolved_at = timezone.now()
        elif status == TicketStatus.CLOSED and not ticket.resolved_at:
            ticket.resolved_at = timezone.now()
        elif status == TicketStatus.OPEN:
            ticket.resolved_at = None
        ticket.save()

        if ticket.tenant.user_id != user.id:
            NotificationService.notify(
                ticket.tenant.user,
                type=NotificationType.MAINTENANCE,
                title=f"Ticket {ticket.get_status_display().lower()}",
                message=ticket.title,
                payload={"ticketId": str(ticket.id), "status": ticket.status},
            )
        return ticket


class TicketMessageService:
    """Chronological, multi-party thread attached to a ticket."""

    @staticmethod
    def participants(ticket: MaintenanceTicket) -> List[User]:
        ids = {ticket.tenant.user_id, ticket.unit.property.manager_id}
        if ticket.assigned_to_id:
            ids.add(ticket.assigned_to_id)
        ids.discard(None)
        return list(User.objects.filter(id__in=ids).select_related("role"))

    @staticmethod
    @transaction.atomic
    def post(
        user,
        ticket: MaintenanceTicket,
        content: str,
        attachments: Optional[List[Any]] = None,
        receiver: Optional[User] = None,
    ) -> Message:
        # Re-checks that the user may see this ticket (tenant owner / manager /
        # assignee / admin / support agent).
        MaintenanceService.get_ticket(user, str(ticket.id))
        if not content and not attachments:
            raise ConflictError("Message content cannot be empty.")

        message = Message.objects.create(
            sender=user,
            receiver=receiver,
            ticket=ticket,
            content=content,
            attachments=attachments or [],
        )
        for participant in TicketMessageService.participants(ticket):
            if participant.id != user.id:
                NotificationService.notify(
                    participant,
                    type=NotificationType.MESSAGE,
                    title=f"New reply from {user.name}",
                    message=(content or "[attachment]")[:250],
                    payload={"ticketId": str(ticket.id)},
                )
        return message

    @staticmethod
    def thread(user, ticket: MaintenanceTicket) -> List[Message]:
        MaintenanceService.get_ticket(user, str(ticket.id))
        # Mark inbound messages as read for this viewer before serializing.
        Message.objects.filter(ticket=ticket).exclude(sender=user).filter(
            read_at__isnull=True
        ).update(read_at=timezone.now())
        return list(
            Message.objects.filter(ticket=ticket)
            .select_related("sender", "receiver")
            .order_by("created_at")
        )