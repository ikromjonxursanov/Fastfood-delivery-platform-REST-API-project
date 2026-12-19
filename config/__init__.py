"""Project package.

Importing the Celery app here guarantees that ``@shared_task`` decorators bind
to it as soon as Django loads, no matter which entry point started the process.
"""

from .celery import app as celery_app

__all__ = ["celery_app"]
