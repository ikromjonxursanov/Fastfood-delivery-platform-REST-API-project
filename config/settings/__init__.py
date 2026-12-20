"""Settings package.

``DJANGO_SETTINGS_MODULE`` must name a concrete module - ``config.settings.local``,
``config.settings.production`` or ``config.settings.test`` - never this package.
``manage.py`` defaults to ``config.settings.local`` and the container sets
``config.settings.production`` explicitly.
"""
