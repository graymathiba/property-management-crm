"""Seed the four RBAC roles defined by the specification."""
from django.core.management.base import BaseCommand

from apps.accounts.models import Role, RoleSlug

ROLES = {
    RoleSlug.SUPER_ADMIN: "Full system access, global reports, user & role management.",
    RoleSlug.PROPERTY_MANAGER: "Manages properties, units, tenants, leases, rent and maintenance.",
    RoleSlug.TENANT: "Views unit, pays invoices, submits maintenance tickets, chats with staff.",
    RoleSlug.SUPPORT_AGENT: "Handles support tickets and assists tenants on assigned properties.",
}


class Command(BaseCommand):
    help = "Create/refresh the system roles."

    def handle(self, *args, **options):
        for name, description in ROLES.items():
            role, was_created = Role.objects.update_or_create(
                name=name, defaults={"description": description}
            )
            verb = "Created" if was_created else "Updated"
            self.stdout.write(self.style.SUCCESS(f"{verb} role: {role.get_name_display()}"))
