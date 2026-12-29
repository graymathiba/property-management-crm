"""REST endpoints for Properties & Units.

- GET            /api/v1/properties/             list (role-scoped)
- POST           /api/v1/properties/             create (manager/super admin)
- GET/PATCH/DEL  /api/v1/properties/{id}/        detail (writable by manager/admin)
- GET            /api/v1/properties/{id}/units/  units of a property
- POST           /api/v1/properties/{id}/units/  add a unit to a property
- GET            /api/v1/units/                  all visible units
- GET/PATCH/DEL  /api/v1/units/{id}/             unit detail
"""
from rest_framework import exceptions
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter

from apps.accounts.models import Role, RoleSlug
from apps.core.permissions import ReadOnlyOrPrivileged
from apps.core.responses import created, ok
from apps.core.views import EnvelopeModelViewSet
from apps.properties.models import Property, Unit
from apps.properties.serializers import (
    PropertySerializer,
    PropertyWithUnitsSerializer,
    UnitSerializer,
    UnitWriteSerializer,
)
from apps.properties.services import PropertyService, UnitService


class PropertyViewSet(EnvelopeModelViewSet):
    """Readable by any authenticated user; writable by managers (their own
    properties) and super admins."""

    queryset = Property.objects.alive().select_related("manager").prefetch_related("units")
    permission_classes = [ReadOnlyOrPrivileged]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("name", "address_line", "city", "country")
    ordering_fields = ("name", "created_at")

    def get_serializer_class(self):
        if self.action == "retrieve":
            return PropertyWithUnitsSerializer
        return PropertySerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        role = Role.objects.filter(name=RoleSlug.PROPERTY_MANAGER).first()
        context["assignable_managers"] = role.users.all() if role else None
        return context

    def get_queryset(self):
        return PropertyService.visible_queryset(self.request.user)

    def get_object(self):
        obj = PropertyService.get_property(self.request.user, self.kwargs["pk"])
        self.check_object_permissions(self.request, obj)
        return obj

    def create(self, request, *args, **kwargs):
        serializer = PropertySerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        instance = PropertyService.create_property(
            request.user, dict(serializer.validated_data)
        )
        return created(
            PropertySerializer(instance, context=self.get_serializer_context()).data
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        PropertyService._assert_manager(request.user, instance)
        serializer = PropertySerializer(
            instance,
            data=request.data,
            partial=partial,
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        instance = PropertyService.update_property(
            request.user, instance, dict(serializer.validated_data)
        )
        return ok(
            PropertySerializer(instance, context=self.get_serializer_context()).data
        )

    def perform_destroy(self, instance):
        PropertyService._assert_manager(self.request.user, instance)
        instance.soft_delete()

    @action(detail=True, methods=["get", "post"], url_path="units")
    def units(self, request, pk=None):
        """GET lists the property's units; POST adds a new unit."""
        property_obj = self.get_object()
        if request.method == "GET":
            return ok(UnitSerializer(property_obj.units.all(), many=True).data)
        serializer = UnitWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        unit = UnitService.create_unit(
            request.user, property_obj, dict(serializer.validated_data)
        )
        return created(UnitSerializer(unit).data)


class UnitViewSet(EnvelopeModelViewSet):
    queryset = Unit.objects.select_related("property").all()
    serializer_class = UnitSerializer
    permission_classes = [ReadOnlyOrPrivileged]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("unit_number", "property__name")
    ordering_fields = ("rent_amount", "unit_number")

    def get_queryset(self):
        return UnitService.visible_queryset(self.request.user)

    def get_object(self):
        return UnitService.get_unit(self.request.user, self.kwargs["pk"])

    def create(self, request, *args, **kwargs):
        raise exceptions.MethodNotAllowed(
            "POST", detail="Create units via POST /api/v1/properties/{property_id}/units/."
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        PropertyService._assert_manager(request.user, instance.property)
        serializer = UnitSerializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return ok(serializer.data)

    def perform_destroy(self, instance):
        PropertyService._assert_manager(self.request.user, instance.property)
        instance.delete()