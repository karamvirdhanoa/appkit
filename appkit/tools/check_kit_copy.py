"""Check an app's copy of the kit against its published release (W8; BR6.6, BR6.8,
NFR7.3). Run it from the app's folder (each app's GitHub checks do):

    python appkit/tools/check_kit_copy.py

1. Reads `appkit.lock.json`; missing or unreadable is exit 2.
2. Downloads that release's published fingerprint from GitHub over HTTPS, with no key;
   if it can't be fetched or read, exit 2. It never passes on a failure (fail closed).
3. Compares every file in `appkit/` with the fingerprint, leaving out only Python's
   own cache files (`__pycache__` folders, `.pyc` files). Names each edited, added or
   removed file, and anything that isn't a plain file, and exits 1; or passes (exit 0).

Prints versions and file names only. Standard library only.
"""

import sys
from pathlib import Path

try:
    from appkit.tools import kitrelease
except ImportError:  # run as a script: this file's own folder is on the path
    import kitrelease

PASSED, DIFFERS, FAILED = 0, 1, 2


def check(app_root, releases=None):
    """(exit code, lines to print) for the copy in `app_root`."""
    releases = releases or kitrelease.Releases()
    app_root = Path(app_root)
    try:
        version = kitrelease.read_copy_record(app_root)
        fingerprint = kitrelease.parse_fingerprint(releases.fetch_fingerprint(version), version)
    except kitrelease.NotFound:
        return FAILED, [f"Copy check failed: no published fingerprint was found for {version}."]
    except kitrelease.Failed as problem:
        return FAILED, [f"Copy check failed: {problem}"]
    differences = kitrelease.compare(fingerprint["files"], app_root / kitrelease.KIT_FOLDER)
    if differences:
        return DIFFERS, [
            f"Copy check failed: the kit copy differs from release {version}.",
            *differences.lines(),
            "Nobody edits the copy by hand: put the fix in the kit, then take the new release.",
        ]
    return PASSED, [f"Copy check passed: the kit copy matches release {version}."]


def main(app_root=None, releases=None):
    code, lines = check(app_root or Path.cwd(), releases)
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
