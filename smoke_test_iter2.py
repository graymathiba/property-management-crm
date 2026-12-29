"""Iteration 2 smoke test: Leases & Payments + Chat REST/WebSocket.

Assumes the database already has roles seeded (manage.py seed_roles) and the
Iteration 1 smoke test has been run (or that a fresh admin@crm.dev exists).
Run with:

    $env:DATABASE_URL="sqlite:///db.sqlite3"
    $env:DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1"
    & ".venv\\Scripts\\python.exe" smoke_test_iter2.py
"""
import asyncio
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


def run_chat_checks(tenant, manager, manager_user, support_user):
    manager_id = str(manager_user.id)
    support_id = str(support_user.id)

    r = tenant.get(f"/api/v1/chat/rooms/with/{manager_id}/")
    assert r.status_code == 200, r.data
    room_id = r.data["data"]["roomId"]

    r = tenant.post(
        "/api/v1/chat/messages/",
        {"receiverId": manager_id, "content": "Hello manager", "clientId": "c1"},
        format="json",
    )
    assert r.status_code == 201, r.data
    msg_id = r.data["data"]["id"]

    # idempotent retry with same clientId -> 200, same message
    r = tenant.post(
        "/api/v1/chat/messages/",
        {"receiverId": manager_id, "content": "Hello manager", "clientId": "c1"},
        format="json",
    )
    assert r.status_code == 200 and r.data["data"]["id"] == msg_id, r.data

    # manager sees the conversation with one unread
    r = manager.get("/api/v1/chat/conversations/")
    conv = [c for c in r.data["data"] if c["roomId"] == room_id]
    assert conv and conv[0]["unreadCount"] == 1, r.data

    r = manager.post(f"/api/v1/chat/rooms/{room_id}/read/", {}, format="json")
    assert r.status_code == 200 and r.data["data"]["updated"] == 1, r.data

    r = manager.post(
        f"/api/v1/chat/messages/{msg_id}/reaction/",
        {"emoji": "thumbsup", "action": "add"},
        format="json",
    )
    assert r.status_code == 200 and "thumbsup" in r.data["data"]["reactions"], r.data

    r = tenant.get("/api/v1/chat/users/?q=Alice")
    assert r.status_code == 200 and any(u["userId"] == manager_id for u in r.data["data"]), r.data

    r = tenant.get("/api/v1/chat/profile/me/")
    assert r.data["data"]["short_code"].startswith("GRY-"), r.data

    # tenant <-> support is allowed
    r = tenant.post(
        "/api/v1/chat/messages/",
        {"receiverId": support_id, "content": "Need help"},
        format="json",
    )
    assert r.status_code == 201, r.data


def run_ws_check(manager, tenant_user):
    from channels.routing import URLRouter
    from channels.testing import WebsocketCommunicator
    from rest_framework_simplejwt.tokens import AccessToken

    from apps.chat.middleware import JwtAuthMiddleware
    from apps.chat.routing import websocket_urlpatterns

    app = JwtAuthMiddleware(URLRouter(websocket_urlpatterns))

    async def scenario():
        token = str(AccessToken.for_user(manager))
        comm = WebsocketCommunicator(app, f"/ws/chat/?token={token}")
        connected, _ = await comm.connect()
        assert connected, "WebSocket failed to connect"
        await comm.send_json_to(
            {
                "event": "send_message",
                "data": {
                    "receiverId": str(tenant_user.id),
                    "content": "Hello from WS",
                    "clientId": "ws-1",
                },
            }
        )
        ack = None
        for _ in range(5):
            frame = await comm.receive_json_from(timeout=5)
            if frame.get("event") == "message_ack":
                ack = frame
                break
        await comm.send_json_to({"event": "ping", "data": {}})
        pong = None
        for _ in range(5):
            frame = await comm.receive_json_from(timeout=5)
            if frame.get("event") == "pong":
                pong = frame
                break
        await comm.disconnect()
        assert ack is not None, "no message_ack received over WebSocket"
        assert pong is not None, "no pong received over WebSocket"

    asyncio.run(scenario())


