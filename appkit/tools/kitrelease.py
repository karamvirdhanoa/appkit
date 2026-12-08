"""What the release builder, the update script and the copy check share (C4; BR1.5,
BR6.1, BR6.6 to BR6.8; NFR7.1 to NFR7.3).

- Where releases live: the kit repo's address is written here once (BR6.7).
- Downloads: HTTPS only, to github.com (the kit repo's releases only) and GitHub's
  release-file hosts, with no key or token, following a redirect only to those, and
  capped at 10 MB each (NFR7.1, NFR7.2).
- The notes line: the one line the release check appends to a release's notes, giving
  the fingerprint file's SHA-256 (BR1.5).
- Fingerprints: reading one, and comparing a folder with it, leaving out only Python's
  own cache files (BR6.8).

Standard library only and nothing from Django or the rest of the kit, because the
update script runs this file from a temporary copy while it replaces `appkit/`.

    python appkit/tools/kitrelease.py notes-line <sha256>
    python appkit/tools/kitrelease.py verify-notes <notes file> <fingerprint file>

The two commands are the release check's (release.yml): the first prints the notes
line, the second exits 0 only when the notes hold exactly one notes line and it equals
the fingerprint file's SHA-256.
"""

import hashlib
import http.client
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

# The kit repo on GitHub, written once (BR6.7). It is public from v0.1.0 (BR1.2).
KIT_REPO = "karamvirdhanoa/appkit"
RELEASES = f"https://github.com/{KIT_REPO}/releases"

KIT_FOLDER = "appkit"
COPY_RECORD = "appkit.lock.json"
IDENTITY_FILE = "app-identity.toml"
VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
MIGRATION = re.compile(r"^[a-z_][a-z0-9_]*\.\d{4}_[A-Za-z0-9_]+$")
MAX_DOWNLOAD = 10 * 1024 * 1024  # each download (NFR7.1)
MAX_UNPACKED = 50 * 1024 * 1024  # the unpacked package (NFR7.1)
TIMEOUT_SECONDS = 30
USER_AGENT = "appkit-updater"

NOTES_LABEL = "Fingerprint SHA-256:"
# The label, then the checksum, with any tags a rendered page puts between them.
NOTES_PATTERN = re.compile(re.escape(NOTES_LABEL) + r"\s*(?:<[^>]*>\s*)*([0-9a-f]{64})\b")


class Refused(Exception):
    """Exit 1: the request can't be carried out, and nothing was changed."""


class Failed(Exception):
    """Exit 2: something didn't match or couldn't be reached; nothing was changed."""


class NotFound(Failed):
    """The address answered 404."""


# Versions, names and the copy record --------------------------------------------


def parse_version(text):
    match = VERSION.match(text or "")
    if not match:
        raise Refused(f"'{text}' is not a release version like v0.1.0.")
    return tuple(int(part) for part in match.groups())


def package_name(version):
    return f"appkit-{version}.tar.gz"


def fingerprint_name(version):
    return f"appkit-{version}.fingerprint.json"


def read_copy_record(app_root):
    """The version the app's copy record names. Raises Failed if it is missing or
    unreadable; the file's text is never repeated."""
    path = Path(app_root) / COPY_RECORD
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        version = record["version"]
        parse_version(version)
        copied_at = datetime.fromisoformat(record["copied_at"])
        if copied_at.tzinfo is None:
            raise ValueError
    except FileNotFoundError as error:
        raise Failed(f"The copy record {COPY_RECORD} is missing.") from error
    except (OSError, ValueError, TypeError, KeyError, Refused) as error:
        raise Failed(f"The copy record {COPY_RECORD} is unreadable.") from error
    return version


def copy_record_text(version, now=None):
    copied_at = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    return json.dumps({"version": version, "copied_at": copied_at}, indent=2) + "\n"


