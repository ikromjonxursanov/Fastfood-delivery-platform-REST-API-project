"""Developer machine settings: verbose, permissive, never used in production."""

from .base import *
from .base import env

DEBUG = env.bool("DEBUG", default=True)

# A developer should not need to invent a SECRET_KEY to run the server, but the
# insecure fallback must never be reachable with DEBUG off (see production.py).
SECRET_KEY = env("SECRET_KEY", default="django-insecure-local-development-key")

ALLOWED_HOSTS = ["*"]

CORS_ALLOWED_ORIGINS = env.list(
    "CORS_ALLOWED_ORIGINS",
    default=["http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:5173"],
)

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

LOG_FORMAT = env("LOG_FORMAT", default="console")
LOGGING["handlers"]["console"]["formatter"] = LOG_FORMAT
