"""drf-spectacular helpers.

Declaring error responses per endpoint is what makes a generated client usable:
without it every operation documents only its happy path and the frontend has to
discover failure shapes by trial and error.
"""

from drf_spectacular.utils import OpenApiResponse

from .serializers import ErrorResponseSerializer

_DESCRIPTIONS = {
    400: "Validation failed - see `error.details` for field errors.",
    401: "Missing or invalid credentials.",
    403: "Authenticated, but not allowed to perform this action.",
    404: "Resource does not exist, or is not visible to the caller.",
    409: "Conflicts with the current state of the resource.",
    422: "The request cannot be processed as submitted.",
    429: "Rate limit exceeded - retry after `error.details.retry_after_seconds`.",
    503: "A dependency (database or cache) is unavailable.",
}


def error_responses(*codes):
    """Return a ``responses`` mapping documenting the given HTTP error codes."""
    return {
        code: OpenApiResponse(
            response=ErrorResponseSerializer,
            description=_DESCRIPTIONS.get(code, "Error."),
        )
        for code in codes
    }
