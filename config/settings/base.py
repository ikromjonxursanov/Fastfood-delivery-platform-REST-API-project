"""Settings shared by every environment.

Nothing here may be environment-specific: ``local.py``/``production.py``/``test.py``
import this module and override. Every value that differs per deployment is read
from the environment via ``django-environ`` (see ``.env.example``).
"""

from datetime import timedelta
from pathlib import Path

import environ

# BASE_DIR points at the repository root (three parents up: settings/ -> config/ -> root).
BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

# --------------------------------------------------------------------------- core

SECRET_KEY = env("SECRET_KEY", default=None)
DEBUG = False  # Overridden in local.py / test.py. Never default to True.

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "[::1]"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# The admin is the highest-value target in the project; moving it off the
# well-known path removes it from automated scanner wordlists.
ADMIN_URL = env("ADMIN_URL", default="admin/")

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # third party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    # local
    "core",
    "users",
    "menu",
    "orders",
]

MIDDLEWARE = [
    # RequestIDMiddleware must run first so that every later log line - including
    # the ones emitted by SecurityMiddleware - carries a correlation id.
    "core.middleware.RequestIDMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.AccessLogMiddleware",
]

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# ----------------------------------------------------------------------- database

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", default="fastfood"),
        "USER": env("DB_USER", default="postgres"),
        "PASSWORD": env("DB_PASSWORD", default="postgres"),
        "HOST": env("DB_HOST", default="localhost"),
        "PORT": env("DB_PORT", default="5432"),
        # Persistent connections are only safe together with health checks:
        # without them the first request after a DB restart dies on a stale socket.
        "CONN_MAX_AGE": env.int("DB_CONN_MAX_AGE", default=60),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            # Kill runaway queries instead of holding a worker hostage.
            "options": f"-c statement_timeout={env.int('DB_STATEMENT_TIMEOUT_MS', default=15000)}ms",
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# -------------------------------------------------------------------------- cache

REDIS_URL = env("REDIS_URL", default="redis://127.0.0.1:6379/0")

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            # A dead Redis must degrade the API, not take it down: reads return
            # a miss and writes are dropped. Correctness never depends on cache.
            "IGNORE_EXCEPTIONS": True,
            "SOCKET_CONNECT_TIMEOUT": 2,
            "SOCKET_TIMEOUT": 2,
        },
        "KEY_PREFIX": env("CACHE_KEY_PREFIX", default="fastfood"),
    }
}
DJANGO_REDIS_LOG_IGNORED_EXCEPTIONS = True

CACHE_TTL_MENU = env.int("CACHE_TTL_MENU", default=300)

# ------------------------------------------------------------------------- celery

CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)

# No result backend by default, and results are ignored.
#
# Nothing in this project ever reads a task result: notifications, the stale
# order reaper and the report are all fire-and-forget. A result backend would
# therefore be pure cost - an extra Redis write per task - and, worse, a
# liability: celery.backends.redis retries a lost backend connection 20 times
# with a 1-second sleep *while preparing the publish*, which turned a checkout
# into a 19-second request during a Redis outage (measured). Set
# CELERY_RESULT_BACKEND explicitly if a future task genuinely needs its result.
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="") or None
CELERY_TASK_IGNORE_RESULT = True
CELERY_RESULT_BACKEND_MAX_RETRIES = 3
CELERY_TASK_ALWAYS_EAGER = False
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 300
CELERY_TASK_SOFT_TIME_LIMIT = 240
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

# --- publishing from inside a web request -----------------------------------
# A web worker queues tasks in transaction.on_commit, so the publish happens
# while a request is still open. Kombu's defaults retry a failed publish with
# exponential backoff, which turned a dead broker into a 19-second checkout
# (measured) - long enough to exhaust the gunicorn worker pool and stall the
# whole API during what should be a degraded-but-serving Redis outage.
#
# Bounded here so a publish fails in ~2s and core.enqueue.safe_delay can log it
# and move on. The order is already committed; the notification is not worth a
# single extra second of the customer's time.
CELERY_BROKER_CONNECTION_TIMEOUT = env.float("CELERY_BROKER_CONNECTION_TIMEOUT", default=2.0)
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "socket_timeout": 2,
    "socket_connect_timeout": 2,
    "retry_on_timeout": False,
}
CELERY_TASK_PUBLISH_RETRY = True
CELERY_TASK_PUBLISH_RETRY_POLICY = {
    "max_retries": 1,
    "interval_start": 0,
    "interval_step": 0.2,
    "interval_max": 0.5,
}

CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = env("TIME_ZONE", default="Asia/Tashkent")

# How long an order may stay unconfirmed/unpaid before the reaper cancels it.
ORDER_STALE_AFTER_MINUTES = env.int("ORDER_STALE_AFTER_MINUTES", default=30)

CELERY_BEAT_SCHEDULE = {
    "cancel-stale-orders": {
        "task": "orders.tasks.cancel_stale_orders",
        "schedule": timedelta(minutes=env.int("ORDER_REAPER_EVERY_MINUTES", default=5)),
    },
    "build-daily-sales-report": {
        "task": "orders.tasks.build_daily_sales_report",
        "schedule": timedelta(hours=24),
    },
    "purge-expired-idempotency-records": {
        # The table is append-only; without this it grows forever.
        "task": "orders.tasks.purge_expired_idempotency_records",
        "schedule": timedelta(hours=6),
    },
}

