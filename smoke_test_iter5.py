"""Iteration 5 smoke test: Reporting & Analytics.

Builds a small dataset (property/unit/lease, invoices, a payment, a resolved
ticket, an upcoming appointment) and verifies the role-scoped report endpoints.

Run with:

    $env:DATABASE_URL="sqlite:///db.sqlite3"
    $env:DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1"
    & ".venv\\Scripts\\python.exe" smoke_test_iter5.py
"""
import os
import time
from decimal import Decimal

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ["DATABASE_URL"] = "sqlite:///db.sqlite3"
os.environ["DJANGO_ALLOWED_HOSTS"] = "testserver,localhost,127.0.0.1"
os.environ["DJANGO_DEBUG"] = "True"

django.setup()

from rest_framework.test import APIClient  # noqa: E402

from apps.accounts.models import Role, RoleSlug, Tenant, User  # noqa: E402

PASSWORD = "Passw0rd!234"
RENT = "800.00"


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
    admin_email = f"iter5-admin+{run}@crm.dev"
    User.objects.create_superuser(
        email=admin_email, password=PASSWORD, name="Iter5 Admin"
    )
    login(admin, admin_email)

    manager_role = Role.objects.get(name=RoleSlug.PROPERTY_MANAGER)
    support_role = Role.objects.get(name=RoleSlug.SUPPORT_AGENT)
    manager_email = f"iter5-manager+{run}@crm.dev"
    support_email = f"iter5-support+{run}@crm.dev"
    provision(admin, "Alice Manager", manager_email, manager_role)
    provision(admin, "Sam Support", support_email, support_role)

    manager = APIClient()
    login(manager, manager_email)
    support = APIClient()
    login(support, support_email)
    support_id = str(User.objects.get(email=support_email).id)

    tenant = APIClient()
    tenant_email = f"iter5-tenant+{run}@crm.dev"
    tenant_user_id = register(tenant, "Bob Tenant", tenant_email)
    login(tenant, tenant_email)
    tenant_profile = Tenant.objects.get(user_id=tenant_user_id)

    other = APIClient()
    other_email = f"iter5-other+{run}@crm.dev"
    register(other, "Cara Other", other_email)
    login(other, other_email)

    # --- dataset ---
    r = manager.post(
        "/api/v1/properties/",
        {"name": "Iter5 Tower", "address_line": "5 Test Way", "city": "Harare"},
        format="json",
    )
    property_id = r.data["data"]["id"]
    r = manager.post(
        f"/api/v1/properties/{property_id}/units/",
        {"unit_number": "D9", "type": "apartment", "rent_amount": RENT},
        format="json",
    )
    unit_id = r.data["data"]["id"]
    r = manager.post(
        "/api/v1/leases/",
        {
            "tenant_id": str(tenant_profile.id),
            "unit_id": unit_id,
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "rent_amount": RENT,
        },
        format="json",
    )
    lease_id = r.data["data"]["id"]
    manager.post(f"/api/v1/leases/{lease_id}/activate/", {}, format="json")

    r = manager.post(
        f"/api/v1/leases/{lease_id}/invoices/", {"through": "2026-04-30"}, format="json"
    )
    invoice_ids = [i["id"] for i in r.data["data"]]
    assert len(invoice_ids) >= 4, r.data

    # one fully paid invoice -> revenue; the rest stay unpaid -> arrears
    tenant.post(
        f"/api/v1/invoices/{invoice_ids[0]}/payments/",
        {"amount": RENT, "method": "mobile_money"},
        format="json",
    )

    # a resolved maintenance ticket
    r = tenant.post(
        "/api/v1/tickets/",
        {"unit_id": unit_id, "title": "Leak", "description": "Pipe leak", "priority": "high"},
        format="json",
    )
    ticket_id = r.data["data"]["id"]
    manager.post(
        f"/api/v1/tickets/{ticket_id}/status/",
        {"status": "resolved"},
        format="json",
    )

    # an upcoming appointment
    manager.post(
        "/api/v1/appointments/",
        {
            "property_id": property_id,
            "unit_id": unit_id,
            "assigned_to": support_id,
            "title": "Annual inspection",
            "date": "2026-12-20T09:00:00Z",
        },
        format="json",
    )

    # --- dashboard ---
    r = manager.get("/api/v1/reports/dashboard/")
    assert r.status_code == 200, r.data
    d = r.data["data"]
    assert d["properties"] == 1, d
    assert d["units"] == 1 and d["occupancy"]["total_units"] == 1, d
    assert d["occupancy"]["occupied"] == 1, d
    assert d["occupancy"]["occupancy_rate"] == 1.0, d
    assert "outstanding" in d["invoices"], d
    assert d["maintenance"]["resolved"] == 1, d
    assert d["appointments"]["upcoming"] == 1, d

    # --- occupancy ---
    r = manager.get("/api/v1/reports/occupancy/")
    o = r.data["data"]
    assert r.status_code == 200 and len(o["items"]) == 1, o
    assert o["totals"]["occupied"] == 1 and o["totals"]["occupancy_rate"] == 1.0, o

    # --- revenue ---
    r = manager.get("/api/v1/reports/revenue/?interval=month")
    rev = r.data["data"]
    assert r.status_code == 200, rev
    assert Decimal(rev["total"]) == Decimal(RENT), rev
    assert "mobile_money" in rev["by_method"], rev
    assert len(rev["points"]) >= 1, rev

    # --- arrears ---
    r = manager.get("/api/v1/reports/arrears/")
    arr = r.data["data"]
    assert r.status_code == 200, arr
    assert Decimal(arr["total_outstanding"]) > Decimal("0.00"), arr
    assert len(arr["buckets"]) == 5, arr
    assert arr["debtors"] and arr["debtors"][0]["tenant_name"] == "Bob Tenant", arr

    # --- maintenance + leases ---
    r = manager.get("/api/v1/reports/maintenance/")
    m = r.data["data"]
    assert r.status_code == 200 and m["resolved"] == 1, m
    assert m["by_status"].get("resolved") == 1, m
    assert m["avg_resolution_hours"] is not None, m

    r = manager.get("/api/v1/reports/leases/")
    l = r.data["data"]
    assert r.status_code == 200 and l["by_status"].get("active") == 1, l
    assert l["expiring_90"] == 1, l  # lease ends within 90 days of "today" (2026-10-12)

    # --- RBAC scoping ---
    r = tenant.get("/api/v1/reports/dashboard/")
    assert r.status_code == 200, r.data
    td = r.data["data"]
    assert td["properties"] == 1 and td["units"] == 1, td
    assert td["invoices"]["outstanding"] and Decimal(td["invoices"]["outstanding"]) > 0, td

    r = other.get("/api/v1/reports/dashboard/")
    od = r.data["data"]
    assert od["properties"] == 0 and od["units"] == 0 and od["tenants"] == 0, od

    r = support.get("/api/v1/reports/dashboard/")
    assert r.data["data"]["properties"] >= 1, r.data

    print(
        "ITER5 SMOKE PASSED: dashboard, occupancy, revenue, arrears (aging + "
        "debtors), maintenance and lease reports all OK with role-scoped access."
    )


if __name__ == "__main__":
    main()