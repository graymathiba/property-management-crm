"""Iteration 6 smoke test: background jobs (Celery tasks).

Runs the scheduled jobs eagerly (no broker required) against a small dataset and
verifies the side effects: overdue refresh, rent reminders, lease-expiry alerts,
lease expiry, and appointment reminders.

    $env:DATABASE_URL="sqlite:///db.sqlite3"
    $env:DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1"
    & ".venv\\Scripts\\python.exe" smoke_test_iter6.py
"""
import os
import time

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ["DATABASE_URL"] = "sqlite:///db.sqlite3"
os.environ["DJANGO_ALLOWED_HOSTS"] = "testserver,localhost,127.0.0.1"
os.environ["DJANGO_DEBUG"] = "True"
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "True"

django.setup()

from datetime import timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402

from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from apps.accounts.models import Role, RoleSlug, Tenant, User  # noqa: E402
from apps.leasing.models import Invoice, InvoiceStatus, Lease, LeaseStatus  # noqa: E402
from apps.leasing.tasks import (  # noqa: E402
    mark_expired_leases,
    refresh_overdue_invoices,
    send_lease_expiry_alerts,
    send_rent_reminders,
)
from apps.notifications.models import Notification, NotificationType  # noqa: E402
from apps.properties.models import UnitStatus  # noqa: E402
from apps.scheduling.tasks import send_appointment_reminders  # noqa: E402

PASSWORD = "Passw0rd!234"
RENT = "700.00"


def login(client, email):
    r = client.post(
        "/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json"
    )
    assert r.status_code == 200, r.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['data']['tokens']['access']}")
    return r.data["data"]["user"]


def register(client, name, email):
    r = client.post(
        "/api/v1/auth/register/",
        {"name": name, "email": email, "password": PASSWORD},
        format="json",
    )
    assert r.status_code == 201, r.data
    return r.data["data"]["user"]["id"]


