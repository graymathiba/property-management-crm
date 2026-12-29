"""Business logic for Properties & Units, enforcing per-role data scope."""
from typing import Any, Dict

from django.db import transaction

from apps.accounts.models import RoleSlug
from apps.core.exceptions import PermissionDeniedError, ResourceNotFound
from apps.properties.models import Property, Unit


class PropertyService:
    @staticmethod
    def visible_queryset(user):
        """Super admins see everything. Property managers see their own assets.
        Support agents see properties linked to tickets they have been assigned.
        Tenants see nothing at the portfolio level.
        """
        qs = Property.objects.alive().select_related("manager").prefetch_related("units")
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return qs
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return qs.filter(manager=user)
        if user.has_role(RoleSlug.SUPPORT_AGENT):
            managed_ids = user.assigned_tickets.values_list(
                "unit__property__manager_id", flat=True
            )
            return qs.filter(manager_id__in=managed_ids).distinct()
        return qs.none()

    @staticmethod
    def get_property(user, property_id: str) -> Property:
        obj = PropertyService.visible_queryset(user).filter(id=property_id).first()
        if obj is None:
            raise ResourceNotFound("Property not found or not accessible.")
        return obj

    @staticmethod
    def can_manage(user, property_obj: Property) -> bool:
        if user.is_superuser or user.has_role(RoleSlug.SUPER_ADMIN):
            return True
        if user.has_role(RoleSlug.PROPERTY_MANAGER):
            return property_obj.manager_id == user.id
        return False

    @staticmethod
    def _assert_manager(user, property_obj: Property) -> None:
        if not PropertyService.can_manage(user, property_obj):
            raise PermissionDeniedError(
                "You are not the manager of this property or lack admin rights."
            )

    @staticmethod
    @transaction.atomic
    def create_property(user, payload: Dict[str, Any]) -> Property:
        manager = payload.pop("manager", None)
        if not user.is_superuser and manager not in (None, user):
            raise PermissionDeniedError(
                "Managers can only create properties assigned to themselves."
            )
        payload["manager"] = manager or user
        return Property.objects.create(**payload)

    @staticmethod
    @transaction.atomic
    def update_property(user, property_obj: Property, payload: Dict[str, Any]) -> Property:
        PropertyService._assert_manager(user, property_obj)
        manager = payload.pop("manager", None)
        if manager is not None:
            if not user.is_superuser and manager.id != property_obj.manager_id:
                raise PermissionDeniedError(
                    "Only a super admin can re-assign a property to another manager."
                )
            property_obj.manager = manager
        for field, value in payload.items():
            setattr(property_obj, field, value)
        property_obj.save()
        return property_obj


class UnitService:
    @staticmethod
    def visible_queryset(user):
        property_ids = PropertyService.visible_queryset(user).values_list("id", flat=True)
        return Unit.objects.filter(property_id__in=property_ids).select_related("property")

    @staticmethod
    def get_unit(user, unit_id: str) -> Unit:
        unit = (
            UnitService.visible_queryset(user).filter(id=unit_id).first()
        )
        if unit is None:
            raise ResourceNotFound("Unit not found or not accessible.")
        return unit

    @staticmethod
    @transaction.atomic
    def create_unit(user, property_obj: Property, payload: Dict[str, Any]) -> Unit:
        PropertyService._assert_manager(user, property_obj)
        payload.pop("property", None)
        payload["property"] = property_obj
        return Unit.objects.create(**payload)