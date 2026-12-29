# Property Management CRM — Django REST API

RBAC-secured backend for managing properties, units, tenants, leases, rent &
payments, maintenance tickets and communications.

Stack: **Django 5 + Django REST Framework + PostgreSQL** (JWT auth via
`djangorestframework-simplejwt`, OpenAPI via `drf-spectacular`, background jobs
via Celery/Redis).

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

copy .env.example .env        # set DATABASE_URL to your PostgreSQL
python manage.py migrate
python manage.py seed_roles   # creates the 4 RBAC roles
python manage.py createsuperuser
python manage.py runserver
```

Open the interactive docs at `http://127.0.0.1:8000/api/docs/` (raw schema:
`/api/schema/`).

## Architecture layout

```
config/                      Django settings, root URLs, Celery app, wsgi/asgi
apps/
  core/                      Base models, `{success,data,error}` envelope,
                             exception handler, pagination, RBAC permissions,
                             health probe
  accounts/                  ROLES, USERS (custom), TENANTS + JWT auth + user mgmt
  properties/                PROPERTIES, UNITS         <- reference module (full CRUD)
  leasing/                   LEASES, INVOICES, PAYMENTS + scheduled jobs (tasks.py)
  maintenance/               MAINTENANCE_TICKETS, MESSAGES (schema + admin)
  scheduling/                APPOINTMENTS (+ reminder task)
  notifications/             NOTIFICATIONS (schema + admin)
  reporting/                 read-only analytics (dashboard, occupancy, revenue,
                             arrears, maintenance, leases)
docker/entrypoint.sh         migrate + collectstatic on container start
Dockerfile, docker-compose.yml, .github/workflows/ci.yml   deployment + CI
```

## Design conventions

- **Every response** uses the standard envelope `{ success, data, error }`
  (see `apps/core/responses.py`, wired via the DRF exception handler and
  `StandardPagination`).
- **Validation** happens in serializers (route level) before services run.
- **Business logic** lives in a service layer (`apps/*/services.py`); viewsets
  stay thin.
- **RBAC**: four seeded roles (`super_admin`, `property_manager`, `tenant`,
  `support_agent`) enforced by permission classes in
  `apps/core/permissions.py` plus role-scoped querysets (e.g. a manager only
  sees their own properties).
- **Data integrity**: UUID PKs, `on_delete=PROTECT` on financial/contractual
  FKs, unique constraints, indexes on lookup columns, soft delete for
  `Property`.
- UUID PKs keep API IDs non-guessable; `CREATED_AT`/`UPDATED_AT` audit columns
  on every domain table.

## API reference (implemented now)

