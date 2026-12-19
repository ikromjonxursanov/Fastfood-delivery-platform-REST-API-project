"""Structured logging: every line must be one parseable JSON object."""

import json
import logging

from core.context import reset_request_id, set_request_id
from core.logging import JSONFormatter, RequestIDFilter


def make_record(message="hello", **extra):
    record = logging.LogRecord(
        name="test.logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


class TestJSONFormatter:
    def test_emits_valid_json(self):
        payload = json.loads(JSONFormatter().format(make_record()))

        assert payload["message"] == "hello"
        assert payload["level"] == "INFO"
        assert payload["logger"] == "test.logger"
        assert "timestamp" in payload

    def test_extra_fields_become_top_level_keys(self):
        """Log shippers index top-level keys; a stringified dict is not queryable."""
        record = make_record(event="order_created", order_id=42)

        payload = json.loads(JSONFormatter().format(record))

        assert payload["event"] == "order_created"
        assert payload["order_id"] == 42

    def test_includes_the_request_id(self):
        token = set_request_id("trace-abc")
        try:
            RequestIDFilter().filter(record := make_record())
            payload = json.loads(JSONFormatter().format(record))
        finally:
            reset_request_id(token)

        assert payload["request_id"] == "trace-abc"

    def test_formats_exceptions(self):
        try:
            raise ValueError("boom")
        except ValueError:
            import sys

            record = make_record()
            record.exc_info = sys.exc_info()

        payload = json.loads(JSONFormatter().format(record))

        assert "ValueError: boom" in payload["exception"]

    def test_non_serialisable_values_do_not_crash_the_logger(self):
        """A logging call must never be the thing that breaks a request."""
        payload = json.loads(JSONFormatter().format(make_record(obj=object())))

        assert "object object at" in payload["obj"]

    def test_unicode_is_not_escaped(self):
        payload = JSONFormatter().format(make_record("Toshkent shahri"))

        assert "Toshkent shahri" in payload


class TestRequestIDFilter:
    def test_defaults_to_a_placeholder_outside_a_request(self):
        RequestIDFilter().filter(record := make_record())

        assert record.request_id == "-"

    def test_never_drops_a_record(self):
        assert RequestIDFilter().filter(make_record()) is True
