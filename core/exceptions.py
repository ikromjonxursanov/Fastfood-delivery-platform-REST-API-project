"""The single error contract for the whole API.

Every non-2xx response - DRF validation errors, permission denials, throttling,
404s and unhandled crashes alike - is serialised as::

    {
      "success": false,
      "error": {
        "code": "VALIDATION_ERROR",
        "message": "Human readable message",
        "details": {"field": ["..."]},
        "request_id": "9f2c..."
      }
    }

``code`` is the stable contract: clients branch on it, never on ``message``
(which is free to change or be translated). ``request_id`` lets support correlate
a screenshot with a log line.
"""

import logging
from collections.abc import Mapping, Sequence

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import IntegrityError
from django.db.models import TextChoices
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .context import get_request_id

logger = logging.getLogger("core.errors")


class ErrorCode(TextChoices):
    """Every machine-readable error code the API can return.

    Declared as ``TextChoices`` so drf-spectacular can publish it as an enum in
    the OpenAPI schema and generated clients get a real union type.
    """

    VALIDATION_ERROR = "VALIDATION_ERROR", "Request body or query parameters are invalid"
    PARSE_ERROR = "PARSE_ERROR", "Request body could not be parsed"
    NOT_AUTHENTICATED = "NOT_AUTHENTICATED", "Authentication credentials were not provided"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED", "Invalid credentials or token"
    PERMISSION_DENIED = "PERMISSION_DENIED", "Authenticated but not allowed"
    NOT_FOUND = "NOT_FOUND", "Resource does not exist or is not visible to you"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED", "HTTP method not supported on this endpoint"
    NOT_ACCEPTABLE = "NOT_ACCEPTABLE", "Requested representation is not available"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE", "Unsupported request content type"
    THROTTLED = "THROTTLED", "Rate limit exceeded"
    CONFLICT = "CONFLICT", "Request conflicts with the current state of the resource"
    INVALID_STATUS_TRANSITION = (
        "INVALID_STATUS_TRANSITION",
        "The order cannot move to the requested status",
    )
    OUT_OF_STOCK = "OUT_OF_STOCK", "One or more items are not available in the requested quantity"
    IDEMPOTENCY_KEY_REQUIRED = (
        "IDEMPOTENCY_KEY_REQUIRED",
        "This endpoint requires an Idempotency-Key header",
    )
    IDEMPOTENCY_KEY_REUSE = (
        "IDEMPOTENCY_KEY_REUSE",
        "This Idempotency-Key was already used with a different payload",
    )
    IDEMPOTENCY_IN_PROGRESS = (
        "IDEMPOTENCY_IN_PROGRESS",
        "A request with this Idempotency-Key is still being processed",
    )
    PROMO_INVALID = "PROMO_INVALID", "Promo code does not exist"
    PROMO_EXPIRED = "PROMO_EXPIRED", "Promo code is outside its validity window"
    PROMO_EXHAUSTED = "PROMO_EXHAUSTED", "Promo code has reached its usage limit"
    PROMO_NOT_ELIGIBLE = "PROMO_NOT_ELIGIBLE", "This order does not qualify for the promo code"
    PAYMENT_FAILED = "PAYMENT_FAILED", "The payment could not be completed"
    PAYMENT_ALREADY_SETTLED = "PAYMENT_ALREADY_SETTLED", "This order has already been paid"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE", "A dependency is unavailable"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR", "Unexpected server error"


class ApplicationError(APIException):
    """Base class for domain errors raised by the service layer.

    Services raise these instead of returning error tuples, so a rule violation
    deep inside a transaction aborts it and surfaces as the right HTTP status
    without any plumbing in the view.
    """

    status_code = status.HTTP_400_BAD_REQUEST
    error_code = ErrorCode.VALIDATION_ERROR
    default_detail = "The request could not be processed."

    def __init__(self, detail=None, *, details=None, code=None):
        super().__init__(detail or self.default_detail)
        self.details = details or {}
        if code is not None:
            self.error_code = code


class ConflictError(ApplicationError):
    """409: the request is well-formed but fights the current server state."""

    status_code = status.HTTP_409_CONFLICT
    error_code = ErrorCode.CONFLICT
    default_detail = "The resource is in a state that conflicts with this request."


class InvalidStatusTransition(ConflictError):
    error_code = ErrorCode.INVALID_STATUS_TRANSITION
    default_detail = "This status transition is not allowed."


class OutOfStockError(ApplicationError):
    error_code = ErrorCode.OUT_OF_STOCK
    default_detail = "One or more items are not available in the requested quantity."


class PromoCodeError(ApplicationError):
    error_code = ErrorCode.PROMO_INVALID
    default_detail = "This promo code cannot be applied."


class PaymentError(ApplicationError):
    error_code = ErrorCode.PAYMENT_FAILED
    default_detail = "The payment could not be completed."


