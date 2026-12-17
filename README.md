# FastFood Delivery API

[![CI](https://github.com/ikromjonxursanov/Fastfood-delivery-platform-REST-API-project/actions/workflows/ci.yml/badge.svg)](https://github.com/ikromjonxursanov/Fastfood-delivery-platform-REST-API-project/actions/workflows/ci.yml)

REST API for a fast food restaurant: a public menu, role-based access for staff,
and orders that move through a delivery workflow.

Built with Django 5 and Django REST Framework. Tested with pytest, containerised
with Docker Compose behind nginx.

---

## Features

- **JWT authentication** with refresh-token rotation and a real logout (token blacklisting)
- **Three roles** — customer, waiter, admin — enforced by custom DRF permission classes
- **Public menu** with search, category/price filtering, ordering and pagination
- **Atomic order creation**: an order and all of its items are written in one transaction,
  prices are snapshotted, and stock is reserved under a row lock
- **Status workflow** with explicit allowed transitions, so an order cannot jump from
  `pending` straight to `delivered`
- **Cancellation** that returns the reserved portions to stock
- **68 tests** covering permissions, validation, the workflow, parallel requests and N+1 regressions
- **OpenAPI 3 schema** served by drf-spectacular (Swagger UI and ReDoc)

---

## Roles

| Role | Menu | Orders |
|------|------|--------|
| anonymous | read | — |
| `customer` | read | create / view / cancel own orders |
| `waiter` | read | view all orders, change order status |
| `admin` | full CRUD | view all orders, change order status |

Roles live on `users.Profile`, which is created automatically for every new user by a
`post_save` signal. Django superusers are always treated as admins.

The `role` field is read-only in the profile serializer, so a customer cannot promote
themselves by `PATCH`ing their own profile. Roles are changed in the Django admin.

---

## Order workflow

```
pending ──► confirmed ──► preparing ──► on_the_way ──► delivered
   │            │             │
   └────────────┴─────────────┴──► cancelled
```

Transitions are declared in `Order.ALLOWED_TRANSITIONS` and validated in the serializer,
so an invalid move returns `400` with the list of allowed next statuses.
`delivered` and `cancelled` are final.

Orders are never updated or deleted through the API — they only move through this
workflow, which keeps the sales history intact.

---

## Business rules

- `total_price` and `estimated_delivery_time` are **always computed on the server**;
  values sent by the client are ignored.
- `OrderItem.unit_price` is a copy of the menu price at order time, so changing a dish's
  price later does not rewrite past orders.
- Delivery estimate: the kitchen cooks 4 portions per batch, each batch takes as long as
  the slowest dish in the order, plus 15 minutes for the courier.
- Stock is checked and decremented inside the same transaction, with
  `select_for_update()` on the requested dishes so two concurrent orders cannot both
  sell the last portion.
- Register and login are rate limited (20 requests/hour by default) against brute force.

---

## Quick start

```bash
git clone https://github.com/ikromjonxursanov/Fastfood-delivery-platform-REST-API-project.git
cd Fastfood-delivery-platform-REST-API-project

python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

cp .env.example .env          # then fill in SECRET_KEY and the database settings
createdb fastfood

python manage.py migrate
python manage.py createsuperuser
python manage.py seed_menu    # optional: demo categories and dishes
python manage.py runserver
```

### With Docker

```bash
cp .env.example .env
docker compose up --build
```

Migrations and `collectstatic` run automatically from `entrypoint.sh`; nginx serves the
API on port 80 and static/media files directly from shared volumes.

---

## API

Interactive documentation: **http://localhost:8000/api/docs/** (ReDoc at `/api/redoc/`,
raw schema at `/api/schema/`).

### Auth — `/api/auth/`

| Method | Endpoint | Access | Description |
|--------|----------|--------|-------------|
| POST | `register/` | public | Create an account |
| POST | `login/` | public | Obtain access + refresh tokens |
| POST | `token/refresh/` | public | Rotate the refresh token |
| POST | `token/verify/` | public | Verify a token |
| POST | `logout/` | authenticated | Blacklist a refresh token |
| GET / PATCH | `me/` | authenticated | Read or update own profile |

### Menu — `/api/menu/`

| Method | Endpoint | Access | Description |
|--------|----------|--------|-------------|
| GET | `categories/` | public | List categories with item counts |
| GET | `items/` | public | List dishes |
| GET | `items/{id}/` | public | Dish detail |
| POST / PATCH / DELETE | `categories/`, `items/` | admin | Manage the menu |

Query parameters: `?search=burger`, `?category__slug=drinks`, `?price__gte=20000`,
`?price__lte=50000`, `?is_available=true`, `?ordering=-price`, `?page=2`.

### Orders — `/api/orders/`

| Method | Endpoint | Access | Description |
|--------|----------|--------|-------------|
| GET | `/` | authenticated | Own orders; staff see all |
| POST | `/` | authenticated | Place an order with its items |
| GET | `{id}/` | owner or staff | Order detail |
| POST | `{id}/cancel/` | owner or staff | Cancel and restore stock |
| PATCH | `{id}/status/` | waiter, admin | Move to the next status |

Query parameters: `?status=pending`, `?ordering=-created_at`.

### Placing an order

```http
POST /api/orders/
Authorization: Bearer <access_token>

{
  "phone_number": "+998901112233",
  "delivery_address": "Tashkent, Amir Temur 15",
  "items": [
    {"menu_item": 1, "quantity": 2},
    {"menu_item": 6, "quantity": 1}
  ]
}
```

```json
{
  "id": 1,
  "customer": "aziz",
  "status": "pending",
  "items": [
    {"id": 1, "menu_item": 1, "menu_item_name": "Cheeseburger",
     "quantity": 2, "unit_price": "35000.00", "subtotal": "70000.00"},
    {"id": 2, "menu_item": 6, "menu_item_name": "Cola 0.5",
     "quantity": 1, "unit_price": "10000.00", "subtotal": "10000.00"}
  ],
  "total_price": "80000.00",
  "estimated_delivery_time": "2026-12-13T21:55:37+05:00",
  "created_at": "2026-12-13T21:30:37+05:00"
}
```

---

## Tests

```bash
pytest                      # 68 tests
pytest --cov=. --cov-report=term-missing
ruff check .
```

Tests are grouped per app under `<app>/tests/`. Besides the happy paths they cover
privilege escalation attempts, stock overselling, invalid status transitions,
transaction rollback on a partially invalid order, and query counts on the list
endpoints to catch N+1 regressions.

`orders/tests/test_concurrency.py` fires parallel requests from separate threads
and database connections. It proves that cancelling the same order several times
at once returns the stock only once, and that order creation locks only the menu
item rows. These tests need PostgreSQL: SQLite has no row-level locks.

GitHub Actions runs the linter, checks for missing migrations and runs the suite
against PostgreSQL on every push and pull request.

---

## Project structure

```
config/           Settings, root URLs, WSGI/ASGI
users/            Profile, roles, JWT auth views, permission classes
menu/             Category and MenuItem, public catalogue endpoints
orders/           Order and OrderItem, status workflow, stock handling
nginx/            Reverse proxy configuration
conftest.py       Shared pytest fixtures
entrypoint.sh     Migrate + collectstatic before gunicorn starts
```

Permission classes live in `users/permissions.py` and are imported by the other apps,
so there is one place that decides what each role may do.

---

## Author

**Ikromjon Xursanov** — [@ikromjonxursanov](https://github.com/ikromjonxursanov)
