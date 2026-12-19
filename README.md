# FastFood Delivery API

[![CI](https://github.com/ikromjonxursanov/Fastfood-delivery-platform-REST-API-project/actions/workflows/ci.yml/badge.svg)](https://github.com/ikromjonxursanov/Fastfood-delivery-platform-REST-API-project/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Django](https://img.shields.io/badge/django-5.2-092E20)
![Coverage](https://img.shields.io/badge/coverage-94%25-brightgreen)
![Tests](https://img.shields.io/badge/tests-326%20passing-brightgreen)

Production-grade delivery platform: a Django REST API and the React customer
app that consumes it.

The API gives a public cached menu, role-based staff access, promo codes,
payments and an auditable order lifecycle that is safe under concurrency. The
frontend is the proof that the contract works: one versioned URL space, one
error envelope, one pagination shape, and an OpenAPI 3 schema that documents
every request, response and error code.

---

## Contents

- [Architecture](#architecture)
- [Frontend](#frontend)
- [Order lifecycle](#order-lifecycle)
- [What makes it production-ready](#what-makes-it-production-ready)
- [Quick start](#quick-start)
- [Environment variables](#environment-variables)
- [API overview](#api-overview)
- [Frontend integration guide](#frontend-integration-guide)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Operations](#operations)

---

## Architecture

```mermaid
flowchart TB
    subgraph clients["Clients"]
        web["Browser"]
    end

    subgraph edge["Edge"]
        spa["nginx + React SPA<br/>serves the app,<br/>proxies /api"]
        nginx["nginx<br/>Django static + media"]
    end

    subgraph app["Application"]
        gunicorn["gunicorn<br/>Django + DRF"]
        worker["Celery worker"]
        beat["Celery beat"]
    end

    subgraph data["Data"]
        pg[("PostgreSQL<br/>constraints, row locks")]
        redis[("Redis<br/>cache, throttles, broker")]
    end

    web -->|HTTPS| spa
    spa -->|"/api/v1/"| gunicorn
    spa -->|"/media/"| nginx
    nginx --> gunicorn
    gunicorn --> pg
    gunicorn --> redis
    gunicorn -.->|enqueue on commit| redis
    redis --> worker
    beat -->|schedule| redis
    worker --> pg
```

### Layers inside the Django app

```mermaid
flowchart LR
    url["urls.py"] --> view["views.py<br/><i>parse, authorise, respond</i>"]
    view --> ser["serializers.py<br/><i>validate, represent</i>"]
    view --> svc["services.py<br/><i>business rules, transactions, locks</i>"]
    view --> sel["selectors.py<br/><i>optimised reads, visibility</i>"]
    svc --> models["models.py<br/><i>schema, constraints, state table</i>"]
    sel --> models
    svc -.->|on_commit| tasks["tasks.py<br/><i>Celery</i>"]
```

**The rule:** a view never touches the ORM and never opens a transaction. Reads
go through `selectors.py`, writes through `services.py`. That is what makes the
same rules apply to an HTTP request, a Celery task and a management command, and
it is why "what does this system actually do?" is answered by reading two files
per app instead of auditing every view.

| Layer | Owns | Never does |
|---|---|---|
| `views.py` | HTTP parsing, permission classes, status codes | business logic, queries, transactions |
| `serializers.py` | field validation, representation | persistence, cross-row rules |
| `services.py` | state changes, money, locks, `transaction.atomic` | HTTP concerns |
| `selectors.py` | querysets, `select_related`, visibility scoping | writes |
| `models.py` | schema, indexes, DB constraints, the transition table | orchestration |
| `tasks.py` | slow and third-party work | anything a request must wait on |

---

## Order lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending: checkout
    pending --> confirmed: staff, or payment
    confirmed --> preparing: staff
    preparing --> on_the_way: staff
    on_the_way --> delivered: staff or assigned courier
    pending --> cancelled: customer or staff
    confirmed --> cancelled: customer or staff
    preparing --> cancelled: staff only
    on_the_way --> cancelled: staff only
    delivered --> [*]
    cancelled --> [*]
```

Transitions are declared once in `Order.ALLOWED_TRANSITIONS` and applied only by
`orders.services.transition_order`, which re-reads the order `FOR UPDATE` before
validating anything. An invalid jump returns **409** with the allowed statuses:

```json
{
  "success": false,
  "error": {
    "code": "INVALID_STATUS_TRANSITION",
    "message": "Cannot change status from 'pending' to 'delivered'.",
    "details": {"current_status": "pending", "allowed_statuses": ["cancelled", "confirmed"]},
    "request_id": "9f2c7a1e4b8d4f2a"
  }
}
```

Every transition writes an `OrderStatusHistory` row — who, when, from, to, why.

**Cancellation rights are asymmetric on purpose.** A customer may cancel while
the order is `pending` or `confirmed`; once the kitchen starts cooking the food
is a real cost and only staff may write it off.

---

## What makes it production-ready

### Concurrency

Three rules are followed everywhere in `services.py`:

1. **Lock before you look.** Any check whose result is written back — stock
   levels, order status, promo usage — happens *after* `select_for_update()` on
   the row being checked.
2. **One global lock order.** Rows are always locked in ascending primary-key
   order, so two transactions can never hold the lock the other needs. Without
   this, two carts containing the same two dishes in opposite order deadlock.
3. **Side effects after commit.** Notifications and cache invalidation run in
   `transaction.on_commit`, so nothing is announced that might still roll back.

Proven by real multi-threaded tests in
[`orders/tests/test_concurrency.py`](orders/tests/test_concurrency.py): the last
portion can only be sold once, ten concurrent checkouts against five portions
yield exactly five orders, opposite-order carts do not deadlock, a double cancel
credits stock once, a single-use promo is redeemed once, and an order cannot be
charged twice.

### Idempotency

`POST /api/v1/orders/` and `POST /api/v1/orders/{id}/pay/` accept an
`Idempotency-Key` header. A retried request replays the original response instead
of creating a second order — the guarantee is a unique constraint in Postgres,
not a cache entry that a flush could erase.

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API
    participant D as Postgres
    C->>A: POST /orders/ (Idempotency-Key: k)
    A->>D: INSERT idempotency(k) -- unique
    D-->>A: ok (we own the key)
    A->>D: create order, reserve stock
    A->>D: store response
    A-->>C: 201 Created
    C->>A: POST /orders/ (same key, retry)
    A->>D: INSERT idempotency(k)
    D-->>A: unique violation
    A->>D: read stored response
    A-->>C: 201 + Idempotent-Replay: true
```

Reusing a key with a *different* body is rejected (`IDEMPOTENCY_KEY_REUSE`)
rather than silently replayed — that is a client bug, and hiding it would drop a
real order. A failed request releases the key so a legitimate retry can proceed.

### Money

Every amount is `DecimalField(max_digits=12, decimal_places=2)`. There is no
`FloatField` anywhere in the project. The receipt's arithmetic identity is a
database constraint, not a convention:

```sql
CHECK (total_price = subtotal_amount - discount_amount + delivery_fee)
CHECK (subtotal = unit_price * quantity)      -- per line
CHECK (discount_amount <= subtotal_amount)
```

### History integrity

`OrderItem` stores a **snapshot** — `item_name`, `item_description`,
`unit_price`. Renaming a dish or changing its price does not rewrite past
receipts, and the foreign key is `SET_NULL`, so even a hard-deleted dish leaves
the line readable. Dishes are archived rather than deleted (`is_archived`).

`reserved_quantity` records how much stock each line actually took out of
inventory. Cancellation returns exactly that number and zeroes it, which makes
restocking idempotent: a double cancel cannot credit twice, and an order created
without a reservation (admin, data import) restocks nothing instead of inventing
inventory.

### Security

| Control | Implementation |
|---|---|
| Authentication | JWT, 15-minute access token, refresh rotation + blacklist on logout |
| Authorisation | 4 roles, object-level permissions, visibility scoped in selectors |
| IDOR | Querysets are scoped per actor; an invisible resource returns **404**, never 403 |
| Enumeration | Orders and payments are addressed by UUID, never by sequential id |
| Mass assignment | Checkout uses an explicit `Serializer`; totals and status are server-side only |
| Rate limiting | Per-IP, per-user and per-endpoint scopes, plus nginx edge limits |
| Uploads | Size, extension **and** Pillow content check; opaque UUID storage paths |
| Email uniqueness | Partial functional unique index on `LOWER(email)` |
| Token revocation | Logout verifies the refresh token belongs to the caller |
| Secrets | `django-environ`; production refuses to boot without `SECRET_KEY` |

Role claims are embedded in the access token **for UI rendering only**.
Authorisation always re-reads the role from the database, so a demoted user
cannot keep elevated access by holding an old token — asserted by a test.

### Performance

- Redis-cached menu, invalidated by bumping a version key (O(1), race-free)
- `select_related` / `prefetch_related` in every selector
- Composite indexes for each hot filter path, plus `CheckConstraint`s
- Query-count regression tests assert **exact** counts, and checkout is proven
  to cost the same for a 1-line cart as for a 10-line one
- `CONN_MAX_AGE` with `CONN_HEALTH_CHECKS`, and a statement timeout

### Graceful degradation

Infrastructure failures degrade the service instead of stopping it, and every
case is covered by a test:

| Failure | Behaviour |
|---|---|
| Redis down | Menu serves from the database; `X-Cache: MISS`; throttles fail **open** with an ERROR log |
| Throttle backend returns garbage | Request allowed, logged at ERROR (DRF would otherwise `len(None)` and 500 every endpoint) |
| Celery broker down | Committed checkouts still return `201`; the dropped notification is logged, never retried into a duplicate order |
| Database or cache unreachable | `/api/v1/health/` reports `503` with per-component detail |

The last one is the subtle one: anything dispatched from
`transaction.on_commit` runs *after* the write succeeded, so letting it raise
would return `500` for a completed order — and the client's retry would then
collide with the stock reservation and promo redemption it had already created.

### Observability

Structured JSON logs with a correlation id on every line. Every response carries
`X-Request-ID`, which also appears in the error envelope — a user's screenshot
leads straight to the log line. The id propagates into Celery tasks, so a
notification failure can be traced back to the checkout that queued it.

---

## Frontend

`frontend/` is a React + TypeScript + Vite single-page app covering the customer
flow: sign up/in → browse the menu → check out → track the order → order
history. Full notes in [frontend/README.md](frontend/README.md).

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173, proxies /api to Django on :8000
```

In development Vite proxies `/api`; in production nginx serves the built SPA and
proxies the same path. The browser only ever sees one origin, so there is no
CORS on the hot path and no preflight on every request.

### What it demonstrates about the API

The frontend is not a mock. Each of these is a backend guarantee the client
actually relies on:

| Backend guarantee | How the app uses it |
|---|---|
| One error envelope with a stable `code` | Every failure becomes one `ApiError`; the UI branches on `code`, never on a message |
| `Idempotency-Key` on checkout | One key per user intent, reused across retries — a double-click cannot create a second order |
| Refresh rotation + blacklisting | A single-flight latch, so five concurrent 401s trigger one refresh instead of five that revoke each other |
| `allowed_next_statuses` on every order | Decides which action buttons render; the state machine is not reimplemented client-side |
| Money as decimal strings | Cart maths runs in integer minor units, so no float ever touches an amount |
| Role claims are rendering-only | Read to choose a screen, never to decide what is permitted |
| `OUT_OF_STOCK` details | `error.details.items` maps dish id → reason, shown on the exact card that failed |

### Screens

| Route | What |
|---|---|
| `/signin`, `/signup` | Register and sign in; registration signs you straight in |
| `/` | Menu, filters, search, cart, promo preview, the single checkout CTA |
| `/orders/:id` | Live status timeline, receipt, cancel while allowed |
| `/orders` | History with filters and pagination |
| `/profile` | Phone and delivery address — required before checkout |

A live order polls every 15 seconds and stops at a terminal status. Polling is
the honest choice for a request/response API; a websocket for a status that
changes four times in half an hour would cost more than it saves.

---

## Quick start

### Local

```bash
git clone https://github.com/ikromjonxursanov/Fastfood-delivery-platform-REST-API-project.git
cd Fastfood-delivery-platform-REST-API-project

python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

cp .env.example .env          # fill in SECRET_KEY and the database settings
createdb fastfood

python manage.py migrate
python manage.py createsuperuser
python manage.py seed_menu    # demo categories, dishes, tags and promo codes
python manage.py runserver
```

Redis is optional locally — the cache degrades to misses and throttling fails
open, both loudly logged. Celery tasks need a broker:

```bash
redis-server                                  # terminal 2
celery -A config worker --loglevel=info       # terminal 3
celery -A config beat   --loglevel=info       # terminal 4
```

### Docker

```bash
cp .env.example .env          # DB_PASSWORD is required
docker compose up --build
```

Brings up Postgres, Redis, gunicorn, a Celery worker, Celery beat and nginx.
Migrations and `collectstatic` run from `entrypoint.sh` in the web container
only. Every service has a healthcheck, and dependents wait for `service_healthy`.

| URL | What |
|---|---|
| `http://localhost/` | The customer app |
| `http://localhost/api/v1/` | API root |
| `http://localhost/api/docs/` | Swagger UI |
| `http://localhost/api/redoc/` | ReDoc |
| `http://localhost/api/schema/` | Raw OpenAPI 3 schema |
| `http://localhost/api/v1/health/` | Liveness/readiness probe |

---

## Environment variables

Full list with defaults in [`.env.example`](.env.example). The ones that matter
most:

| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | — | **Required in production**; boot fails without it |
| `DEBUG` | `False` | `base.py` never defaults it to true |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Production refuses `*` |
| `ADMIN_URL` | `admin/` | Move it off the default path in production |
| `DB_*` | postgres/localhost | `DB_STATEMENT_TIMEOUT_MS` kills runaway queries |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Cache + throttle counters |
| `CELERY_BROKER_URL` | `REDIS_URL` | Use a separate database index |
| `JWT_ACCESS_MINUTES` | `15` | Keep short: access tokens cannot be revoked |
| `JWT_REFRESH_DAYS` | `7` | Rotated and blacklisted on use |
| `CORS_ALLOWED_ORIGINS` | *(empty)* | Comma separated frontend origins |
| `THROTTLE_ANON` / `_USER` | `60/min` / `240/min` | Global ceilings |
| `THROTTLE_AUTH` | `20/hour` | Brute-force protection |
| `THROTTLE_CHECKOUT` | `30/hour` | Checkout mutates inventory |
| `THROTTLE_PROMO` | `15/hour` | Stops promo-code guessing |
| `CACHE_TTL_MENU` | `300` | Seconds |
| `MAX_UPLOAD_SIZE_BYTES` | `2097152` | Keep nginx `client_max_body_size` above it |
| `IDEMPOTENCY_TTL_SECONDS` | `86400` | How long a response stays replayable |
| `ORDER_STALE_AFTER_MINUTES` | `30` | Auto-cancel window for unconfirmed orders |
| `EXPOSE_API_DOCS` | `True` | Turn off on a public deployment |
| `LOG_FORMAT` | `json` | `console` for readable local output |

### Settings layout

```
config/settings/
├── base.py         shared; every value read from the environment
├── local.py        DEBUG on, permissive CORS, console email
├── production.py   HSTS, secure cookies, required SECRET_KEY and ALLOWED_HOSTS
└── test.py         in-memory cache, eager Celery, fast hasher
```

`manage.py` defaults to `config.settings.local`; the container sets
`config.settings.production` explicitly.

---

## API overview

Everything lives under `/api/v1/`. Nothing is served from an unversioned path,
so no client can accidentally depend on one.

### Auth — `/api/v1/auth/`

| Method | Endpoint | Access | Description |
|---|---|---|---|
| POST | `register/` | public | Create a customer account |
| POST | `login/` | public | Obtain access + refresh tokens |
| POST | `token/refresh/` | public | Rotate the refresh token |
| POST | `token/verify/` | public | Verify a token |
| POST | `logout/` | authenticated | Blacklist your own refresh token |
| GET/PATCH | `me/` | authenticated | Read or update own profile |

### Menu — `/api/v1/menu/`

| Method | Endpoint | Access | Description |
|---|---|---|---|
| GET | `categories/` | public | Categories with orderable-item counts |
| GET | `items/` | public | Paginated, filterable dish catalogue |
| GET | `items/{id}/` | public | Dish detail |
| POST/PATCH/DELETE | `categories/`, `items/` | admin | Manage the menu (DELETE archives) |

Filters: `?search=burger`, `?category_slug=drinks`, `?price_min=20000`,
`?price_max=50000`, `?tags=spicy,vegan`, `?is_available=true`, `?in_stock=true`,
`?prep_time_max=15`, `?ordering=-price`, `?page=2`, `?page_size=50`.

### Orders — `/api/v1/orders/`

| Method | Endpoint | Access | Description |
|---|---|---|---|
| GET | `/` | authenticated | Own orders; staff see all, couriers see assigned |
| POST | `/` | authenticated | Place an order (accepts `Idempotency-Key`) |
| GET | `{id}/` | participant | Detail with status history and payments |
| POST | `{id}/cancel/` | owner or staff | Cancel and restore stock |
| PATCH | `{id}/status/` | staff, assigned courier | Advance the workflow |
| POST | `{id}/assign-courier/` | staff | Assign a courier |
| POST | `{id}/pay/` | participant | Pay (accepts `Idempotency-Key`) |
| POST | `promo/validate/` | authenticated | Price a promo code without consuming it |

Filters: `?status=pending&status=confirmed`, `?is_open=true`,
`?created_after=2026-12-01T00:00:00Z`, `?created_before=…`, `?total_min=50000`,
`?courier=7`, `?search=…`, `?ordering=-created_at`.

### Placing an order

```http
POST /api/v1/orders/
Authorization: Bearer <access_token>
Idempotency-Key: 1f1e6f9a-8d4a-4a1a-9b64-2e2b7d2a0c11
Content-Type: application/json

{
  "phone_number": "+998901112233",
  "delivery_address": "Tashkent, Amir Temur 15",
  "delivery_latitude": "41.311081",
  "delivery_longitude": "69.240562",
  "notes": "Ring the bell twice",
  "promo_code": "WELCOME10",
  "items": [
    {"menu_item": 1, "quantity": 2},
    {"menu_item": 6, "quantity": 1}
  ]
}
```

```json
{
  "id": "0f8d2b4e-6a1c-4d9f-8b2a-7c3e5d1a9f04",
  "customer": "aziz",
  "courier": null,
  "status": "pending",
  "status_display": "Pending",
  "allowed_next_statuses": ["cancelled", "confirmed"],
  "items": [
    {"id": 1, "menu_item_id": 1, "item_name": "Cheeseburger",
     "quantity": 2, "unit_price": "35000.00", "subtotal": "70000.00"},
    {"id": 2, "menu_item_id": 6, "item_name": "Cola 0.5",
     "quantity": 1, "unit_price": "10000.00", "subtotal": "10000.00"}
  ],
  "promo_code": "WELCOME10",
  "subtotal_amount": "80000.00",
  "discount_amount": "8000.00",
  "delivery_fee": "0.00",
  "total_price": "72000.00",
  "estimated_delivery_time": "2026-12-20T21:55:37+05:00",
  "created_at": "2026-12-20T21:30:37+05:00"
}
```

---

## Frontend integration guide

### 1. Every error has the same shape

```json
{
  "success": false,
  "error": {
    "code": "OUT_OF_STOCK",
    "message": "Some dishes are not available in the requested quantity.",
    "details": {"items": {"4": "Only 2 portion(s) of 'Cheeseburger' left in stock."}},
    "request_id": "9f2c7a1e4b8d4f2a"
  }
}
```

Branch on `error.code` — it is the stable contract and is published in the schema
as an enum. `error.message` is for display and may change or be translated.
`error.details` carries field errors for forms (`{"field": ["..."]}`) or domain
context such as `allowed_statuses` and `retry_after_seconds`.

| Code | Status | Meaning |
|---|---|---|
| `VALIDATION_ERROR` | 400 | Field errors in `details` |
| `NOT_AUTHENTICATED` | 401 | No/expired token → refresh, then retry |
| `AUTHENTICATION_FAILED` | 401 | Bad credentials or token |
| `PERMISSION_DENIED` | 403 | Wrong role |
| `NOT_FOUND` | 404 | Gone, or not visible to you |
| `CONFLICT` | 409 | Fights current state → refetch and re-render |
| `INVALID_STATUS_TRANSITION` | 409 | `details.allowed_statuses` lists valid actions |
| `OUT_OF_STOCK` | 400 | `details.items` maps dish id → reason |
| `PROMO_*` | 400 | Invalid / expired / exhausted / not eligible |
| `PAYMENT_ALREADY_SETTLED` | 400 | Order is already paid |
| `IDEMPOTENCY_KEY_REUSE` | 400 | Same key, different body — a client bug |
| `IDEMPOTENCY_IN_PROGRESS` | 409 | Original request still running — retry shortly |
| `THROTTLED` | 429 | `details.retry_after_seconds` and `Retry-After` |

### 2. Every list has the same shape

```json
{"count": 123, "next": "...?page=3", "previous": "...?page=1", "results": [...]}
```

`?page_size=` is supported and capped at 100.

### 3. Let the API drive the UI

`allowed_next_statuses` on every order tells you exactly which action buttons to
render. Do not reimplement the state machine in the client.

### 4. Always send `Idempotency-Key` on checkout and payment

A UUID per user action, reused across retries of *that same* action. It is the
difference between a flaky network costing nothing and costing a duplicate order.

### 5. Token handling

Access token lasts 15 minutes. On `401` + `NOT_AUTHENTICATED`, call
`token/refresh/` once and retry. Refresh tokens rotate — store the new one and
discard the old, which is already blacklisted. The `role` claim is for rendering
only; the server never trusts it.

---

## Testing

```bash
pytest                                   # 326 tests
pytest --cov --cov-report=term-missing   # 94% coverage
pytest -m "not concurrency"              # skip the slower threaded tests
pytest --create-db                       # rebuild the test database
ruff check . && ruff format --check .
```

Grouped per app under `<app>/tests/`, with factories in `<app>/factories.py`.
Beyond the happy paths, the suite covers the things that actually break in
production:

| Area | File |
|---|---|
| Race conditions under real parallel transactions | `orders/tests/test_concurrency.py` |
| Idempotent checkout and payment | `orders/tests/test_idempotency.py` |
| IDOR and role matrix | `orders/tests/test_permissions.py`, `users/tests/test_permissions.py` |
| Invalid status transitions, audit trail | `orders/tests/test_status_workflow.py` |
| Price/name snapshot integrity | `orders/tests/test_checkout.py` |
| Promo edge cases and the enumeration oracle | `orders/tests/test_promo.py` |
| Database constraints | `menu/tests/test_constraints.py`, `orders/tests/test_payments.py` |
| Cache hit, invalidation, and a dead Redis | `menu/tests/test_cache.py` |
| Malicious uploads (polyglots, lying MIME types) | `menu/tests/test_image_upload.py` |
| N+1 regressions with exact query counts | `orders/tests/test_queries.py` |
| The error envelope itself | `core/tests/test_error_contract.py` |
| Celery tasks, eagerly | `orders/tests/test_tasks.py` |

CI runs `ruff check`, `ruff format --check`, a missing-migration check,
`manage.py check --deploy` under production settings, an OpenAPI schema
generation that fails on warnings, the suite with a 90% coverage floor, and a
Docker build that asserts the image does not run as root.

---

## Project structure

```
config/
  settings/        base / local / production / test
  api/v1.py        the v1 URL namespace
  celery.py        Celery app, correlation-id propagation
core/              cross-cutting infrastructure
  exceptions.py    error codes + the global exception handler
  idempotency.py   Idempotency-Key support
  middleware.py    request id, access log
  logging.py       JSON formatter
  pagination.py    one pagination shape for every list
  throttling.py    cache-outage-tolerant throttles
  validators.py    image upload validation
  views.py         /health/
users/             Profile, roles, JWT auth, permission classes
menu/              Category, MenuItem, Tag, caching, filters
orders/            Order, OrderItem, OrderStatusHistory, PromoCode, Payment
  services.py      every write: transactions, locks, state machine
  selectors.py     every read: visibility and query optimisation
  tasks.py         notifications, stale-order reaper, reports
nginx/             reverse proxy + edge rate limiting
```

Each app follows the same shape: `models/`, `serializers.py`, `services.py`,
`selectors.py`, `filters.py`, `views.py`, `urls.py`, `factories.py`, `tests/`.

---

## Operations

### Health

`GET /api/v1/health/` checks the database and the cache and reports per-component
latency. `200` when everything answers, `503` otherwise — wire it straight into a
container healthcheck or load balancer probe. It is public and unthrottled.

### Scheduled jobs

| Task | Schedule | Purpose |
|---|---|---|
| `cancel_stale_orders` | every 5 min | Cancel unconfirmed orders and release their stock |
| `build_daily_sales_report` | daily | Aggregate the trading day (local midnight, not UTC) |
| `purge_expired_idempotency_records` | every 6 h | Keep the append-only table bounded |

Run exactly one `beat` process — a second one fires every job twice.

### Deployment notes

- `entrypoint.sh` runs migrations only in the `web` container. With multiple
  replicas, move them to a separate release step so replicas do not race.
- The email-uniqueness migration uses `CREATE INDEX CONCURRENTLY` and is marked
  `atomic = False`, so it is safe against a live database.
- Set `ADMIN_URL` to something non-obvious and `EXPOSE_API_DOCS=False` on a
  public deployment.

### Architecture decisions

Every non-obvious trade-off — why `Profile` instead of a custom user model, why
throttles fail open, why error envelopes are asymmetric — is recorded with its
reasoning in [DECISIONS.md](DECISIONS.md).

---

## Author

**Ikromjon Xursanov** — [@ikromjonxursanov](https://github.com/ikromjonxursanov)