def main():
    run = str(int(time.time()))
    admin = APIClient()
    admin_email = f"iter2-admin+{run}@crm.dev"
    User.objects.create_superuser(email=admin_email, password=PASSWORD, name="Iter2 Admin")
    login(admin, admin_email)

    manager_role = Role.objects.get(name=RoleSlug.PROPERTY_MANAGER)
    support_role = Role.objects.get(name=RoleSlug.SUPPORT_AGENT)

    manager_email = f"iter2-manager+{run}@crm.dev"
    support_email = f"iter2-support+{run}@crm.dev"
    provision(admin, "Alice Manager", manager_email, manager_role)
    provision(admin, "Sam Support", support_email, support_role)

    manager = APIClient()
    login(manager, manager_email)
    manager_user = User.objects.get(email=manager_email)
    support = APIClient()
    login(support, support_email)

    tenant = APIClient()
    tenant_email = f"iter2-tenant+{run}@crm.dev"
    tenant_user_id = register(tenant, "Bob Tenant", tenant_email)
    login(tenant, tenant_email)
    tenant_user = User.objects.get(id=tenant_user_id)
    tenant_profile_id = str(Tenant.objects.get(user_id=tenant_user_id).id)

    other = APIClient()
    other_email = f"iter2-other+{run}@crm.dev"
    register(other, "Cara Other", other_email)
    other_user = User.objects.get(email=other_email)

    # property + unit
    r = manager.post(
        "/api/v1/properties/",
        {"name": "Iter2 Tower", "address_line": "1 Test Way", "city": "Harare"},
        format="json",
    )
    assert r.status_code == 201, r.data
    property_id = r.data["data"]["id"]
    r = manager.post(
        f"/api/v1/properties/{property_id}/units/",
        {"unit_number": "A1", "type": "apartment", "rent_amount": "500.00"},
        format="json",
    )
    assert r.status_code == 201, r.data
    unit_id = r.data["data"]["id"]

    # lease
    r = manager.post(
        "/api/v1/leases/",
        {
            "tenant_id": tenant_profile_id,
            "unit_id": unit_id,
            "start_date": "2026-01-01",
            "end_date": "2026-03-31",
            "rent_amount": "500.00",
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    lease_id = r.data["data"]["id"]

    # unit is now occupied
    r = manager.get(f"/api/v1/units/?search=A1")
    assert any(u["status"] == "occupied" for u in r.data["data"]["results"]), r.data

    # tenant cannot create a lease (RBAC)
    r = tenant.post(
        "/api/v1/leases/",
        {
            "tenant_id": tenant_profile_id,
            "unit_id": unit_id,
            "start_date": "2026-01-01",
            "end_date": "2026-02-01",
            "rent_amount": "1.00",
        },
        format="json",
    )
    assert r.status_code == 403, r.data

    # generate monthly invoices (Jan, Feb, Mar)
    r = manager.post(
        f"/api/v1/leases/{lease_id}/invoices/", {"through": "2026-03-31"}, format="json"
    )
    assert r.status_code == 201 and len(r.data["data"]) >= 3, r.data
    invoice_ids = [i["id"] for i in r.data["data"]]

    # tenant sees own invoices only
    r = tenant.get("/api/v1/invoices/")
    assert r.status_code == 200 and len(r.data["data"]["results"]) >= 3, r.data

    # partial then full payment
    inv = invoice_ids[0]
    r = tenant.post(
        f"/api/v1/invoices/{inv}/payments/",
        {"amount": "200.00", "method": "mobile_money"},
        format="json",
    )
    assert r.status_code == 201 and r.data["data"]["status"] == "success", r.data
    r = tenant.get(f"/api/v1/invoices/{inv}/")
    assert r.data["data"]["status"] == "partially_paid", r.data
    r = tenant.post(
        f"/api/v1/invoices/{inv}/payments/", {"amount": "300.00", "method": "cash"}, format="json"
    )
    assert r.status_code == 201, r.data
    r = tenant.get(f"/api/v1/invoices/{inv}/")
    assert r.data["data"]["status"] == "paid", r.data

    # overpayment rejected (409)
    r = tenant.post(
        f"/api/v1/invoices/{invoice_ids[1]}/payments/",
        {"amount": "999999.00"},
        format="json",
    )
    assert r.status_code == 409, r.data

    # gateway checkout + webhook settles invoice
    r = tenant.post(
        f"/api/v1/invoices/{invoice_ids[1]}/checkout/",
        {"gateway": "stripe", "method": "card"},
        format="json",
    )
    assert r.status_code == 201 and "checkout" in r.data["data"], r.data
    reference = r.data["data"]["checkout"]["reference"]
    anon = APIClient()
    r = anon.post(f"/api/v1/payments/webhook/{reference}/", {"status": "succeeded"}, format="json")
    assert r.status_code == 200 and r.data["data"]["status"] == "success", r.data
    r = tenant.get(f"/api/v1/invoices/{invoice_ids[1]}/")
    assert r.data["data"]["status"] == "paid", r.data

    # activate lease so tenant<->manager messaging is permitted
    r = manager.post(f"/api/v1/leases/{lease_id}/activate/", {}, format="json")
    assert r.status_code == 200 and r.data["data"]["status"] == "active", r.data

    # --- chat REST ---
    run_chat_checks(
        tenant, manager, manager_user, User.objects.get(email=support_email)
    )

    # tenant cannot message an unrelated tenant
    r = tenant.post(
        "/api/v1/chat/messages/",
        {"receiverId": str(other_user.id), "content": "hi"},
        format="json",
    )
    assert r.status_code == 403, r.data

    # notifications present and markable
    r = tenant.get("/api/v1/notifications/")
    assert r.status_code == 200 and r.data["data"]["count"] >= 1, r.data
    r = tenant.post("/api/v1/notifications/read_all/", {}, format="json")
    assert r.status_code == 200, r.data

    # --- chat WebSocket ---
    run_ws_check(manager_user, tenant_user)

    print(
        "ITER2 SMOKE PASSED: leases, recurring invoices, payments, gateway "
        "checkout/webhook, RBAC scoping, notifications, chat REST + WebSocket all OK."
    )


if __name__ == "__main__":
    main()