def identity_schema_version(app_root):
    """The `schema_version` in the app's identity file (read without the kit)."""
    path = Path(app_root) / IDENTITY_FILE
    try:
        with path.open("rb") as handle:
            value = tomllib.load(handle)["schema_version"]
    except (OSError, tomllib.TOMLDecodeError, KeyError) as error:
        raise Failed(f"The identity file {IDENTITY_FILE} is missing or unreadable.") from error
    if not isinstance(value, int) or isinstance(value, bool):
        raise Failed(f"The identity file {IDENTITY_FILE} has an unreadable schema_version.")
    return value


# The notes line -------------------------------------------------------------------


def notes_line(fingerprint_sha256):
    if not SHA256.match(fingerprint_sha256):
        raise ValueError("not a SHA-256 checksum")
    return f"{NOTES_LABEL} {fingerprint_sha256}"


def notes_sha256(text):
    """The checksum in the notes line, from the notes or the rendered release page.
    None unless there is exactly one, so an unclear page never passes."""
    found = set(NOTES_PATTERN.findall(text))
    return found.pop() if len(found) == 1 else None


# Files and fingerprints -----------------------------------------------------------


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def is_python_cache(parts):
    """Python's own cache files, the only thing the checks leave out (BR6.8)."""
    return "__pycache__" in parts or parts[-1].endswith(".pyc")


def safe_relative(path):
    """Whether a fingerprint path is a plain path inside the kit folder."""
    if not path or "\\" in path or path.startswith("/"):
        return False
    parts = PurePosixPath(path).parts
    return all(part not in ("", ".", "..") for part in parts) and ":" not in parts[0]


def folder_files(folder):
    """{relative path: sha256} for every file under `folder`, and the paths of any
    links, leaving out Python's own cache files. Paths use forward slashes."""
    folder = Path(folder)
    files, links = {}, []
    for here, subfolders, names in os.walk(folder):
        here = Path(here)
        for name in list(subfolders):
            path = here / name
            if path.is_symlink():
                links.append(path.relative_to(folder).as_posix())
                subfolders.remove(name)
            elif name == "__pycache__":
                subfolders.remove(name)
        for name in names:
            path = here / name
            relative = path.relative_to(folder)
            if is_python_cache(relative.parts):
                continue
            if path.is_symlink() or not path.is_file():
                links.append(relative.as_posix())
                continue
            files[relative.as_posix()] = sha256_file(path)
    return files, sorted(links)


@dataclass(frozen=True)
class Differences:
    edited: list
    added: list
    removed: list
    links: list

    def __bool__(self):
        return bool(self.edited or self.added or self.removed or self.links)

    def lines(self):
        return (
            [f"edited: {path}" for path in self.edited]
            + [f"added: {path}" for path in self.added]
            + [f"removed: {path}" for path in self.removed]
            + [f"not a plain file: {path}" for path in self.links]
        )


def compare(expected, folder):
    """How the files under `folder` differ from a fingerprint's `files`."""
    actual, links = folder_files(folder)
    return Differences(
        edited=sorted(p for p in expected if p in actual and actual[p] != expected[p]),
        added=sorted(p for p in actual if p not in expected),
        removed=sorted(p for p in expected if p not in actual),
        links=links,
    )


def parse_fingerprint(data, version):
    """A fingerprint's fields, checked for shape. Raises Failed on anything odd."""
    try:
        fingerprint = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise Failed("The fingerprint is not readable.") from error
    if not isinstance(fingerprint, dict):
        raise Failed("The fingerprint is not readable.")
    files = fingerprint.get("files")
    migrations = fingerprint.get("migrations")
    schema = fingerprint.get("identity_schema_version")
    problems = [
        fingerprint.get("version") != version,
        not isinstance(fingerprint.get("release_commit"), str)
        or not COMMIT.match(fingerprint["release_commit"]),
        not isinstance(schema, int) or isinstance(schema, bool),
        not isinstance(fingerprint.get("changes_stored_data"), bool),
        not isinstance(migrations, list)
        or not all(isinstance(m, str) and MIGRATION.match(m) for m in migrations),
        not isinstance(files, dict)
        or not files
        or not all(
            isinstance(p, str) and safe_relative(p) and isinstance(s, str) and SHA256.match(s)
            for p, s in files.items()
        ),
    ]
    if any(problems):
        raise Failed(f"The fingerprint for {version} is not a valid fingerprint for it.")
    return fingerprint


