"""Identity, RBAC and tenant-profile models (ROLES, USERS, TENANTS)."""
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.accounts.managers import UserManager
from apps.core.models import TimeStampedModel, UUIDModel


class RoleSlug(models.TextChoices):
    SUPER_ADMIN = "super_admin", "Super Admin"
    PROPERTY_MANAGER = "property_manager", "Property Manager"
    TENANT = "tenant", "Tenant / Client"
    SUPPORT_AGENT = "support_agent", "Support Agent"


class Role(TimeStampedModel):
    """ROLES table. One role -> many users."""

    name = models.CharField(max_length=50, unique=True, choices=RoleSlug.choices)
    description = models.TextField(blank=True)

    class Meta:
        db_table = "roles"
        ordering = ("name",)

    def __str__(self) -> str:
        return self.get_name_display()


class UserStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    SUSPENDED = "suspended", "Suspended"


class User(AbstractBaseUser, PermissionsMixin, UUIDModel):
    """USERS table. Authenticates with email; authorization flows through Role."""

    name = models.CharField(max_length=255)
    email = models.EmailField(unique=True, db_index=True)
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="users",
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=20, choices=UserStatus.choices, default=UserStatus.ACTIVE
    )
    phone = models.CharField(max_length=32, blank=True)
    avatar = models.ImageField(upload_to="avatars/", null=True, blank=True)

    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    last_login = models.DateTimeField(null=True, blank=True)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        db_table = "users"
        ordering = ("-date_joined",)

    def __str__(self) -> str:
        return f"{self.name} <{self.email}>"

    @property
    def role_name(self) -> str | None:
        return self.role.name if self.role_id else None

    def has_role(self, *slugs: str) -> bool:
        return self.is_superuser or self.role_name in slugs


class TenantStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    BLACKLISTED = "blacklisted", "Blacklisted"


class Tenant(TimeStampedModel):
    """TENANTS table. 1-1 with USERS; 1-N with leases and maintenance tickets."""

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="tenant_profile"
    )
    personal_info = models.JSONField(default=dict, blank=True)
    contact_info = models.JSONField(default=dict, blank=True)
    kyc_documents = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=20, choices=TenantStatus.choices, default=TenantStatus.ACTIVE
    )

    class Meta:
        db_table = "tenants"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"Tenant<{self.user.email}>"
