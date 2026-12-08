"""Throwaway git repos and made-up kit files for the release-tool tests (U3c).

`MadeUpKitRepo` is a git repo in a temporary folder holding a small made-up `appkit/`
folder, committed and tagged by a made-up author with an example.com address. Nothing
here touches the real kit repo or GitHub.
"""

import subprocess
import tempfile
from pathlib import Path

MADE_UP_FILES = {
    "appkit/__init__.py": "# made-up kit\n",
    "appkit/core/__init__.py": "",
    "appkit/core/identity.py": "# made-up\nSCHEMA_VERSION = 1\n",
    "appkit/access/__init__.py": "",
    "appkit/access/migrations/__init__.py": "",
    "appkit/access/migrations/0001_initial.py": "# made-up 1\n",
    "appkit/access/migrations/0002_made_up.py": "# made-up 2\n",
    "appkit/tools/update_kit.py": "# made-up updater\n",
    "appkit/tools/kitrelease.py": "# made-up shared code\n",
    "README.md": "made-up, not shipped\n",
}
AUTHOR = ("Made-up Builder", "builder@example.com")


def run_git(folder, *args, env=None, text_input=None):
    result = subprocess.run(  # noqa: S603 - an argument list
        ["git", "-C", str(folder), *args],  # noqa: S607
        capture_output=True,
        check=False,
        input=text_input,
        env=env,
    )
    if result.returncode != 0:
        raise AssertionError(f"git {args[0]} failed in the made-up repo")
    return result.stdout.decode("utf-8").strip()


class MadeUpKitRepo:
    def __init__(self, files=None):
        self._folder = tempfile.TemporaryDirectory(prefix="made-up-kit-repo-")
        self.root = Path(self._folder.name)
        run_git(self.root, "init", "--quiet", "--initial-branch=main")
        for key, value in (
            ("user.name", AUTHOR[0]),
            ("user.email", AUTHOR[1]),
            ("core.autocrlf", "false"),
            ("commit.gpgsign", "false"),
            ("tag.gpgsign", "false"),
        ):
            run_git(self.root, "config", key, value)
        self.write(MADE_UP_FILES if files is None else files)

    def write(self, files):
        for relative, text in files.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)

    def remove(self, relative):
        run_git(self.root, "rm", "--quiet", relative)

    def commit(self, message="Made-up change"):
        run_git(self.root, "add", "--all")
        run_git(self.root, "commit", "--quiet", "--allow-empty", "-m", message)
        return run_git(self.root, "rev-parse", "HEAD")

    def tag(self, name):
        run_git(self.root, "tag", name)

    def add_link(self, relative, target="core/identity.py"):
        blob = run_git(self.root, "hash-object", "-w", "--stdin", text_input=target.encode())
        run_git(self.root, "update-index", "--add", "--cacheinfo", f"120000,{blob},{relative}")
        run_git(self.root, "commit", "--quiet", "-m", "Made-up link")

    def cleanup(self):
        self._folder.cleanup()
