"""REST endpoints for Appointments (scheduling).

- GET/POST       /api/v1/appointments/            list (role-scoped) / create
- GET/PATCH      /api/v1/appointments/{id}/       detail / edit
- POST           /api/v1/appointments/{id}/confirm|complete|cancel|no-show/
- POST           /api/v1/appointments/{id}/reschedule/
- GET            /api/v1/appointments/agenda/?from&to[&assigned_to]
- GET            /api/v1/appointments/availability/?assigned_to&date[&start&duration]
"""
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import exceptions
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.permissions import IsAuthenticated

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, ResourceNotFound
from apps.core.responses import created, ok
from apps.core.views import EnvelopeModelViewSet
from apps.scheduling.models import Appointment, AppointmentStatus
from apps.scheduling.serializers import (
    AppointmentCreateSerializer,
    AppointmentSerializer,
    AppointmentUpdateSerializer,
    AvailabilityResultSerializer,
    RescheduleSerializer,
)
from apps.scheduling.services import AppointmentService


class AppointmentViewSet(EnvelopeModelViewSet):
    queryset = Appointment.objects.all()
    serializer_class = AppointmentSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("title", "notes", "property__name", "unit__unit_number")
    ordering_fields = ("date", "created_at", "duration_minutes")
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = AppointmentService.visible_queryset(self.request.user)
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("type"):
            qs = qs.filter(type=params["type"])
        if params.get("assigned_to"):
            qs = qs.filter(assigned_to_id=params["assigned_to"])
        if params.get("property"):
            qs = qs.filter(property_id=params["property"])
        start = parse_datetime(params.get("from") or "")
        end = parse_datetime(params.get("to") or "")
        if start:
            qs = qs.filter(date__gte=self._aware(start))
        if end:
            qs = qs.filter(date__lte=self._aware(end))
        return qs

    @staticmethod
    def _aware(value):
        return timezone.make_aware(value) if timezone.is_naive(value) else value

    def get_object(self):
        return AppointmentService.get_appointment(
            self.request.user, self.kwargs["pk"]
        )

    @extend_schema(request=AppointmentCreateSerializer, responses=AppointmentSerializer)
    def create(self, request, *args, **kwargs):
        serializer = AppointmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        appointment = AppointmentService.create(
            request.user, dict(serializer.validated_data)
        )
        return created(AppointmentSerializer(appointment).data)

    @extend_schema(
        request=AppointmentUpdateSerializer, responses=AppointmentSerializer
    )
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = AppointmentUpdateSerializer(data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        appointment = AppointmentService.update(
            request.user, instance, dict(serializer.validated_data)
        )
        return ok(AppointmentSerializer(appointment).data)

    def destroy(self, request, *args, **kwargs):
        raise exceptions.MethodNotAllowed(
            "DELETE", detail="Appointments are never deleted; cancel them instead."
        )

    def _transition(self, request, status):
        appointment = self.get_object()
        appointment = AppointmentService.change_status(
            request.user, appointment, status
        )
        return ok(AppointmentSerializer(appointment).data)

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        return self._transition(request, AppointmentStatus.CONFIRMED)

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        return self._transition(request, AppointmentStatus.COMPLETED)

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self._transition(request, AppointmentStatus.CANCELLED)

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"], url_path="no-show")
    def no_show(self, request, pk=None):
        return self._transition(request, AppointmentStatus.NO_SHOW)

    @extend_schema(request=RescheduleSerializer, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def reschedule(self, request, pk=None):
        appointment = self.get_object()
        serializer = RescheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        appointment = AppointmentService.reschedule(
            request.user,
            appointment,
            serializer.validated_data["date"],
            serializer.validated_data.get("duration_minutes"),
        )
        return ok(AppointmentSerializer(appointment).data)

    @extend_schema(
        responses=AppointmentSerializer(many=True),
        parameters=[
            OpenApiParameter("from", OpenApiTypes.DATETIME, required=True),
            OpenApiParameter("to", OpenApiTypes.DATETIME, required=True),
            OpenApiParameter("assigned_to", OpenApiTypes.UUID, required=False),
        ],
    )
    @action(detail=False, methods=["get"])
    def agenda(self, request):
        start = parse_datetime(request.query_params.get("from") or "")
        end = parse_datetime(request.query_params.get("to") or "")
        if not start or not end:
            raise ConflictError("'from' and 'to' datetimes are required.")
        appointments = AppointmentService.agenda(
            request.user,
            self._aware(start),
            self._aware(end),
            request.query_params.get("assigned_to"),
        )
        return ok(AppointmentSerializer(appointments, many=True).data)

    @extend_schema(
        responses=AvailabilityResultSerializer,
        parameters=[
            OpenApiParameter("assigned_to", OpenApiTypes.UUID, required=False),
            OpenApiParameter("date", OpenApiTypes.DATE, required=True),
            OpenApiParameter("start", OpenApiTypes.DATETIME, required=False),
            OpenApiParameter("duration", OpenApiTypes.INT, required=False),
        ],
    )
    @action(detail=False, methods=["get"])
    def availability(self, request):
        assignee_id = request.query_params.get("assigned_to") or str(
            request.user.id
        )
        assignee = User.objects.filter(id=assignee_id).first()
        if assignee is None:
            raise ResourceNotFound("Assignee not found.")

        day = parse_date(request.query_params.get("date") or "")
        if day is None:
            raise ConflictError("date (YYYY-MM-DD) is required.")

        duration = int(request.query_params.get("duration") or 30)
        start = parse_datetime(request.query_params.get("start") or "")
        conflict = None
        if start is not None:
            start = self._aware(start)
            conflict = AppointmentService.conflicts(assignee, start, duration)

        return ok(
            {
                "assigned_to": assignee.id,
                "date": day,
                "is_available": conflict is None,
                "requested_start": start,
                "requested_duration_minutes": duration,
                "blocking_appointment": (
                    AppointmentSerializer(conflict).data if conflict else None
                ),
                "busy": AppointmentService.busy_slots(assignee, day),
            }
        )