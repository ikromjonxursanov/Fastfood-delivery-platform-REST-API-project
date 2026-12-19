"""Assertion helpers for the standardised error envelope.

Tests read the envelope through these helpers rather than indexing into
``response.data["error"]["details"]`` everywhere, so a future change to the
envelope touches one file instead of a hundred assertions.
"""


def error_payload(response):
    assert response.data.get("success") is False, f"Not an error envelope: {response.data}"
    return response.data["error"]


def error_code(response):
    """The stable machine-readable code, e.g. ``"OUT_OF_STOCK"``."""
    return error_payload(response)["code"]


def error_details(response):
    """The ``details`` object: field errors or domain context."""
    return error_payload(response)["details"]


def error_message(response):
    return error_payload(response)["message"]


def assert_error(response, status_code, code=None):
    """Assert status *and* error code in one call - the two always travel together."""
    assert response.status_code == status_code, (
        f"Expected {status_code}, got {response.status_code}: {response.data}"
    )
    payload = error_payload(response)
    if code is not None:
        assert payload["code"] == str(code), f"Expected code {code}, got {payload}"
    return payload
