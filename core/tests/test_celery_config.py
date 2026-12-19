"""Configuration invariants that encode a fixed incident.

A settings test is usually a smell, but these two values are not preferences -
they are the fix for a measured outage amplifier, and the cost of someone
re-enabling them casually is the whole API stalling during a Redis blip.
"""

from django.conf import settings


class TestTaskResults:
    def test_results_are_ignored(self):
        """Nothing reads a task result, so nothing should store one."""
        assert settings.CELERY_TASK_IGNORE_RESULT is True

    def test_no_result_backend_by_default(self):
        """celery.backends.redis retries a lost backend 20 times, one second
        apart, *while preparing the publish*. With a result backend configured
        and Redis down, a checkout took 19 seconds instead of 60 milliseconds -
        long enough to exhaust the worker pool and turn a degraded cache into a
        full outage."""
        assert not settings.CELERY_RESULT_BACKEND

    def test_backend_retries_are_bounded_if_one_is_ever_configured(self):
        assert settings.CELERY_RESULT_BACKEND_MAX_RETRIES <= 5

    def test_publishing_from_a_request_is_bounded(self):
        """The publish happens inside transaction.on_commit, so its worst case
        is paid by a user waiting on a response."""
        assert settings.CELERY_TASK_PUBLISH_RETRY_POLICY["max_retries"] <= 2
        assert settings.CELERY_BROKER_CONNECTION_TIMEOUT <= 5
