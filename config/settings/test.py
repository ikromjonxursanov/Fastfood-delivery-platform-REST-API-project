"""Test settings: fast, hermetic, no external services required.

The only behavioural differences from production are infrastructure ones
(in-memory cache, eager Celery, fast hasher). Business rules, permissions,
throttling and the error contract are exercised exactly as they ship.
"""

from .base import *
from .base import env

DEBUG = False
SECRET_KEY = "test-secret-key-not-used-anywhere-else"
ALLOWED_HOSTS = ["*"]

# Tests must not need a Redis server. LocMemCache keeps the same cache API, so
# throttling, cache-hit and invalidation tests all still mean something.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "fastfood-tests",
    }
}

# Run tasks inline so task logic is covered by the normal test suite.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# ~100x faster than PBKDF2 and irrelevant to what the tests assert.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

DATABASES["default"]["NAME"] = env("DB_NAME", default="fastfood")
# A statement timeout makes concurrency tests flaky on a loaded CI box.
DATABASES["default"]["OPTIONS"] = {}

LOG_FORMAT = "console"
LOGGING["handlers"]["console"]["formatter"] = "console"
LOGGING["root"]["level"] = "CRITICAL"
