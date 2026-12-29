"""Business logic for identity, registration and RBAC."""
from typing import Any, Dict

from django.db import transaction
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Role, RoleSlug, Tenant, User
from apps.core.exceptions import ConflictError, ResourceNotFound


class AuthService:
    @staticmethod
    def issue_tokens(user: User) -> Dict[str, str]:
        refresh = RefreshToken.for_user(user)
        refresh["role"] = user.role_name
        refresh["name"] = user.name
        return {
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }

    @staticmethod
    def authenticate(email: str, password: str) -> User:
        user = User.objects.filter(email__iexact=email).first()
        if user is None or not user.check_password(password):
            raise ResourceNotFound("Invalid email or password.")
        if not user.is_active:
            raise ConflictError("This account has been deactivated.")
        return user


class UserService:
    @staticmethod
    def get_role(slug: str) -> Role:
        role = Role.objects.filter(name=slug).first()
        if role is None:
            raise ResourceNotFound(f"Role '{slug}' has not been seeded yet.")
        return role

    @staticmethod
    @transaction.atomic
    def register_tenant(payload: Dict[str, Any]) -> User:
        role = UserService.get_role(RoleSlug.TENANT)
        user = User.objects.create_user(
            email=payload["email"],
            password=payload["password"],
            name=payload["name"],
            phone=payload.get("phone", ""),
            role=role,
        )
        Tenant.objects.create(
            user=user,
            personal_info=payload.get("personal_info", {}),
            contact_info=payload.get("contact_info", {}),
        )
        return user

    @staticmethod
    @transaction.atomic
    def provision_staff(payload: Dict[str, Any]) -> User:
        """Create a manager/support/admin user, optionally with a tenant profile."""
        role = payload.pop("role")
        user = User.objects.create_user(role=role, **payload)
        if role.name == RoleSlug.TENANT:
            Tenant.objects.create(user=user)
        return user

    @staticmethod
    def change_password(user: User, new_password: str) -> User:
        user.set_password(new_password)
        user.save(update_fields=["password"])
        return user
