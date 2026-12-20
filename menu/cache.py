"""Caching for the public menu.

The menu is the most-read and least-written data in the system, so it is cached
in Redis. Correctness rules:

* The cache is keyed by a *version number* held in Redis. Invalidation bumps the
  version, which orphans every old key at once. Deleting keys by pattern
  (``delete_pattern``) would be O(keyspace) and is not atomic; bumping an
  integer is O(1) and race-free.
* A cache miss or a dead Redis must never change the response, only its latency
  (``IGNORE_EXCEPTIONS`` is on for the Redis client).
"""

import hashlib
import logging

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

VERSION_KEY = "menu:version"
_DEFAULT_VERSION = 1


def get_version():
    """Current menu cache version, created on first use."""
    version = cache.get(VERSION_KEY)
    if version is None:
        cache.set(VERSION_KEY, _DEFAULT_VERSION, None)
        return _DEFAULT_VERSION
    return version


def invalidate():
    """Bump the version so every previously cached menu payload is unreachable."""
    try:
        version = cache.incr(VERSION_KEY)
    except ValueError:
        # No version key yet (fresh deploy or flushed cache): nothing is cached.
        version = _DEFAULT_VERSION
        cache.set(VERSION_KEY, version, None)
    logger.info(
        "Menu cache invalidated", extra={"event": "menu_cache_invalidated", "version": version}
    )
    return version


def build_key(namespace, request):
    """Build a cache key from the version and the full query string.

    The query string is hashed rather than embedded: filter combinations are
    unbounded and Redis keys have a practical length limit.
    """
    query = request.META.get("QUERY_STRING", "")
    digest = hashlib.sha256(query.encode()).hexdigest()[:16]
    return f"menu:v{get_version()}:{namespace}:{digest}"


def get_or_set(key, producer):
    """Return the cached payload for ``key``, computing it on a miss."""
    cached = cache.get(key)
    if cached is not None:
        logger.debug("Menu cache hit", extra={"event": "menu_cache_hit", "cache_key": key})
        return cached, True
    value = producer()
    cache.set(key, value, settings.CACHE_TTL_MENU)
    return value, False
