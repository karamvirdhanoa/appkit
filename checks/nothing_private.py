"""The nothing-private check (BR3.4, NFR8.2): fails if the tree it is given holds
anything private. Kept at the kit's root and never shipped in `appkit/`.

It fails on any of these:

- a `.env` file (any file named `.env` or starting `.env.`, except `.env.example`);
- a database file: `*.sqlite3`, `*.sqlite`, `*.db`, or a `-wal` or `-shm` file;
- an export file, by the journal's export names (`mood-journal-<date>.json` or
  `.csv`, and the export's lock file);
- anything under a `private-inputs/`, `aidlc/` or `.claude/` folder;
- an email address outside `example.com`, `example.org`, `example.net`, the `test`
  and `invalid` names, and GitHub's no-reply addresses (`...@users.noreply.github.com`,
  and `noreply@github.com`, which GitHub commits merges with).

It prints each finding as the file's path and the kind of finding, and never the
matched text. A file found by its name is never opened, so a `.env` file is never
read. Git's own folder and the tool caches are skipped.

    python checks/nothing_private.py [folder]     (default: the current folder)

Exits 0 when nothing is found, 1 when something is.
"""

import argparse
import re
import sys
from pathlib import Path

SKIPPED_FOLDERS = frozenset(
    {".git", "__pycache__", ".ruff_cache", ".pytest_cache", "htmlcov", ".venv", "venv"}
)
SKIPPED_FILES = frozenset({".coverage"})
PRIVATE_FOLDERS = frozenset({"private-inputs", "aidlc", ".claude"})
DATABASE_SUFFIXES = (".sqlite3", ".sqlite", ".db", "-wal", "-shm")
EXPORT_NAMES = (
    re.compile(r"^mood-journal-\d{4}-\d{2}-\d{2}\.(json|csv)$"),
    re.compile(r"^moodjournal-export-.+\.lock$"),
)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})")
ALLOWED_DOMAINS = ("example.com", "example.org", "example.net")
ALLOWED_LAST_NAMES = ("test", "invalid")
NO_REPLY_DOMAIN = "users.noreply.github.com"
# The one address GitHub itself commits merges with; no person's address.
GITHUB_MERGE_ADDRESS = "noreply@github.com"

ENV_FILE = "a .env file"
DATABASE_FILE = "a database file"
EXPORT_FILE = "an export file"
PRIVATE_FOLDER = "inside a private folder"
EMAIL_ADDRESS = "an email address that isn't a made-up or no-reply one"


def is_allowed_domain(domain):
    domain = domain.lower().rstrip(".")
    if domain == NO_REPLY_DOMAIN:
        return True
    if any(domain == allowed or domain.endswith(f".{allowed}") for allowed in ALLOWED_DOMAINS):
        return True
    return domain.rsplit(".", 1)[-1] in ALLOWED_LAST_NAMES


def name_finding(relative):
    """The kind of finding a file's path alone shows, or None."""
    parts = relative.parts
    if PRIVATE_FOLDERS & set(parts[:-1]) or parts[0] in PRIVATE_FOLDERS:
        return PRIVATE_FOLDER
    name = parts[-1]
    if (name == ".env" or name.startswith(".env.")) and name != ".env.example":
        return ENV_FILE
    if name.lower().endswith(DATABASE_SUFFIXES):
        return DATABASE_FILE
    if any(pattern.match(name) for pattern in EXPORT_NAMES):
        return EXPORT_FILE
    return None


def has_private_email(path):
    """Whether a text file holds an email address outside the allowed ones. A file
    that isn't text is not searched."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError, OSError:
        return False
    return text_has_private_email(text)


def text_has_private_email(text):
    """Whether the text holds an email address outside the allowed ones."""
    return any(
        match.group(0).lower() != GITHUB_MERGE_ADDRESS and not is_allowed_domain(match.group(1))
        for match in EMAIL.finditer(text)
    )


def files_in(root):
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if SKIPPED_FOLDERS & set(relative.parts):
            continue
        if path.is_file() and relative.name not in SKIPPED_FILES:
            yield path, relative


def findings(root):
    """(path, kind) for everything private under `root`, in path order."""
    root = Path(root)
    found = []
    for path, relative in files_in(root):
        kind = name_finding(relative)
        if kind is None and has_private_email(path):
            kind = EMAIL_ADDRESS
        if kind is not None:
            found.append((relative.as_posix(), kind))
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", nargs="?", default=".", type=Path)
    arguments = parser.parse_args(argv)
    found = findings(arguments.folder)
    for relative, kind in found:
        print(f"{relative}: {kind}")
    if found:
        print(f"Nothing-private check failed: {len(found)} finding(s).")
        return 1
    print("Nothing-private check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
