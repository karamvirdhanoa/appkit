"""Simple questions about the database, the key file, the kit copy and the test
helpers. The answers hold no one's records."""

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from appkit.access.cloudflare import KeyFile, KeysUnusable

KEYS_WARN_FROM = timedelta(days=7)
# The test helpers' folder. A running app must not hold it (BR5.2, NFR1.13): each
# app's image leaves it out, and the start check refuses if it is there anyway.
TESTING_FOLDER = Path(__file__).resolve().parents[1] / "testing"


@dataclass(frozen=True)
class KeyStatus:
    problem: str = ""
    warning: str = ""
    age_days: int | None = None


def database_is_working():
    """Do a simple read. The migrations table exists only in a real app database."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM django_migrations LIMIT 1")
            cursor.fetchone()
    except DatabaseError:
        return False
    return True


def pending_migrations():
    """Every migration not yet applied, as `app_label.name`, in the order they would
    run. Raises DatabaseError if it can't tell. Never applies anything (BR5.3)."""
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return [f"{migration.app_label}.{migration.name}" for migration, _ in plan]


def database_is_up_to_date():
    """Return whether every migration has run. Raises DatabaseError if it can't tell."""
    return not pending_migrations()


def key_file_status(path, now=None):
    """Whether the key file can be used, and a warning from 7 days old (NFR14.4)."""
    try:
        key_set = KeyFile(path).current(now)
    except KeysUnusable as problem:
        return KeyStatus(problem=f"keys {problem.reason.replace('_', ' ')}")
    age = key_set.age(now)
    if age >= KEYS_WARN_FROM:
        return KeyStatus(
            warning=f"keys are {age.days} days old; check the key helper's log",
            age_days=age.days,
        )
    return KeyStatus(age_days=age.days)


def test_helpers_present():
    """Whether the test helpers' folder is in this copy of the kit."""
    return TESTING_FOLDER.exists()
