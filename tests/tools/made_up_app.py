"""A made-up app folder holding a copy of a made-up kit release (U3c tests)."""

import hashlib
import io
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from appkit.tools import kitrelease
from tests.helpers import identity_values, toml_text

COPIED_AT = datetime(2026, 12, 8, 9, 30, tzinfo=UTC)


class MadeUpApp:
    def __init__(self, schema_version=1):
        self._folder = tempfile.TemporaryDirectory(prefix="made-up-app-")
        self.root = Path(self._folder.name)
        (self.root / "app-identity.toml").write_text(
            toml_text(identity_values(schema_version=schema_version)), encoding="utf-8"
        )

    @property
    def kit(self):
        return self.root / "appkit"

    @property
    def record(self):
        return self.root / kitrelease.COPY_RECORD

    def take(self, version, package):
        """Put a release in place as the update script would (no checks)."""
        with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
            archive.extractall(self.root, filter="data")
        self.record.write_text(kitrelease.copy_record_text(version, COPIED_AT), encoding="utf-8")

    def snapshot(self):
        """Every file in the app folder with its SHA-256, to prove nothing changed."""
        return {
            path.relative_to(self.root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(self.root.rglob("*"))
            if path.is_file()
        }

    def leftovers(self):
        return sorted(path.name for path in self.root.iterdir() if path.name.startswith("."))

    def cleanup(self):
        self._folder.cleanup()
