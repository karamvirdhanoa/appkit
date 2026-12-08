"""What backup and restore share (W3, W4; BR4.1, BR4.3, BR4.5, BR4.6, NFR2.6, NFR2.7).

- The backup folder comes from `<P>BACKUP_DIR` only, and is refused if unset, missing,
  inside a git repo or inside the app's own folder.
- The app is reached only through Docker Compose: the file named by `--compose`,
  whose top-level name must start with the short name, and its `app` service. The
  database's place in the container comes from that service's environment as
  Compose resolves it (`<P>DB_PATH`), else `/data/<database_file>`; a variable on
  the laptop is never used.
- Every Docker command is an argument list, never a shell line, and its output is
  never printed: only paths, names, counts and outcomes are (BR4.5).

Standard library only, and nothing from Django, so the scripts run on the laptop
without loading the app.
"""

import json
import os
import posixpath
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

APP = "app"
DEFAULT_COMPOSE = "compose.laptop.yaml"
DATA_FOLDER = "/data"
STEPS_MODULE = "appkit.ops.db_steps"
# Folders never searched for migration files.
SKIPPED_FOLDERS = frozenset({".git", ".venv", "venv", "node_modules", "tests", "__pycache__"})


class Refused(Exception):
    """A check failed before anything changed. The message names the problem only."""


class DockerFailed(Exception):
    """A Docker step failed. The message names the step, never Docker's output."""


def stamp(now=None):
    """The UTC date-time used in file names, such as 20261208T093000Z."""
    return (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")


# The backup folder -----------------------------------------------------------


def backup_folder(environ, identity, app_root):
    """The folder `<P>BACKUP_DIR` names, refused unless it is safe (BR4.3, NFR2.7)."""
    setting = f"{identity.env_prefix}BACKUP_DIR"
    value = (environ.get(setting) or "").strip()
    if not value:
        raise Refused(f"{setting} is not set. Set it to a folder outside every git repo.")
    folder = Path(value).expanduser().resolve()
    if not folder.is_dir():
        raise Refused(f"{setting} is not a folder that exists: {folder}")
    if folder.is_relative_to(Path(app_root).resolve()):
        raise Refused(f"{setting} is inside the app's own folder: {folder}")
    for place in (folder, *folder.parents):
        if (place / ".git").exists():
            raise Refused(f"{setting} is inside a git repo ({place}): {folder}")
    return folder


def keep_private(path):
    """Make a backup file readable by the laptop's user only, where the system allows
    it (NFR2.7). On Windows the laptop's own account controls access instead."""
    try:
        os.chmod(path, 0o600)
    except NotImplementedError, OSError:
        pass


# Database files on the laptop --------------------------------------------------


def _open_read_only(path):
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)


def passes_integrity_check(path):
    """Whether the file opens as a database and passes SQLite's integrity check."""
    try:
        connection = _open_read_only(path)
        try:
            (result,) = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return False
    return result == "ok"


def applied_migrations(path):
    """The (app label, name) pairs a database file records as applied."""
    try:
        connection = _open_read_only(path)
        try:
            rows = connection.execute("SELECT app, name FROM django_migrations").fetchall()
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise Refused(f"The backup has no readable record of database changes: {path}") from error
    return {(app, name) for app, name in rows}


@dataclass(frozen=True)
class KnownMigrations:
    """The migration files in the app's folder: the kit copy's and the app's own."""

    by_label: dict
    kit_labels: frozenset

    def unknown(self, applied):
        """Applied changes no file here knows, for labels this folder has: the
        backup is newer than the code."""
        return sorted(
            (label, name)
            for label, name in applied
            if label in self.by_label and name not in self.by_label[label]
        )

    def missing(self, applied):
        """Changes this code has that the backup lacks: the backup is older."""
        return sorted(
            (label, name)
            for label, names in self.by_label.items()
            for name in names
            if (label, name) not in applied
        )


