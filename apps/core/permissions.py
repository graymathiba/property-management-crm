"""Reusable RBAC permission classes.

Roles are stored in the ``accounts.Role`` table but referenced here by their
stable slug to keep authorization checks cheap and declarative.
"""
from rest_framework.permissions import BasePermission, SAFE_METHODS


class RoleSlug:
    SUPER_ADMIN = "super_admin"
    PROPERTY_MANAGER = "property_manager"
    TENANT = "tenant"
    SUPPORT_AGENT = "support_agent"


def _role_name(user) -> str | None:
    if not user or not user.is_authenticated:
        return None
    return getattr(getattr(user, "role", None), "name", None)


def has_role(user, *roles: str) -> bool:
    if not user or not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False):
        return True
    return _role_name(user) in roles


class HasRole(BasePermission):
    """Grants access when the user holds one of ``allowed_roles``."""

    allowed_roles: tuple[str, ...] = ()

    def has_permission(self, request, view) -> bool:
        roles = getattr(view, "allowed_roles", self.allowed_roles)
        return has_role(request.user, *roles)


class IsSuperAdmin(HasRole):
    allowed_roles = (RoleSlug.SUPER_ADMIN,)


class IsPropertyManager(HasRole):
    allowed_roles = (RoleSlug.SUPER_ADMIN, RoleSlug.PROPERTY_MANAGER)


class IsSupportAgent(HasRole):
    allowed_roles = (RoleSlug.SUPER_ADMIN, RoleSlug.SUPPORT_AGENT)


class IsTenant(HasRole):
    allowed_roles = (RoleSlug.TENANT,)


class ReadOnlyOrPrivileged(BasePermission):
    """Any authenticated user may read; only privileged roles may write."""

    write_roles: tuple[str, ...] = (RoleSlug.SUPER_ADMIN, RoleSlug.PROPERTY_MANAGER)

    def has_permission(self, request, view) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in SAFE_METHODS:
            return True
        return has_role(request.user, *self.write_roles)
