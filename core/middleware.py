"""Request-scoped middleware: correlation id and structured access logging."""

import logging
import re
import time
import uuid

from .context import get_request_id, reset_request_id, set_request_id

logger = logging.getLogger("core.access")

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


class RequestIDMiddleware:
    """Bind a correlation id to the request and echo it back on the response.

    An inbound ``X-Request-ID`` is honoured so a trace started at the edge (or by
    a mobile client) survives into our logs - but only after validation, because
    the value ends up in log output and must not be able to inject newlines.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        request.request_id = request_id
        token = set_request_id(request_id)
        try:
            response = self.get_response(request)
            response[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            reset_request_id(token)


class AccessLogMiddleware:
    """Emit one structured line per request: method, path, status, duration, actor."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.monotonic()
        response = self.get_response(request)
        duration_ms = round((time.monotonic() - started) * 1000, 2)

        user = getattr(request, "user", None)
        logger.info(
            "%s %s %s",
            request.method,
            request.get_full_path(),
            response.status_code,
            extra={
                "event": "http_request",
                "method": request.method,
                "path": request.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "user_id": getattr(user, "id", None)
                if getattr(user, "is_authenticated", False)
                else None,
                "request_id": get_request_id(),
            },
        )
        return response
