"""Enforce case-insensitive email uniqueness at the database level.

``django.contrib.auth.User.email`` is not unique, and the serializer's
``filter(email__iexact=...).exists()`` check is a check-then-act race: two
concurrent registrations both see "no such email" and both commit. Anything
built on "one account per email" - password reset, login by email, support
lookups - is then permanently ambiguous.

A partial, functional unique index is the fix. It cannot be expressed as a model
constraint because the model lives in ``django.contrib.auth``, so it is created
with raw SQL here. ``WHERE email <> ''`` keeps the historical blank-email rows
(superusers created with no address) legal.
"""

from django.db import migrations

CREATE_INDEX = """
CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS auth_user_email_lower_unique
ON auth_user (LOWER(email))
WHERE email <> '';
"""

DROP_INDEX = "DROP INDEX CONCURRENTLY IF EXISTS auth_user_email_lower_unique;"


class Migration(migrations.Migration):
    # CONCURRENTLY cannot run inside a transaction, but it also does not lock the
    # table against writes - which is what makes this safe to deploy against a
    # live database.
    atomic = False

    dependencies = [
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(sql=CREATE_INDEX, reverse_sql=DROP_INDEX),
    ]
