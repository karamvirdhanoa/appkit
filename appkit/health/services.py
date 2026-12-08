"""Simple questions about the database and the key file. The answers hold no one's records."""

from dataclasses import dataclass
from datetime import timedelta

from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from appkit.access.cloudflare import KeyFile, KeysUnusable

KEYS_WARN_FROM = timedelta(days=7)


@dataclass(frozen=True)
class KeyStatus:
    problem: str = ""
    warning: str = ""


def database_is_working():
    """Do a simple read. The migrations table exists only in a real app database."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM django_migrations LIMIT 1")
            cursor.fetchone()
    except DatabaseError:
        return False
    return True


def database_is_up_to_date():
    """Return whether every migration has run. Raises DatabaseError if it can't tell."""
    executor = MigrationExecutor(connection)
    return not executor.migration_plan(executor.loader.graph.leaf_nodes())


def key_file_status(path, now=None):
    """Whether the key file can be used, and a warning from 7 days old (NFR14.4)."""
    try:
        key_set = KeyFile(path).current(now)
    except KeysUnusable as problem:
        return KeyStatus(problem=f"keys {problem.reason.replace('_', ' ')}")
    age = key_set.age(now)
    if age >= KEYS_WARN_FROM:
        return KeyStatus(warning=f"keys are {age.days} days old; check the key helper's log")
    return KeyStatus()
