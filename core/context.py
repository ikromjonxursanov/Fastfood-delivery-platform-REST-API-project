"""Per-request correlation id, stored in a context variable.

A ``ContextVar`` is the only container that is safe here: thread locals break
under ASGI/async views, and passing the id explicitly would mean threading it
through every service and task signature.
"""

from contextvars import ContextVar

_request_id: ContextVar[str] = ContextVar("request_id", default="-")


def set_request_id(value: str) -> object:
    """Bind ``value`` to the current context and return a reset token."""
    return _request_id.set(value)


def get_request_id() -> str:
    return _request_id.get()


def reset_request_id(token: object) -> None:
    _request_id.reset(token)  # type: ignore[arg-type]