| Method | Endpoint                    | Access                              |
| ------ | --------------------------- | ----------------------------------- |
| POST   | `/api/v1/auth/register/`    | Public (creates tenant)             |
| POST   | `/api/v1/auth/login/`       | Public → `{user, tokens}`           |
| POST   | `/api/v1/auth/token/refresh/` | Public (JWT refresh)              |
| GET    | `/api/v1/auth/me/`          | Any authenticated                   |
| POST   | `/api/v1/auth/change-password/` | Any authenticated               |
| GET/POST/PATCH/DELETE | `/api/v1/users/`       | Super admin only                    |
| GET/POST/PATCH/DELETE | `/api/v1/roles/`       | Super admin only                    |
| GET/POST | `/api/v1/properties/`     | GET: all auth'd; POST: manager/admin|
| GET/PATCH/DELETE | `/api/v1/properties/{id}/` | manager (own) / admin          |
| GET/POST | `/api/v1/properties/{id}/units/` | GET: auth'd; POST: manager/admin|
| GET/PATCH/DELETE | `/api/v1/units/{id}/`  | manager (own) / admin               |
| GET/POST | `/api/v1/leases/`          | GET: scoped; POST: manager/admin    |
| GET/PATCH | `/api/v1/leases/{id}/`    | manager (own) / admin               |
| GET/POST | `/api/v1/leases/{id}/invoices/` | GET: list; POST: generate monthly |
| POST | `/api/v1/leases/{id}/activate\|terminate\|expire\|renew/` | manager (own) / admin |
| GET/PATCH | `/api/v1/invoices/`      | GET: scoped; PATCH: manager/admin   |
| GET/POST | `/api/v1/invoices/{id}/payments/` | GET: scoped; POST: tenant owner / manager |
| POST | `/api/v1/invoices/{id}/pay/` | record manual payment (alias)     |
| POST | `/api/v1/invoices/{id}/checkout/` | tenant owner / manager (gateway) |
| POST | `/api/v1/invoices/{id}/issue/` | manager (own) / admin           |
| GET  | `/api/v1/payments/`         | role-scoped                         |
| POST | `/api/v1/payments/webhook/{reference}/` | Public (gateway callback) |
| GET  | `/api/v1/notifications/`    | own notifications                   |
| PATCH | `/api/v1/notifications/{id}/` | mark one read                    |
| POST | `/api/v1/notifications/read_all/` | mark all read                 |
| GET  | `/api/v1/chat/conversations/` | own conversation list             |
| GET  | `/api/v1/chat/rooms/with/{peer_id}/` | derive room + authorization |
| GET  | `/api/v1/chat/rooms/{room_id}/messages/` | participant-only history |
| POST | `/api/v1/chat/rooms/{room_id}/read/` | mark room read                |
| GET/POST | `/api/v1/tickets/`       | GET: role-scoped; POST: tenant owner / manager / admin |
| GET/PATCH | `/api/v1/tickets/{id}/` | GET: scoped; PATCH: manager (own) / admin |
| POST | `/api/v1/tickets/{id}/assign/` | manager (own) / admin          |
| POST | `/api/v1/tickets/{id}/status/` | manager / assignee / admin     |
| POST | `/api/v1/tickets/{id}/cancel/` | tenant owner / manager / admin |
| GET/POST | `/api/v1/tickets/{id}/messages/` | ticket thread (participants) |
| GET/POST | `/api/v1/appointments/`  | GET: role-scoped; POST: manager (own) / admin |
| GET/PATCH | `/api/v1/appointments/{id}/` | GET: scoped; PATCH: manager / assignee / admin |
| POST | `/api/v1/appointments/{id}/confirm\|complete\|cancel\|no-show/` | manager / assignee / admin |
| POST | `/api/v1/appointments/{id}/reschedule/` | manager / assignee / admin |
| GET  | `/api/v1/appointments/agenda/?from&to` | role-scoped calendar |
| GET  | `/api/v1/appointments/availability/?assigned_to&date` | busy slots + free/busy check |
| POST | `/api/v1/chat/messages/`    | send message (idempotent via clientId) |
| POST | `/api/v1/chat/messages/{id}/reaction/` | toggle emoji reaction     |
| GET  | `/api/v1/chat/users/?q=`    | search messageable peers            |
| GET  | `/api/v1/chat/profile/me/`  | short code + presence               |
| WS   | `/ws/chat/?token=<jwt>`     | realtime chat (see below)           |
| GET  | `/api/v1/reports/dashboard/` | role-scoped headline KPIs          |
| GET  | `/api/v1/reports/occupancy/` | per-property occupancy breakdown   |
| GET  | `/api/v1/reports/revenue/?from&to&interval=` | collected timeline + by method |
| GET  | `/api/v1/reports/arrears/`   | outstanding totals, aging buckets, top debtors |
| GET  | `/api/v1/reports/maintenance/` | ticket status/priority mix + avg resolution |
| GET  | `/api/v1/reports/leases/`    | lease status mix + upcoming expiries |
| GET  | `/health/`                   | Public liveness/readiness probe    |

Requests are authorized with `Authorization: Bearer <access-token>`.

### Realtime chat (WebSocket)

`ws/chat/?token=<access-token>` speaks a JSON envelope `{"event": ..., "data": {...}}`
mirroring the GryChat protocol: `send_message`/`message_ack`/`message_error`,
`new_message`, `get_messages`/`messages_history`, `get_conversations`/`conversations`,
`typing_status`, `read_receipt`, `reaction`, `presence:joined`/`presence:left`,
`ping`/`pong`. Room ids are deterministic: the two participant UUIDs sorted and
joined with `_`. Messaging is authorized pair-wise (tenant↔manager of an active
lease unit, tenant↔support, manager↔support).