# Downloads ------------------------------------------------------------------------


@dataclass(frozen=True)
class Policy:
    """Where downloads may come from: (scheme, host[:port]) pairs, each with an
    optional path every address there must start with."""

    origins: dict

    def allows(self, url):
        try:
            parts = urlsplit(url)
        except ValueError:
            return False
        key = (parts.scheme.lower(), parts.netloc.lower())
        if key not in self.origins:
            return False
        prefix = self.origins[key]
        return prefix is None or parts.path.startswith(prefix)


GITHUB = Policy(
    origins={
        ("https", "github.com"): f"/{KIT_REPO}/releases/",
        ("https", "release-assets.githubusercontent.com"): None,
        ("https", "objects.githubusercontent.com"): None,
    }
)


class Blocked(Failed):
    """A redirect to an address the policy doesn't allow."""


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, policy):
        super().__init__()
        self.policy = policy

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.policy.allows(newurl):
            raise Blocked("A download was redirected to an address that isn't allowed.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, policy=GITHUB, limit=None):
    """The bytes at `url`. No key or token is ever sent (NFR7.2)."""
    limit = limit or MAX_DOWNLOAD
    if not policy.allows(url):
        raise Blocked("That download address isn't allowed.")
    opener = urllib.request.build_opener(_CheckedRedirects(policy))
    # The policy above allows only its own schemes and hosts (https for the real one).
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            if not policy.allows(response.geturl()):
                raise Blocked("A download ended at an address that isn't allowed.")
            length = response.headers.get("Content-Length", "")
            if length.isdigit() and int(length) > limit:
                raise Failed(f"A download is larger than {limit // (1024 * 1024)} MB.")
            chunks, size = [], 0
            while chunk := response.read(64 * 1024):
                size += len(chunk)
                if size > limit:
                    raise Failed(f"A download is larger than {limit // (1024 * 1024)} MB.")
                chunks.append(chunk)
            return b"".join(chunks)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise NotFound("Not found on GitHub.") from error
        raise Failed(f"GitHub answered {error.code}.") from error
    except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
        raise Failed("GitHub could not be reached.") from error


@dataclass(frozen=True)
class Releases:
    """The addresses of one kit repo's releases (the real one, or a test's)."""

    base: str = RELEASES
    policy: Policy = GITHUB

    def page(self, version):
        return f"{self.base}/tag/{version}"

    def download(self, name, version):
        return f"{self.base}/download/{version}/{name}"

    def repo_path(self):
        return urlsplit(self.base).path.rsplit("/releases", 1)[0]

    def fetch_fingerprint(self, version):
        """The published fingerprint's bytes. Raises NotFound if there is none."""
        return fetch(self.download(fingerprint_name(version), version), self.policy)

    def tag_commit(self, page):
        """The commit the release's tag points at, from the release page's own link
        to it. None unless the page links exactly one commit that way."""
        link = re.compile(r'href="' + re.escape(self.repo_path()) + r'/commit/([0-9a-f]{40})"')
        found = set(link.findall(page))
        return found.pop() if len(found) == 1 else None


# The release check's two commands ---------------------------------------------------


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    match argv:
        case ["notes-line", checksum] if SHA256.match(checksum):
            print(notes_line(checksum))
            return 0
        case ["verify-notes", notes_file, fingerprint_file]:
            found = notes_sha256(Path(notes_file).read_text(encoding="utf-8"))
            actual = sha256_file(fingerprint_file)
            if found != actual:
                print("The notes line does not match the attached fingerprint.")
                return 1
            print("The notes line matches the attached fingerprint.")
            return 0
    print("Use: kitrelease.py notes-line <sha256> | verify-notes <notes> <fingerprint>")
    return 2


if __name__ == "__main__":
    sys.exit(main())