# ---------------------------------------------------------------- DRF and auth

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "core.pagination.DefaultPagination",
    "PAGE_SIZE": env.int("PAGE_SIZE", default=20),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "core.exceptions.api_exception_handler",
    # Anon/User cover every endpoint by default; ScopedRateThrottle adds a
    # stricter budget on the endpoints that opt in via ``throttle_scope``.
    "DEFAULT_THROTTLE_CLASSES": [
        "core.throttling.BurstAnonThrottle",
        "core.throttling.BurstUserThrottle",
        "core.throttling.ScopedThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", default="60/min"),
        "user": env("THROTTLE_USER", default="240/min"),
        # Brute-force protection on register/login/refresh.
        "auth": env("THROTTLE_AUTH", default="20/hour"),
        # Checkout is expensive and mutates inventory.
        "checkout": env("THROTTLE_CHECKOUT", default="30/hour"),
        # Promo validation is an oracle: guessing codes must be slow.
        "promo": env("THROTTLE_PROMO", default="15/hour"),
        "payment": env("THROTTLE_PAYMENT", default="30/hour"),
    },
    "DEFAULT_VERSIONING_CLASS": "rest_framework.versioning.URLPathVersioning",
    "DEFAULT_VERSION": "v1",
    "ALLOWED_VERSIONS": ["v1"],
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "FastFood Delivery API",
    "DESCRIPTION": (
        "REST API for a fast food delivery platform: public menu, role based staff "
        "access, promo codes, payments and an auditable order lifecycle.\n\n"
        "**Errors.** Every non-2xx response uses the same envelope:\n"
        "```json\n"
        '{"success": false, "error": {"code": "VALIDATION_ERROR", '
        '"message": "...", "details": {}}}\n'
        "```\n"
        "`error.code` is a stable machine-readable string - branch on it, never on "
        "`error.message`.\n\n"
        "**Idempotency.** `POST /api/v1/orders/` and the payment endpoints accept an "
        "`Idempotency-Key` header. Replaying a key returns the original response "
        "instead of creating a second resource."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": "/api/v[0-9]",
    "SORT_OPERATIONS": False,
    "ENUM_NAME_OVERRIDES": {
        "OrderStatusEnum": "orders.models.Order.Status",
        "PaymentStatusEnum": "orders.models.Payment.Status",
        "PaymentMethodEnum": "orders.models.Payment.Method",
        "PromoDiscountTypeEnum": "orders.models.PromoCode.DiscountType",
        "UserRoleEnum": "users.models.Profile.Role",
        "ErrorCodeEnum": "core.exceptions.ErrorCode",
    },
    "TAGS": [
        {"name": "auth", "description": "Registration, JWT login/refresh/logout."},
        {"name": "profile", "description": "The authenticated user's own profile."},
        {"name": "menu", "description": "Public catalogue: categories and dishes."},
        {"name": "orders", "description": "Order lifecycle: checkout, tracking, status."},
        {"name": "promo", "description": "Promo code validation."},
        {"name": "payments", "description": "Order payments."},
        {"name": "health", "description": "Liveness and readiness probes."},
    ],
}

# ---------------------------------------------------------------------------- CORS

CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])
CORS_ALLOWED_ORIGIN_REGEXES = env.list("CORS_ALLOWED_ORIGIN_REGEXES", default=[])
CORS_ALLOW_CREDENTIALS = env.bool("CORS_ALLOW_CREDENTIALS", default=False)
# The browser must be allowed to send our custom headers on cross-origin calls.
CORS_ALLOW_HEADERS = (
    "accept",
    "authorization",
    "content-type",
    "origin",
    "user-agent",
    "x-requested-with",
    "idempotency-key",
    "x-request-id",
)
CORS_EXPOSE_HEADERS = ["X-Request-ID", "Retry-After"]

# ------------------------------------------------------------ i18n, static, media

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", default="Asia/Tashkent")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# -------------------------------------------------------------------- file uploads

MAX_UPLOAD_SIZE_BYTES = env.int("MAX_UPLOAD_SIZE_BYTES", default=2 * 1024 * 1024)
ALLOWED_IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "webp"]
# Reject oversized uploads before they are streamed to disk.
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_SIZE_BYTES + 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_SIZE_BYTES

# -------------------------------------------------------------------- idempotency

# How long a replayable response for an Idempotency-Key is retained.
IDEMPOTENCY_TTL_SECONDS = env.int("IDEMPOTENCY_TTL_SECONDS", default=24 * 60 * 60)

# ------------------------------------------------------------------- notifications

NOTIFY_EMAIL_FROM = env("NOTIFY_EMAIL_FROM", default="noreply@fastfood.local")
TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN", default="")
TELEGRAM_CHAT_ID = env("TELEGRAM_CHAT_ID", default="")

# ------------------------------------------------------------------------ logging

LOG_LEVEL = env("LOG_LEVEL", default="INFO")
LOG_FORMAT = env("LOG_FORMAT", default="json")  # "json" | "console"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "core.logging.RequestIDFilter"},
    },
    "formatters": {
        "json": {"()": "core.logging.JSONFormatter"},
        "console": {
            "format": "{levelname} {asctime} [{request_id}] {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": LOG_FORMAT,
            "filters": ["request_id"],
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        # Django logs every 4xx/5xx here; our handler already logs them with
        # structure, so keep this at WARNING to avoid duplicate noise.
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "django.db.backends": {"level": env("SQL_LOG_LEVEL", default="WARNING")},
    },
}
