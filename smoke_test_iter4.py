"""Iteration 4 smoke test: Scheduling (appointments + availability).

Run with:

    $env:DATABASE_URL="sqlite:///db.sqlite3"
    $env:DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1"
    & ".venv\\Scripts\\python.exe" smoke_test_iter4.py
"""
import os
import time

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ["DATABASE_URL"] = "sqlite:///db.sqlite3"
os.environ["DJANGO_ALLOWED_HOSTS"] = "testserver,localhost,127.0.0.1"
os.environ["DJANGO_DEBUG"] = "True"

django.setup()

from rest_framework.test import APIClient  # noqa: E402

from apps.accounts.models import Role, RoleSlug, Tenant, User  # noqa: E402

PASSWORD = "Passw0rd!234"
DAY1_START = "2026-06-15T09:00:00Z"
DAY1_LATER = "2026-06-15T10:00:00Z"
DAY2_MORNING = "2026-06-16T09:00:00Z"


def login(client, email):
    r = client.post(
        "/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json"
    )
    assert r.status_code == 200, r.data
    client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {r.data['data']['tokens']['access']}"
    )
    return r.data["data"]["user"]


def provision(admin_client, name, email, role):
    r = admin_client.post(
        "/api/v1/users/",
        {"name": name, "email": email, "password": PASSWORD, "role": str(role.id)},
        format="json",
    )
    assert r.status_code == 201, r.data
    return r.data["data"]["id"]


def register(client, name, email):
    r = client.post(
        "/api/v1/auth/register/",
        {"name": name, "email": email, "password": PASSWORD},
        format="json",
    )
    assert r.status_code == 201, r.data
    return r.data["data"]["user"]["id"]


def make_appointment(client, property_id, unit_id, assignee_id, title, date, dur=30):
    return client.post(
        "/api/v1/appointments/",
        {
            "property_id": property_id,
            "unit_id": unit_id,
            "assigned_to": assignee_id,
            "title": title,
            "type": "viewing",
            "date": date,
            "duration_minutes": dur,
        },
        format="json",
    )