### Example flow

```bash
# 1. Login as a manager (provisioned by super admin via POST /api/v1/users/)
curl -X POST http://127.0.0.1:8000/api/v1/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"email":"alice@crm.dev","password":"ManagerPass123!"}'

# 2. Create a property (uses the token from step 1)
curl -X POST http://127.0.0.1:8000/api/v1/properties/ \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"name":"Sunset Apartments","address_line":"1 Main St","city":"Harare"}'

# 3. Add a unit to it
curl -X POST http://127.0.0.1:8000/api/v1/properties/<property-id>/units/ \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"unit_number":"A1","type":"apartment","rent_amount":"450.00"}'
```

## Verification

`smoke_test.py` is a dependency-free end-to-end check (login, RBAC
provisioning, property/unit CRUD, tenant isolation, soft delete, envelope
errors). `smoke_test_iter2.py` covers the Leasing & Payments and Chat modules
(lease lifecycle, recurring invoices, manual + gateway payments, RBAC scoping,
notifications, chat REST and WebSocket). `smoke_test_iter3.py` covers the
Maintenance module (tenant ticket creation + RBAC scoping, assignment, the
status workflow with invalid-transition guards, the multi-party ticket thread
with read receipts and notifications, and tenant self-cancel). `smoke_test_iter4.py`
covers Scheduling (appointment create + RBAC scoping, per-assignee availability
conflict detection, the agenda endpoint, the confirm/complete/cancel/no-show
workflow, reschedule with overlap guard, and notifications). `smoke_test_iter5.py`
covers Reporting (dashboard, occupancy, revenue, arrears with aging + debtors,
maintenance and lease reports, all role-scoped). `smoke_test_iter6.py` covers the
Celery background jobs (run eagerly) — expired-lease sweep, overdue-invoice
refresh, rent reminders, lease-expiry alerts and appointment reminders.
`smoke_test_iter7.py` covers production hardening (health probe, security
settings with `DEBUG` off, deploy check and container/CI artifacts):

```bash
set DATABASE_URL=sqlite:///db.sqlite3
python manage.py migrate
python manage.py seed_roles
python smoke_test.py
python smoke_test_iter2.py
python smoke_test_iter3.py
python smoke_test_iter4.py
python smoke_test_iter5.py
python smoke_test_iter6.py
python smoke_test_iter7.py
```

> Note: `smoke_test.py` seeds fixed emails, so run the suite on a fresh
> `db.sqlite3` (each iteration script after it uses unique emails).

## Background jobs (Celery)

Scheduled jobs live in `apps/*/tasks.py` and are registered in the Celery beat
schedule (`config/celery.py`): `mark_expired_leases`, `refresh_overdue_invoices`,
`send_lease_expiry_alerts`, `send_rent_reminders`, `send_appointment_reminders`.

```bash
# worker
.venv\Scripts\celery -A config worker -l info
# scheduler (beat)
.venv\Scripts\celery -A config beat -l info
```

Set `CELERY_TASK_ALWAYS_EAGER=True` to run tasks synchronously (used by the
smoke tests and CI).

## Deployment (Docker)

`Dockerfile` (served by Daphne for HTTP + WebSocket) + `docker-compose.yml`
(Postgres, Redis, web, Celery worker, Celery beat):

```bash
docker compose up --build        # web on http://localhost:8000
```

`docker/entrypoint.sh` runs `migrate` and `collectstatic` on boot; set
`SEED_ROLES=true` to seed the RBAC roles on first start. With `DJANGO_DEBUG=False`
the production security settings (HTTPS redirect/HSTS/cookie flags) are enforced;
`/health/` is exempt from the HTTPS redirect so internal probes can reach it.

CI (`.github/workflows/ci.yml`) runs system checks, migration drift, schema
warnings, and all smoke tests on every push/PR.