class ServiceUnavailable(ApplicationError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = ErrorCode.SERVICE_UNAVAILABLE
    default_detail = "A required dependency is unavailable."


# --------------------------------------------------------------------------- mapping

#: DRF exception class name -> error code. Looked up by class name so that a DRF
#: upgrade adding a subclass degrades to the base mapping rather than crashing.
_DRF_CODE_MAP = {
    "ValidationError": ErrorCode.VALIDATION_ERROR,
    "ParseError": ErrorCode.PARSE_ERROR,
    "NotAuthenticated": ErrorCode.NOT_AUTHENTICATED,
    "AuthenticationFailed": ErrorCode.AUTHENTICATION_FAILED,
    "InvalidToken": ErrorCode.AUTHENTICATION_FAILED,
    "TokenError": ErrorCode.AUTHENTICATION_FAILED,
    "PermissionDenied": ErrorCode.PERMISSION_DENIED,
    "NotFound": ErrorCode.NOT_FOUND,
    "MethodNotAllowed": ErrorCode.METHOD_NOT_ALLOWED,
    "NotAcceptable": ErrorCode.NOT_ACCEPTABLE,
    "UnsupportedMediaType": ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    "Throttled": ErrorCode.THROTTLED,
}

#: Per-status fallback for anything not named above.
_STATUS_CODE_MAP = {
    400: ErrorCode.VALIDATION_ERROR,
    401: ErrorCode.NOT_AUTHENTICATED,
    403: ErrorCode.PERMISSION_DENIED,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    406: ErrorCode.NOT_ACCEPTABLE,
    409: ErrorCode.CONFLICT,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    429: ErrorCode.THROTTLED,
    503: ErrorCode.SERVICE_UNAVAILABLE,
}

#: Fields DRF uses for non-field errors; surfaced as ``details`` keys unchanged.
NON_FIELD_KEY = "non_field_errors"


def build_error_response(code, message, *, details=None, status_code=400, headers=None):
    """Construct the canonical error envelope."""
    payload = {
        "success": False,
        "error": {
            "code": str(code),
            "message": message,
            "details": details or {},
            "request_id": get_request_id(),
        },
    }
    return Response(payload, status=status_code, headers=headers)


def _flatten_detail(detail):
    """Turn a DRF ``detail`` tree into ``(message, details)``.

    DRF nests errors arbitrarily deep (lists of dicts of lists). The frontend
    needs two things: one sentence to show, and the full tree to map onto form
    fields - so we return both instead of forcing it to guess.
    """
    if isinstance(detail, Mapping):
        details = {str(key): _stringify(value) for key, value in detail.items()}
        message = _first_message(detail) or "The submitted data is invalid."
        return message, details
    if isinstance(detail, (list, tuple)):
        messages = _stringify(detail)
        return (messages[0] if messages else "The submitted data is invalid."), {
            NON_FIELD_KEY: messages
        }
    return str(detail), {}


def _stringify(value):
    """Normalise a detail subtree into JSON-safe primitives.

    Keys are coerced to strings because DRF indexes list errors by integer
    position (``{"items": {0: [...]}}``) while JSON objects can only have string
    keys - doing it here keeps ``response.data`` and the wire format identical.
    """
    if isinstance(value, Mapping):
        return {str(key): _stringify(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_stringify(item) for item in value]
    return str(value)


def _first_message(detail):
    """Depth-first search for the first human-readable string in the tree."""
    if isinstance(detail, Mapping):
        for value in detail.values():
            found = _first_message(value)
            if found:
                return found
        return None
    if isinstance(detail, (list, tuple)):
        for value in detail:
            found = _first_message(value)
            if found:
                return found
        return None
    text = str(detail).strip()
    return text or None


def api_exception_handler(exc, context):
    """DRF ``EXCEPTION_HANDLER``: normalise every failure into one envelope.

    Unhandled exceptions are logged with the correlation id and returned as a
    generic 500 - we never leak a traceback to a client, but the ``request_id``
    in the body points straight at the full stack trace in the logs.
    """
    # Translate Django-native exceptions so they take the same path as DRF ones.
    if isinstance(exc, Http404):
        return build_error_response(
            ErrorCode.NOT_FOUND,
            "The requested resource does not exist.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if isinstance(exc, DjangoPermissionDenied):
        return build_error_response(
            ErrorCode.PERMISSION_DENIED,
            "You do not have permission to perform this action.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    response = drf_exception_handler(exc, context)

    if response is None:
        view = context.get("view")
        request = context.get("request")
        logger.exception(
            "Unhandled exception in %s",
            getattr(view, "__class__", type(view)).__name__,
            extra={
                "event": "unhandled_exception",
                "path": getattr(request, "path", None),
                "method": getattr(request, "method", None),
                "exception_type": type(exc).__name__,
                # IntegrityError usually means a constraint caught a bug the
                # application layer should have caught first - flag it loudly.
                "is_integrity_error": isinstance(exc, IntegrityError),
            },
        )
        return build_error_response(
            ErrorCode.INTERNAL_SERVER_ERROR,
            "An unexpected error occurred. Quote the request_id when reporting it.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    code = getattr(exc, "error_code", None) or _DRF_CODE_MAP.get(
        type(exc).__name__, _STATUS_CODE_MAP.get(response.status_code, ErrorCode.VALIDATION_ERROR)
    )

    detail = getattr(exc, "detail", response.data)
    if isinstance(exc, ValidationError):
        message, details = _flatten_detail(detail)
    else:
        message, details = _flatten_detail(detail)
        # Domain errors carry a structured payload of their own (which items are
        # out of stock, which statuses are allowed) - it wins over the flattened
        # string form because it is what the UI actually renders.
        if getattr(exc, "details", None):
            details = _stringify(exc.details)

    headers = {}
    if response.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        wait = getattr(exc, "wait", None)
        if wait is not None:
            headers["Retry-After"] = str(int(wait) + 1)
            details = {**details, "retry_after_seconds": int(wait) + 1}

    if isinstance(detail, Sequence) and not isinstance(detail, str) and not details:
        details = {NON_FIELD_KEY: _stringify(detail)}

    logger.warning(
        "API error %s %s",
        response.status_code,
        code,
        extra={
            "event": "api_error",
            "status_code": response.status_code,
            "error_code": str(code),
            "exception_type": type(exc).__name__,
        },
    )

    return build_error_response(
        code,
        message,
        details=details,
        status_code=response.status_code,
        headers=headers or None,
    )
