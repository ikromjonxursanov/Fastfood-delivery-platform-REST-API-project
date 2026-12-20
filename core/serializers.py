"""Serializers that exist purely to document shared response shapes."""

from rest_framework import serializers

from .exceptions import ErrorCode


class ErrorDetailSerializer(serializers.Serializer):
    code = serializers.ChoiceField(
        choices=ErrorCode.choices,
        help_text="Stable machine-readable error code. Branch on this, not on `message`.",
    )
    message = serializers.CharField(help_text="Human readable summary, safe to display.")
    details = serializers.DictField(
        help_text=(
            'Field-level errors (`{"field": ["..."]}`) for validation failures, or '
            "domain context such as `allowed_statuses` / `unavailable_items`."
        ),
    )
    request_id = serializers.CharField(
        help_text="Correlation id, also returned in the `X-Request-ID` response header."
    )


class ErrorResponseSerializer(serializers.Serializer):
    """The envelope returned by every non-2xx response."""

    success = serializers.BooleanField(default=False)
    error = ErrorDetailSerializer()


class HealthComponentSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ok", "error"])
    latency_ms = serializers.FloatField(required=False)
    error = serializers.CharField(required=False)


class HealthSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ok", "degraded"])
    version = serializers.CharField()
    components = serializers.DictField(child=HealthComponentSerializer())
