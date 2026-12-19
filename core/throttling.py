"""Throttle classes.

Beyond naming the scopes, these exist to make rate limiting survive a cache
outage. ``SimpleRateThrottle.allow_request`` does::

    self.history = self.cache.get(self.key, [])

and django-redis with ``IGNORE_EXCEPTIONS=True`` returns ``None`` on a backend
error *instead of the supplied default*. DRF then calls ``len(None)`` and every
throttled endpoint - which is to say the entire API - answers 500. A Redis blip
must degrade rate limiting, not the service.
"""

import logging

from rest_framework.throttling import AnonRateThrottle, ScopedRateThrottle, UserRateThrottle

logger = logging.getLogger(__name__)


class ResilientThrottleMixin:
    """Fail open, loudly, when the throttle backend is unavailable.

    Fail *open* is a deliberate trade-off: the alternative (deny everything)
    turns a cache outage into a full outage. Rate limiting is a mitigation, not
    the security boundary - authentication and permissions keep working either
    way - so availability wins here. The ERROR log is what makes the degraded
    state visible to on-call rather than silent.
    """

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except TypeError:
            # The None-instead-of-default case described in the module docstring.
            logger.error(
                "Throttle backend returned no history; allowing request",
                extra={"event": "throttle_backend_degraded", "throttle": type(self).__name__},
            )
            return True
        except Exception:
            logger.exception(
                "Throttle backend failure; allowing request",
                extra={"event": "throttle_backend_error", "throttle": type(self).__name__},
            )
            return True


class BurstAnonThrottle(ResilientThrottleMixin, AnonRateThrottle):
    """Per-IP ceiling for unauthenticated traffic (the public menu)."""

    scope = "anon"


class BurstUserThrottle(ResilientThrottleMixin, UserRateThrottle):
    """Per-account ceiling for authenticated traffic."""

    scope = "user"


class ScopedThrottle(ResilientThrottleMixin, ScopedRateThrottle):
    """Per-endpoint budget, opted into with ``throttle_scope`` on the view."""