def known_migrations(app_root):
    """Every migration file under the app's folder, by app label (the folder holding
    `migrations/`). Labels kept by Django and other libraries (sessions, auth and so
    on) live in the image, not here, so they are not compared."""
    app_root = Path(app_root)
    by_label, kit_labels = {}, set()
    for folder, subfolders, files in os.walk(app_root):
        subfolders[:] = sorted(
            name for name in subfolders if name not in SKIPPED_FOLDERS and not name.startswith(".")
        )
        here = Path(folder)
        if here.name != "migrations" or "__init__.py" not in files:
            continue
        label = here.parent.name
        names = {
            name[:-3]
            for name in files
            if name.endswith(".py") and name[:4].isdigit() and name[4:5] == "_"
        }
        by_label.setdefault(label, set()).update(names)
        if here.is_relative_to(app_root / "appkit"):
            kit_labels.add(label)
    return KnownMigrations(by_label=by_label, kit_labels=frozenset(kit_labels))


def change_names(pairs):
    return ", ".join(f"{label}.{name}" for label, name in pairs)


# Docker Compose --------------------------------------------------------------


class Compose:
    """One Compose file's app, reached only through `docker compose`."""

    def __init__(self, compose_file, run=subprocess.run):
        self.file = str(compose_file)
        self._run = run

    def command(self, *args):
        return ["docker", "compose", "-f", self.file, *args]

    def call(self, step, *args):
        """Run one step; its output is returned to the caller, never printed."""
        try:
            result = self._run(  # noqa: S603 - an argument list, never a shell
                self.command(*args), capture_output=True, text=True, check=False
            )
        except OSError as error:
            raise DockerFailed(f"Docker could not be started ({step}).") from error
        if result.returncode != 0:
            raise DockerFailed(f"Docker could not {step}.")
        return result.stdout

    def check(self, identity):
        """Check the Compose file (BR4.6) and return the database's place in the app
        container. Raises Refused before anything is touched."""
        if not Path(self.file).is_file():
            raise Refused(f"The Compose file is missing: {self.file}")
        try:
            config = json.loads(self.call("read the Compose file", "config", "--format", "json"))
        except (DockerFailed, ValueError) as error:
            raise Refused(f"Docker couldn't read the Compose file: {self.file}") from error
        if not str(config.get("name", "")).startswith(identity.short_name):
            raise Refused(
                f"The Compose file's project name must start with '{identity.short_name}'."
            )
        service = (config.get("services") or {}).get(APP)
        if not isinstance(service, dict):
            raise Refused(f"The Compose file has no '{APP}' service.")
        environment = service.get("environment") or {}
        database = environment.get(f"{identity.env_prefix}DB_PATH")
        return database or posixpath.join(DATA_FOLDER, identity.database_file)

    def app_is_running(self):
        listed = self.call("list the running services", "ps", "--status", "running", "--services")
        return APP in listed.split()

    def step_in_running_app(self, *args):
        return self.call(
            "run a database step in the app", "exec", "-T", APP, "python", "-m", STEPS_MODULE, *args
        )

    def step_in_one_off_container(self, *args):
        return self.call(
            "run a database step in a one-off container",
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--entrypoint",
            "python",
            APP,
            "-m",
            STEPS_MODULE,
            *args,
        )

    def copy_out(self, container_path, laptop_path):
        self.call("copy the file out", "cp", f"{APP}:{container_path}", str(laptop_path))

    def copy_in(self, laptop_path, container_path):
        self.call("copy the file in", "cp", str(laptop_path), f"{APP}:{container_path}")

    def stop_app(self):
        self.call("stop the app", "stop", APP)

    def start_app(self):
        self.call("start the app", "start", APP)

    def health(self):
        """The health command's exit code and its lines (names and outcomes only)."""
        try:
            result = self._run(  # noqa: S603 - an argument list, never a shell
                self.command("exec", "-T", APP, "python", "manage.py", "health"),
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError:
            return 1, []
        return result.returncode, result.stdout.splitlines()


def in_volume(database, kind, short_name, when):
    """A temporary file's place beside the database in the data volume."""
    return posixpath.join(posixpath.dirname(database), f".{short_name}-{kind}-{when}.sqlite3")
