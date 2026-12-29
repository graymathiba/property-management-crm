"""Iteration 3 smoke test: Leases are reused to enable tenant self-service,
then Maintenance tickets (create/RBAC/assignment/status workflow/thread) are
exercised end-to-end.

Run with:

    $env:DATABASE_URL="sqlite:///db.sqlite3"
    $env:DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1"
    & ".venv\\Scripts\\python.exe" smoke_test_iter3.py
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


def main():
    run = str(int(time.time()))
    admin = APIClient()
    admin_email = f"iter3-admin+{run}@crm.dev"
    User.objects.create_superuser(
        email=admin_email, password=PASSWORD, name="Iter3 Admin"
    )
    login(admin, admin_email)

    manager_role = Role.objects.get(name=RoleSlug.PROPERTY_MANAGER)
    support_role = Role.objects.get(name=RoleSlug.SUPPORT_AGENT)

    manager_email = f"iter3-manager+{run}@crm.dev"
    support_email = f"iter3-support+{run}@crm.dev"
    provision(admin, "Alice Manager", manager_email, manager_role)
    provision(admin, "Sam Support", support_email, support_role)

    manager = APIClient()
    login(manager, manager_email)
    support = APIClient()
    login(support, support_email)
    support_user = User.objects.get(email=support_email)
    manager_user = User.objects.get(email=manager_email)

    tenant = APIClient()
    tenant_email = f"iter3-tenant+{run}@crm.dev"
    tenant_user_id = register(tenant, "Bob Tenant", tenant_email)
    login(tenant, tenant_email)
    tenant_profile = Tenant.objects.get(user_id=tenant_user_id)

    other = APIClient()
    other_email = f"iter3-other+{run}@crm.dev"
    register(other, "Cara Other", other_email)
    login(other, other_email)

    # --- property + unit + active lease ---
    r = manager.post(
        "/api/v1/properties/",
        {"name": "Iter3 Tower", "address_line": "3 Test Way", "city": "Harare"},
        format="json",
    )
    assert r.status_code == 201, r.data
    property_id = r.data["data"]["id"]
    r = manager.post(
        f"/api/v1/properties/{property_id}/units/",
        {"unit_number": "B7", "type": "apartment", "rent_amount": "650.00"},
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
            "rent_amount": "650.00",
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    lease_id = r.data["data"]["id"]
    r = manager.post(f"/api/v1/leases/{lease_id}/activate/", {}, format="json")
    assert r.status_code == 200, r.data

    # --- tenant reports an issue ---
    r = tenant.post(
        "/api/v1/tickets/",
        {
            "unit_id": unit_id,
            "title": "Leaking tap",
            "description": "Kitchen tap is dripping constantly.",
            "priority": "high",
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    ticket = r.data["data"]
    ticket_id = ticket["id"]
    assert ticket["status"] == "open", r.data
    assert ticket["tenant"]["user"]["email"] == tenant_email, r.data

    # manager was notified about the new ticket
    r = manager.get("/api/v1/notifications/")
    assert r.status_code == 200 and r.data["data"]["count"] >= 1, r.data

    # tenant cannot report against a unit they do not lease
    r = tenant.post(
        "/api/v1/tickets/",
        {"unit_id": str(property_id), "title": "x", "description": "y"},
        format="json",
    )
    assert r.status_code in (400, 403), r.data

    # manager can read it; an unrelated tenant cannot (404; empty list)
    r = manager.get(f"/api/v1/tickets/{ticket_id}/")
    assert r.status_code == 200, r.data
    r = other.get(f"/api/v1/tickets/{ticket_id}/")
    assert r.status_code == 404, r.data
    r = other.get("/api/v1/tickets/")
    assert r.data["data"]["count"] == 0, r.data

    # tenant may not assign a ticket
    r = tenant.post(
        f"/api/v1/tickets/{ticket_id}/assign/",
        {"assigned_to": str(manager_user.id)},
        format="json",
    )
    assert r.status_code == 403, r.data

    # manager assigns to support -> status auto-advances to 'assigned'
    r = manager.post(
        f"/api/v1/tickets/{ticket_id}/assign/",
        {"assigned_to": str(support_user.id)},
        format="json",
    )
    assert r.status_code == 200, r.data
    assert r.data["data"]["status"] == "assigned", r.data
    assert r.data["data"]["assigned_to"]["id"] == str(support_user.id), r.data

    # assignee was notified
    r = support.get("/api/v1/notifications/")
    assert r.status_code == 200 and r.data["data"]["count"] >= 1, r.data

    # invalid transition: assigned -> closed is rejected
    r = manager.post(
        f"/api/v1/tickets/{ticket_id}/status/", {"status": "closed"}, format="json"
    )
    assert r.status_code == 409, r.data

    # valid workflow: assigned -> in_progress -> resolved -> closed
    r = manager.post(
        f"/api/v1/tickets/{ticket_id}/status/",
        {"status": "in_progress"},
        format="json",
    )
    assert r.status_code == 200 and r.data["data"]["status"] == "in_progress", r.data
    r = support.post(
        f"/api/v1/tickets/{ticket_id}/status/",
        {"status": "resolved", "resolution_notes": "Replaced the washer."},
        format="json",
    )
    assert r.status_code == 200 and r.data["data"]["status"] == "resolved", r.data
    assert r.data["data"]["resolved_at"] is not None, r.data
    r = manager.post(
        f"/api/v1/tickets/{ticket_id}/status/", {"status": "closed"}, format="json"
    )
    assert r.status_code == 200 and r.data["data"]["status"] == "closed", r.data

    # --- ticket thread ---
    r = tenant.post(
        f"/api/v1/tickets/{ticket_id}/messages/",
        {"content": "Still dripping a little."},
        format="json",
    )
    assert r.status_code == 201, r.data
    r = support.post(
        f"/api/v1/tickets/{ticket_id}/messages/",
        {"content": "Fixed it today.", "attachments": ["photo.jpg"]},
        format="json",
    )
    assert r.status_code == 201, r.data
    r = tenant.get(f"/api/v1/tickets/{ticket_id}/messages/")
    assert r.status_code == 200 and len(r.data["data"]) == 2, r.data
    # inbound messages (not the viewer's own) are marked read
    inbound = [m for m in r.data["data"] if m["sender"]["email"] != tenant_email]
    assert inbound and all(m["read_at"] for m in inbound), r.data

    r = tenant.get(f"/api/v1/tickets/{ticket_id}/")
    assert r.data["data"]["messages_count"] == 2, r.data

    # unrelated tenant cannot read the thread
    r = other.get(f"/api/v1/tickets/{ticket_id}/messages/")
    assert r.status_code == 404, r.data

    # --- tenant cancels their own ticket ---
    r = tenant.post(
        "/api/v1/tickets/",
        {"unit_id": unit_id, "title": "Broken window", "description": "Cracked pane."},
        format="json",
    )
    assert r.status_code == 201, r.data
    second_id = r.data["data"]["id"]
    r = tenant.post(f"/api/v1/tickets/{second_id}/cancel/", {}, format="json")
    assert r.status_code == 200 and r.data["data"]["status"] == "cancelled", r.data

    # tenant has notifications from status changes / replies
    r = tenant.get("/api/v1/notifications/")
    assert r.status_code == 200 and r.data["data"]["count"] >= 1, r.data

    print(
        "ITER3 SMOKE PASSED: ticket create + RBAC scoping, assignment, status "
        "workflow (invalid-transition guard), multi-party thread + notifications, "
        "and tenant self-cancel all OK."
    )


if __name__ == "__main__":
    main()