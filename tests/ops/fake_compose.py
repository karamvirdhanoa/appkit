"""A made-up app for the backup and restore tests that need no Docker (U3b).

`MadeUpApp` is a throwaway folder holding:
- `root/`: the app's folder, with a made-up identity file (the kit's test names) and
  made-up migration files for `access` and `kitdemo`;
- `volume/`: what stands in for the app's data volume (`/data` in the container);
- `backups/`: the backup folder `KIT_BACKUP_DIR` names;
- `compose.laptop.yaml`: an empty file, so the Compose file exists.

`FakeDocker` answers the `docker compose` argument lists the scripts send. It runs
the real database steps (`appkit.ops.db_steps`) on the volume folder, so the copies
are real SQLite copies, and records every command, so a test can see what was run,
and that it was an argument list.

Made-up data only: the database holds one table of made-up notes with a marker
phrase that must never appear in any output.
"""

import contextlib
import io
import json
import posixpath
import shutil
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

from appkit.ops import db_steps
from tests.helpers import identity_values, toml_text

MARKER = "Made-up marker phrase 7731"
SHORT_NAME = "kittest"
PREFIX = "KIT_"
DATABASE = "/data/kittest.sqlite3"
MIGRATIONS = {
    "access": ["0001_initial", "0002_passcode_lock", "0003_people_and_invites"],
    "kitdemo": ["0001_initial"],
}
# Changes the database records that live in the image, not the app's folder.
LIBRARY_MIGRATIONS = [("sessions", "0001_initial"), ("auth", "0012_made_up")]


def safe_config(**changes):
    config = {
        "name": f"{SHORT_NAME}-laptop",
        "services": {"app": {"environment": {f"{PREFIX}RUN_MODE": "laptop"}}},
    }
    config.update(changes)
    return config


class MadeUpApp:
    def __init__(self):
        self._folder = tempfile.TemporaryDirectory(prefix="kittest-ops-")
        base = Path(self._folder.name)
        self.root = base / "app"
        self.volume = base / "volume"
        self.backups = base / "backups"
        for folder in (self.root, self.volume, self.backups):
            folder.mkdir()
        (self.root / "app-identity.toml").write_text(toml_text(identity_values()), encoding="utf-8")
        self.compose_file = self.root / "compose.laptop.yaml"
        self.compose_file.write_text("# made-up\n", encoding="utf-8")
        self.write_migration_files(MIGRATIONS)
        self.environ = {f"{PREFIX}BACKUP_DIR": str(self.backups)}

    def write_migration_files(self, migrations):
        places = {"access": self.root / "appkit" / "access", "kitdemo": self.root / "kitdemo"}
        for label, names in migrations.items():
            folder = places[label] / "migrations"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "__init__.py").write_text("", encoding="utf-8")
            for name in names:
                (folder / f"{name}.py").write_text("# made-up\n", encoding="utf-8")

    @property
    def database(self):
        return self.volume / "kittest.sqlite3"

    def make_database(self, path=None, notes=("Made-up note",), migrations=None):
        """A made-up app database: its migrations record and one table of notes."""
        path = Path(path or self.database)
        connection = sqlite3.connect(path)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE django_migrations (app TEXT, name TEXT)")
        connection.execute("CREATE TABLE note (text TEXT)")
        pairs = migrations if migrations is not None else all_migrations()
        connection.executemany("INSERT INTO django_migrations VALUES (?, ?)", pairs)
        connection.executemany("INSERT INTO note VALUES (?)", [(note,) for note in notes])
        connection.commit()
        connection.close()
        return path

    def cleanup(self):
        self._folder.cleanup()


def all_migrations():
    return [(label, name) for label, names in MIGRATIONS.items() for name in names] + list(
        LIBRARY_MIGRATIONS
    )


def notes_in(path):
    connection = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        return [text for (text,) in connection.execute("SELECT text FROM note ORDER BY rowid")]
    finally:
        connection.close()


class FakeDocker:
    """Stands in for `docker compose -f <file> ...`, as the scripts call it."""

    def __init__(self, app, config=None, running=True, health_code=0):
        self.app = app
        self.config = safe_config() if config is None else config
        self.running = running
        self.health_code = health_code
        self.health_lines = None
        self.health_asked = 0
        self.calls = []
        self.corrupt_copies = False
        self.fail_step = None
        self.on_stop = None

    def __call__(self, args, **options):
        assert isinstance(args, list), "every Docker command must be an argument list"
        assert options.get("check") is False and options.get("capture_output") is True
        self.calls.append(args)
        assert args[:3] == ["docker", "compose", "-f"], args
        rest = args[4:]
        if self.fail_step and rest[: len(self.fail_step)] == self.fail_step:
            return self.answer(1)
        return self.answer(*self.handle(rest))

    @staticmethod
    def answer(code, stdout=""):
        return SimpleNamespace(returncode=code, stdout=stdout, stderr="")

    def handle(self, rest):
        match rest:
            case ["config", "--format", "json"]:
                return 0, json.dumps(self.config)
            case ["ps", "--status", "running", "--services"]:
                return 0, "app\n" if self.running else ""
            case ["exec", "-T", "app", "python", "-m", "appkit.ops.db_steps", *step]:
                if not self.running:
                    return (1,)
                return (self.db_step(step),)
            case ["exec", "-T", "app", "python", "manage.py", "health"]:
                if not self.running:
                    return (1,)
                self.health_asked += 1
                if self.health_lines is not None:
                    return self.health_code, "".join(f"{line}\n" for line in self.health_lines)
                verdict = "working" if self.health_code == 0 else "not working"
                return self.health_code, f"{verdict}\ndatabase: readable\n"
            case ["run", "--rm", "--no-deps", "-T", "--entrypoint", "python", "app", "-m",
                  "appkit.ops.db_steps", *step]:  # fmt: skip
                return (self.db_step(step),)
            case ["cp", source, target]:
                return (self.copy(source, target),)
            case ["stop", "app"]:
                self.running = False
                if self.on_stop:
                    self.on_stop()
                return (0,)
            case ["start", "app"]:
                self.running = True
                return (0,)
        raise AssertionError(f"unexpected Docker command: {rest}")

    def on_laptop(self, container_path):
        relative = posixpath.relpath(container_path, "/data")
        assert not relative.startswith(".."), container_path
        return self.app.volume / relative

    def db_step(self, step):
        name, *paths = step
        mapped = [str(self.on_laptop(path)) for path in paths]
        with contextlib.redirect_stderr(io.StringIO()):
            return db_steps.main([name, *mapped])

    def copy(self, source, target):
        if source.startswith("app:"):
            source_path, target_path = self.on_laptop(source[4:]), Path(target)
        else:
            source_path, target_path = Path(source), self.on_laptop(target[4:])
        if not source_path.exists():
            return 1
        if self.corrupt_copies and target_path.parent != self.app.volume:
            target_path.write_bytes(b"made-up bytes, not a database")
            return 0
        shutil.copyfile(source_path, target_path)
        return 0

    def commands(self):
        """Each command after `docker compose -f <file>`, joined for easy reading."""
        return [" ".join(call[4:]) for call in self.calls]
