"""A made-up kit release served from a temporary folder by `http.server` (U3c).

`MadeUpReleases` builds real releases with the real builder from a throwaway git repo
(`MadeUpKitRepo`), and serves them on 127.0.0.1 in the same layout as GitHub:

    /made-up/appkit/releases/tag/<version>                         the release page
    /made-up/appkit/releases/download/<version>/appkit-<version>.tar.gz
    /made-up/appkit/releases/download/<version>/appkit-<version>.fingerprint.json

The release page is a small made-up HTML page shaped like GitHub's: a relative link to
the tag's commit, and the notes with the checksum line. The tests hand the update
script and the copy check a `Releases` pointing here, with a policy that allows this
server. The scripts' command lines have no such option, so a real update can never be
pointed elsewhere. No network beyond this computer is used.
"""

import http.server
import tempfile
import threading
from pathlib import Path

from appkit.tools import build_release, kitrelease
from tests.tools.made_up_kit import MadeUpKitRepo

REPO_PATH = "/made-up/appkit"
OTHER_COMMIT = "1" * 40


class _Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - the standard library's name
        target = self.server.redirects.get(self.path)
        if target:
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, *args):
        pass


class _QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # A client that stops reading early (the size-cap tests) is expected.
        pass


class Server:
    def __init__(self, folder):
        handler = lambda *a, **k: _Handler(*a, directory=str(folder), **k)  # noqa: E731
        self.httpd = _QuietServer(("127.0.0.1", 0), handler)
        self.httpd.redirects = {}
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class MadeUpReleases:
    def __init__(self):
        self.repo = MadeUpKitRepo()
        self._folder = tempfile.TemporaryDirectory(prefix="made-up-releases-")
        self.serve = Path(self._folder.name)
        self.server = Server(self.serve)
        self.base = f"http://127.0.0.1:{self.server.port}{REPO_PATH}/releases"
        self.policy = kitrelease.Policy(
            origins={
                ("http", f"127.0.0.1:{self.server.port}"): f"{REPO_PATH}/releases/",
                ("http", f"localhost:{self.server.port}"): None,
            }
        )
        self.built = {}

    @property
    def releases(self):
        return kitrelease.Releases(base=self.base, policy=self.policy)

    def folder(self, version):
        folder = self.serve / REPO_PATH.strip("/") / "releases" / "download" / version
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def publish(self, version, changes=None, page_sha=None, page_commit=None, fingerprint=True):
        """Commit `changes`, tag, build with the real builder and serve the release."""
        if changes:
            self.repo.write(changes)
        commit = self.repo.commit(f"Made-up release {version}")
        self.repo.tag(version)
        package, fingerprint_bytes = build_release.build(self.repo.root, version)
        self.built[version] = (package, fingerprint_bytes)
        self.attach(version, kitrelease.package_name(version), package)
        if fingerprint:
            self.attach(version, kitrelease.fingerprint_name(version), fingerprint_bytes)
        self.write_page(
            version,
            page_sha or kitrelease.sha256_bytes(fingerprint_bytes),
            page_commit or commit,
        )
        return commit

    def attach(self, version, name, data):
        (self.folder(version) / name).write_bytes(data)

    def write_page(self, version, checksum, commit):
        page = self.serve / REPO_PATH.strip("/") / "releases" / "tag" / version
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(
            "<!DOCTYPE html><html><body>\n"
            f'<a href="{REPO_PATH}/commit/{commit}" class="Link"><code>{commit[:7]}</code></a>\n'
            '<div class="markdown-body">\n'
            f"<p>Made-up notes for {version}. Released from "
            f'<a href="https://github.com{REPO_PATH}/commit/{OTHER_COMMIT}">{OTHER_COMMIT[:7]}'
            "</a>.</p>\n"
            f"<p>Fingerprint SHA-256: <code>{checksum}</code></p>\n"
            "</div></body></html>\n",
            encoding="utf-8",
        )

    def redirect(self, version, name, target):
        path = f"{REPO_PATH}/releases/download/{version}/{name}"
        self.server.httpd.redirects[path] = target

    def cleanup(self):
        self.server.stop()
        self._folder.cleanup()
        self.repo.cleanup()
