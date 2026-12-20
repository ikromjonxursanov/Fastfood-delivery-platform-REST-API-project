"""Block until the database accepts connections.

Compose's ``depends_on: service_healthy`` covers the normal case, but a managed
database can also be briefly unreachable during failover. Retrying here turns
that into a slow start instead of a crash loop.
"""

import time

from django.core.management.base import BaseCommand
from django.db import connections
from django.db.utils import OperationalError


class Command(BaseCommand):
    help = "Wait for the default database to become available."

    def add_arguments(self, parser):
        parser.add_argument("--timeout", type=int, default=60, help="Seconds to keep trying.")
        parser.add_argument("--interval", type=float, default=1.0)

    def handle(self, *args, **options):
        deadline = time.monotonic() + options["timeout"]
        attempt = 0

        while True:
            attempt += 1
            try:
                connections["default"].ensure_connection()
            except OperationalError as exc:
                if time.monotonic() >= deadline:
                    raise SystemExit(
                        f"Database still unreachable after {options['timeout']}s: {exc}"
                    ) from exc
                self.stdout.write(f"Database unavailable (attempt {attempt}), retrying...")
                time.sleep(options["interval"])
            else:
                self.stdout.write(self.style.SUCCESS("Database is available."))
                return