def make_lease(manager, tenant_profile, unit_id, start, end):
    r = manager.post(
        "/api/v1/leases/",
        {
            "tenant_id": str(tenant_profile.id),
            "unit_id": unit_id,
            "start_date": start,
            "end_date": end,
            "rent_amount": RENT,
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    lease_id = r.data["data"]["id"]
    manager.post(f"/api/v1/leases/{lease_id}/activate/", {}, format="json")
    return lease_id


def make_property_unit(manager, suffix):
    r = manager.post(
        "/api/v1/properties/",
        {"name": f"Iter6 {suffix}", "address_line": "6 Job St", "city": "Harare"},
        format="json",
    )
    property_id = r.data["data"]["id"]
    r = manager.post(
        f"/api/v1/properties/{property_id}/units/",
        {"unit_number": suffix, "type": "apartment", "rent_amount": RENT},
        format="json",
    )
    return property_id, r.data["data"]["id"]


def main():
    run = str(int(time.time()))
    admin = APIClient()
    admin_email = f"iter6-admin+{run}@crm.dev"
    User.objects.create_superuser(email=admin_email, password=PASSWORD, name="Iter6 Admin")
    login(admin, admin_email)

    manager_role = Role.objects.get(name=RoleSlug.PROPERTY_MANAGER)
    support_role = Role.objects.get(name=RoleSlug.SUPPORT_AGENT)
    manager_email = f"iter6-manager+{run}@crm.dev"
    support_email = f"iter6-support+{run}@crm.dev"
    admin.post(
        "/api/v1/users/",
        {"name": "Mona Manager", "email": manager_email, "password": PASSWORD, "role": str(manager_role.id)},
        format="json",
    )
    admin.post(
        "/api/v1/users/",
        {"name": "Sasha Support", "email": support_email, "password": PASSWORD, "role": str(support_role.id)},
        format="json",
    )
    manager = APIClient()
    login(manager, manager_email)
    support_id = str(User.objects.get(email=support_email).id)

    tenant = APIClient()
    tenant_email = f"iter6-tenant+{run}@crm.dev"
    tenant_uid = register(tenant, "Tina Tenant", tenant_email)
    login(tenant, tenant_email)
    tenant_profile = Tenant.objects.get(user_id=tenant_uid)

    today = timezone.localdate()

    # Lease A: already ended -> expired job frees the unit; invoices past due.
    _, unit_a = make_property_unit(manager, f"A{run}")
    lease_a = make_lease(manager, tenant_profile, unit_a, "2026-08-01", "2026-10-05")
    manager.post(f"/api/v1/leases/{lease_a}/invoices/", {"through": "2026-10-05"}, format="json")

    # Lease B: active, expiring within 30 days -> alert; plus a due-soon invoice.
    prop_b, unit_b = make_property_unit(manager, f"B{run}")
    lease_b = make_lease(manager, tenant_profile, unit_b, "2026-01-01", "2026-11-01")
    lease_b_obj = Lease.objects.get(id=lease_b)
    Invoice.objects.create(
        tenant=tenant_profile,
        lease=lease_b_obj,
        amount=Decimal(RENT),
        due_date=today + timedelta(days=2),
        status=InvoiceStatus.ISSUED,
        description="Due-soon rent",
    )

    # Appointment within the next 24h for the support agent.
    r = manager.post(
        "/api/v1/appointments/",
        {
            "property_id": prop_b,
            "unit_id": unit_b,
            "assigned_to": support_id,
            "title": "Iter6 Appointment",
            "date": (timezone.now() + timedelta(hours=5)).isoformat(),
        },
        format="json",
    )
    assert r.status_code == 201, r.data

    # --- run the scheduled jobs (eager; no broker required) ---
    assert mark_expired_leases.delay().get() >= 1
    assert refresh_overdue_invoices.delay().get() >= 1
    assert send_lease_expiry_alerts.delay().get() >= 1
    assert send_rent_reminders.delay().get() >= 1
    assert send_appointment_reminders.delay().get() >= 1

    # --- assertions ---
    assert Lease.objects.get(id=lease_a).status == LeaseStatus.EXPIRED
    assert (
        Lease.objects.get(id=lease_a).unit.status == UnitStatus.VACANT
    ), "expired lease did not free its unit"
    assert lease_b_obj.unit.status == UnitStatus.OCCUPIED

    overdue = Invoice.objects.filter(
        lease_id=lease_a, status=InvoiceStatus.OVERDUE
    ).count()
    assert overdue >= 1, "overdue refresh did not mark invoices"

    assert send_rent_reminders() >= 1
    assert Notification.objects.filter(
        user_id=tenant_uid, type=NotificationType.RENT_REMINDER
    ).exists()

    assert send_lease_expiry_alerts() >= 1
    manager_user = User.objects.get(email=manager_email)
    assert Notification.objects.filter(
        user=manager_user, type=NotificationType.LEASE_EXPIRY
    ).exists()

    assert mark_expired_leases() == 0  # idempotent: nothing left to expire

    # --- task wiring / schedule ---
    from config.celery import app

    for name in [
        "apps.leasing.tasks.refresh_overdue_invoices",
        "apps.leasing.tasks.send_rent_reminders",
        "apps.leasing.tasks.send_lease_expiry_alerts",
        "apps.leasing.tasks.mark_expired_leases",
        "apps.scheduling.tasks.send_appointment_reminders",
    ]:
        assert name in app.tasks, f"task not registered: {name}"
    assert {"mark-expired-leases", "rent-reminders", "appointment-reminders"} <= set(
        app.conf.beat_schedule
    )

    # Eager execution of every scheduled job returns without error.
    assert refresh_overdue_invoices.apply().successful()
    assert send_rent_reminders.apply().successful()
    assert send_lease_expiry_alerts.apply().successful()
    assert mark_expired_leases.apply().successful()
    assert send_appointment_reminders.apply().successful()

    assert Notification.objects.filter(
        type=NotificationType.APPOINTMENT
    ).exists(), "appointment reminder not delivered"

    print(
        "ITER6 SMOKE PASSED: expired leases freed, overdue invoices refreshed, "
        "rent reminders + lease-expiry alerts + appointment reminders delivered, "
        "Celery app/beat schedule wired (eager)."
    )


if __name__ == "__main__":
    main()
