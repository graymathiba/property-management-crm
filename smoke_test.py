"""One-off smoke test for the scaffolded API."""

import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ["DATABASE_URL"] = "sqlite:///db.sqlite3"
os.environ["DJANGO_ALLOWED_HOSTS"] = "testserver,localhost,127.0.0.1"
os.environ["DJANGO_DEBUG"] = "True"

django.setup()

from rest_framework.test import APIClient  # noqa: E402
from apps.accounts.models import Role, RoleSlug, User  # noqa: E402

a = APIClient()
b = APIClient()
c = APIClient()

# superuser via ORM
admin = User.objects.create_superuser(
    email="admin@crm.dev", password="AdminPass123!", name="Root Admin"
)

# --- login as super admin ---
r = a.post("/api/v1/auth/login/", {"email": "admin@crm.dev", "password": "AdminPass123!"}, format="json")
assert r.status_code == 200 and r.data["success"] is True, r.data
token = r.data["data"]["tokens"]["access"]
a.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

# --- admin provisions a property manager ---
manager_role = Role.objects.get(name=RoleSlug.PROPERTY_MANAGER)
r = a.post(
    "/api/v1/users/",
    {"name": "Alice Manager", "email": "alice@crm.dev", "password": "ManagerPass123!", "role": str(manager_role.id)},
    format="json",
)
assert r.status_code == 201, r.data
manager_id = r.data["data"]["id"]

# --- manager login ---
r = b.post("/api/v1/auth/login/", {"email": "alice@crm.dev", "password": "ManagerPass123!"}, format="json")
assert r.status_code == 200, r.data
b.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['data']['tokens']['access']}")

# --- manager creates a property ---
r = b.post(
    "/api/v1/properties/",
    {"name": "Sunset Apartments", "address_line": "1 Main St", "city": "Harare"},
    format="json",
)
assert r.status_code == 201, r.data
property_id = r.data["data"]["id"]
assert r.data["data"]["manager"]["email"] == "alice@crm.dev"

# --- manager adds a unit to the property ---
r = b.post(
    f"/api/v1/properties/{property_id}/units/",
    {"unit_number": "A1", "type": "apartment", "rent_amount": "450.00", "status": "vacant"},
    format="json",
)
assert r.status_code == 201, r.data
unit_id = r.data["data"]["id"]

# --- page-size + envelope list ---
r = b.get(f"/api/v1/properties/{property_id}/units/")
assert r.status_code == 200 and r.data["data"][0]["id"] == unit_id, r.data

# --- register a tenant ---
r = c.post(
    "/api/v1/auth/register/",
    {"name": "Bob Tenant", "email": "bob@crm.dev", "password": "TenantPass123!", "phone": "+263700000"},
    format="json",
)
assert r.status_code == 201, r.data
r = c.post("/api/v1/auth/login/", {"email": "bob@crm.dev", "password": "TenantPass123!"}, format="json")
c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['data']['tokens']['access']}")

# --- tenant cannot create a property (RBAC) ---
r = c.post("/api/v1/properties/", {"name": "Nope", "address_line": "x"}, format="json")
assert r.status_code == 403, r.data
# --- tenant sees no properties (data scoping) ---
r = c.get("/api/v1/properties/")
assert r.status_code == 200 and r.data["data"]["results"] == [], r.data

# --- tenant cannot add units (RBAC) ---
r = c.post(
    f"/api/v1/properties/{property_id}/units/",
    {"unit_number": "B1", "type": "apartment", "rent_amount": "300.00"},
    format="json",
)
assert r.status_code == 403, r.data

# --- manager soft-deletes own property, visible list excludes it ---
r = b.delete(f"/api/v1/properties/{property_id}/")
assert r.status_code == 200, r.data
r = b.get("/api/v1/properties/")
assert all(i["id"] != property_id for i in r.data["data"]["results"]), r.data

# --- unauth request returns 401 in envelope ---
d = APIClient()
r = d.get("/api/v1/properties/")
assert r.status_code == 401 and r.data == {
    "success": False,
    "data": None,
    "error": {"detail": "Authentication credentials were not provided."},
}, r.data

print(
    "SMOKE TEST PASSED: login, RBAC provisioning, properties & unit CRUD, "
    "data scoping, soft delete, envelope responses all OK."
)