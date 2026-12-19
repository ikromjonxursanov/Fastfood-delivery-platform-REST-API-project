"""Celery application.

Task modules are autodiscovered from every installed app (``<app>/tasks.py``).
"""

import os

from celery import Celery
from celery.signals import before_task_publish, task_prerun

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")

app = Celery("fastfood")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@before_task_publish.connect
def attach_request_id(headers=None, **_kwargs):
    """Carry the HTTP correlation id into the task message.

    Without this the trace stops at the web worker, and an order confirmation
    that failed inside Celery cannot be tied back to the checkout that queued it.
    """
    from core.context import get_request_id

    if headers is not None:
        headers["request_id"] = get_request_id()


@task_prerun.connect
def bind_request_id(task=None, **_kwargs):
    """Re-bind the propagated id so task log lines share the HTTP trace."""
    from core.context import set_request_id

    request_id = getattr(getattr(task, "request", None), "request_id", None)
    set_request_id(request_id or "-")