def main():
    run = str(int(time.time()))
    admin = APIClient()
    admin_email = f"iter4-admin+{run}@crm.dev"
    User.objects.create_superuser(
        email=admin_email, password=PASSWORD, name="Iter4 Admin"
    )
    login(admin, admin_email)

    manager_role = Role.objects.get(name=RoleSlug.PROPERTY_MANAGER)
    support_role = Role.objects.get(name=RoleSlug.SUPPORT_AGENT)
    manager_email = f"iter4-manager+{run}@crm.dev"
    support_email = f"iter4-support+{run}@crm.dev"
    provision(admin, "Alice Manager", manager_email, manager_role)
    provision(admin, "Sam Support", support_email, support_role)

    manager = APIClient()
    login(manager, manager_email)
    support = APIClient()
    login(support, support_email)
    support_user = User.objects.get(email=support_email)

    tenant = APIClient()
    tenant_email = f"iter4-tenant+{run}@crm.dev"
    tenant_user_id = register(tenant, "Bob Tenant", tenant_email)
    login(tenant, tenant_email)
    tenant_profile = Tenant.objects.get(user_id=tenant_user_id)

    other = APIClient()
    other_email = f"iter4-other+{run}@crm.dev"
    register(other, "Cara Other", other_email)
    login(other, other_email)

    # property + unit + active lease
    r = manager.post(
        "/api/v1/properties/",
        {"name": "Iter4 Tower", "address_line": "4 Test Way", "city": "Harare"},
        format="json",
    )
    assert r.status_code == 201, r.data
    property_id = r.data["data"]["id"]
    r = manager.post(
        f"/api/v1/properties/{property_id}/units/",
        {"unit_number": "C3", "type": "apartment", "rent_amount": "720.00"},
        format="json",
    )
    assert r.status_code == 201, r.data
    unit_id = r.data["data"]["id"]
    r = manager.post(
        "/api/v1/leases/",
        {
            "tenant_id": str(tenant_profile.id),
            "unit_id": unit_id,
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "rent_amount": "720.00",
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    lease_id = r.data["data"]["id"]
    manager.post(f"/api/v1/leases/{lease_id}/activate/", {}, format="json")

    support_id = str(User.objects.get(email=f"iter4-support+{run}@crm.dev").id)

    # --- create appointment ---
    r = make_appointment(
        manager, property_id, unit_id, support_id, "Routine inspection", DAY1_START
    )
    assert r.status_code == 201, r.data
    appt1 = r.data["data"]
    assert appt1["status"] == "scheduled", r.data
    assert appt1["end_date"] is not None, r.data

    # assignee + tenant notified
    r = support.get("/api/v1/notifications/")
    assert r.status_code == 200 and r.data["data"]["count"] >= 1, r.data
    r = tenant.get("/api/v1/notifications/")
    assert r.data["data"]["count"] >= 1, r.data

    # overlapping appointment for the same assignee is rejected
    r = make_appointment(
        manager, property_id, unit_id, support_id, "Clash", "2026-06-15T09:15:00Z"
    )
    assert r.status_code == 409, r.data

    # non-overlapping appointment is fine
    r = make_appointment(
        manager, property_id, unit_id, support_id, "Second visit", DAY1_LATER
    )
    assert r.status_code == 201, r.data
    appt2_id = r.data["data"]["id"]

    # --- availability ---
    r = manager.get(
        f"/api/v1/appointments/availability/?assigned_to={support_id}&date=2026-06-15"
    )
    assert r.status_code == 200 and len(r.data["data"]["busy"]) == 2, r.data

    r = manager.get(
        f"/api/v1/appointments/availability/?assigned_to={support_id}"
        "&date=2026-06-15&start=2026-06-15T09:15:00Z&duration=30"
    )
    assert r.status_code == 200, r.data
    assert r.data["data"]["is_available"] is False, r.data
    assert r.data["data"]["blocking_appointment"] is not None, r.data

    r = manager.get(
        f"/api/v1/appointments/availability/?assigned_to={support_id}"
        "&date=2026-06-15&start=2026-06-15T11:00:00Z&duration=30"
    )
    assert r.data["data"]["is_available"] is True, r.data

    # --- agenda ---
    r = manager.get(
        "/api/v1/appointments/agenda/?from=2026-06-15T00:00:00Z&to=2026-06-15T23:59:00Z"
    )
    assert r.status_code == 200 and len(r.data["data"]) == 2, r.data

    # --- lifecycle ---
    r = manager.post(f"/api/v1/appointments/{appt1['id']}/confirm/", {}, format="json")
    assert r.status_code == 200 and r.data["data"]["status"] == "confirmed", r.data

    # tenant cannot change status
    r = tenant.post(f"/api/v1/appointments/{appt1['id']}/confirm/", {}, format="json")
    assert r.status_code == 403, r.data

    # scheduled -> no_show is invalid (must confirm first)
    r = manager.post(f"/api/v1/appointments/{appt2_id}/no-show/", {}, format="json")
    assert r.status_code == 409, r.data
    manager.post(f"/api/v1/appointments/{appt2_id}/confirm/", {}, format="json")
    r = manager.post(f"/api/v1/appointments/{appt2_id}/no-show/", {}, format="json")
    assert r.status_code == 200 and r.data["data"]["status"] == "no_show", r.data

    # --- reschedule ---
    r = manager.post(
        f"/api/v1/appointments/{appt2_id}/reschedule/",
        {"date": DAY2_MORNING},
        format="json",
    )
    assert r.status_code == 200, r.data
    # no_show -> reschedule reopens as scheduled
    assert r.data["data"]["status"] == "scheduled", r.data

    # reschedule onto an overlap -> 409
    r = manager.post(
        f"/api/v1/appointments/{appt1['id']}/reschedule/",
        {"date": "2026-06-16T09:15:00Z"},
        format="json",
    )
    assert r.status_code == 409, r.data
    # reschedule onto a free slot -> ok
    r = manager.post(
        f"/api/v1/appointments/{appt1['id']}/reschedule/",
        {"date": "2026-06-16T11:00:00Z"},
        format="json",
    )
    assert r.status_code == 200 and r.data["data"]["status"] == "confirmed", r.data

    # --- RBAC scoping ---
    r = tenant.post(
        "/api/v1/appointments/",
        {
            "property_id": property_id,
            "unit_id": unit_id,
            "assigned_to": support_id,
            "title": "nope",
            "date": DAY2_MORNING,
        },
        format="json",
    )
    assert r.status_code == 403, r.data

    r = tenant.get("/api/v1/appointments/")
    assert r.status_code == 200 and len(r.data["data"]["results"]) == 2, r.data
    r = other.get("/api/v1/appointments/")
    assert r.data["data"]["count"] == 0, r.data

    # --- complete + cancel ---
    manager.post(f"/api/v1/appointments/{appt2_id}/confirm/", {}, format="json")
    r = manager.post(f"/api/v1/appointments/{appt2_id}/complete/", {}, format="json")
    assert r.status_code == 200 and r.data["data"]["status"] == "completed", r.data
    r = manager.post(f"/api/v1/appointments/{appt1['id']}/cancel/", {}, format="json")
    assert r.status_code == 200 and r.data["data"]["status"] == "cancelled", r.data

    print(
        "ITER4 SMOKE PASSED: appointment create/RBAC, availability conflict "
        "detection, agenda, confirm/complete/cancel/no-show workflow, "
        "reschedule (with overlap guard) and notifications all OK."
    )


if __name__ == "__main__":
    main()