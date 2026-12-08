"""The extended Compose check, one test per rule (cicd-pipeline.md, BR5.4, BR5.8, BR6.2 to
BR6.4, NFR1.7, NFR1.8, NFR4.3, Docker set-up review R-03, code review R-01 and R-04).

Docker isn't needed: the samples are shaped like `docker compose config --format json`.

Lifted from the journal's `tests/u2_secure_access/test_check_compose.py` at `6ef01aa`.
The rule tests (`LaptopRuleTests`, `HardeningTests`, `RunModeTextTests`,
`DevDatabaseNameTests`) change only their imports and their names: the variables
carry the kit's test identity's prefix (`KIT_`) where the journal's carried `MOOD_`,
and the volume names start with the kit's short name (`kittest`), as the check now
requires of every app.

Written again for the kit: the journal's file-text tests (`TunnelSecretFileTextTests`)
and command tests (`CommandBothWaysTests`) read the journal's own
`compose.laptop.yaml` and `compose.dev.yaml`. The kit has no Compose files of its
own (the template's arrive in U4), so here they read `MADE_UP_LAPTOP_TEXT` and
`MADE_UP_DEV_TEXT` below: made-up files shaped like the journal's, with the kit's
names. The journal's `RealFilesTests` stay in the journal: they check the journal's
own Compose file, Dockerfile, `.gitignore`, guide and GitHub workflow.
"""

import contextlib
import copy
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from appkit.ops import check_compose
from appkit.ops.check_compose import check_dev, check_laptop, check_laptop_file_text

MADE_UP_TOKEN = "made-up-tunnel-token"
SERVICES = ("app", "tunnel", "key-helper")
RUN_MODE = "KIT_RUN_MODE"
DB_PATH = "KIT_DB_PATH"

# What every laptop container needs (review R-04).
HARDENING = {
    "cap_drop": ["ALL"],
    "read_only": True,
    "security_opt": ["no-new-privileges:true"],
}

SAFE_LAPTOP = {
    "services": {
        "app": {
            "environment": {RUN_MODE: "laptop", "DJANGO_SECRET_KEY": "made-up"},
            "env_file": [{"path": "/home/made-up/kittest/.env", "required": False}],
            "networks": {"private": None},
            "volumes": [
                {"type": "volume", "source": "app-data", "target": "/data"},
                {"type": "volume", "source": "cf-keys", "target": "/keys", "read_only": True},
            ],
            "user": "10001:10001",
        }
        | HARDENING,
        "tunnel": {
            "environment": {"TUNNEL_TOKEN": MADE_UP_TOKEN},
            "env_file": [{"path": "/home/made-up/kittest/.env.tunnel", "required": False}],
            "networks": {"private": None, "tunnel-out": None},
            "user": "65532:65532",
        }
        | HARDENING,
        "key-helper": {
            "environment": {"CF_TEAM_DOMAIN": "made-up-team.cloudflareaccess.com"},
            "networks": {"helper-out": None},
            "volumes": [{"type": "volume", "source": "cf-keys", "target": "/keys"}],
            "user": "10001:10001",
        }
        | HARDENING,
    },
    "networks": {
        "private": {"name": "kittest-laptop_private", "internal": True},
        "tunnel-out": {"name": "kittest-laptop_tunnel-out"},
        "helper-out": {"name": "kittest-laptop_helper-out"},
    },
    "volumes": {
        "app-data": {"name": "kittest-laptop-data"},
        "cf-keys": {"name": "kittest-laptop-cf-keys"},
    },
}

SAFE_DEV = {
    "services": {
        "app": {
            "environment": {RUN_MODE: "development", DB_PATH: "/data/dev-kittest.sqlite3"},
            "networks": {"private": None},
            "ports": [{"host_ip": "127.0.0.1", "target": 8000}],
        }
    }
}

# A made-up laptop Compose file, shaped like the journal's `compose.laptop.yaml` at
# `6ef01aa` with the kit's test identity's names. Only the text rules read it.
MADE_UP_LAPTOP_TEXT = """\
# A made-up laptop file for the Compose-check tests. Publishes no port.
name: kittest-laptop

services:
  key-helper:
    image: kittest-app
    user: "10001:10001"
    environment:
      CF_TEAM_DOMAIN: ${CF_TEAM_DOMAIN:-}
    networks:
      - helper-out
    volumes:
      - cf-keys:/keys
    read_only: true
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true

  app:
    image: kittest-app
    user: "10001:10001"
    environment:
      KIT_RUN_MODE: laptop
    env_file:
      - path: .env
        required: false
    networks:
      - private
    volumes:
      - app-data:/data
      - cf-keys:/keys:ro
    read_only: true
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true

  tunnel:
    image: cloudflare/cloudflared:2026.10.7
    user: "65532:65532"
    # Holds TUNNEL_TOKEN. Only this service reads it.
    env_file:
      - path: .env.tunnel
        required: false
    networks:
      - private
      - tunnel-out
    read_only: true
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true

networks:
  private:
    internal: true
  tunnel-out: {}
  helper-out: {}

volumes:
  app-data:
    name: kittest-laptop-data
  cf-keys:
    name: kittest-laptop-cf-keys
"""

# A made-up development file: it never names the tunnel secret or its file.
MADE_UP_DEV_TEXT = """\
name: kittest-dev

services:
  app:
    image: kittest-app
    environment:
      KIT_RUN_MODE: development
      KIT_DB_PATH: /data/dev-kittest.sqlite3
    ports:
      - "127.0.0.1:8000:8000"
"""


def changed(service, **changes):
    """Copy the safe sample, changing one service's settings only."""
    config = copy.deepcopy(SAFE_LAPTOP)
    config["services"][service].update(changes)
    return config


class LaptopRuleTests(SimpleTestCase):
    def assert_refused(self, config, words):
        problems = check_laptop(config)
        self.assertTrue(any(words in problem for problem in problems), problems)
        self.assertNotIn(MADE_UP_TOKEN, " ".join(problems))

    def test_the_safe_three_service_set_up_passes(self):
        self.assertEqual(check_laptop(SAFE_LAPTOP), [])

    def test_no_service_may_publish_a_port(self):
        for service in ("app", "tunnel", "key-helper"):
            with self.subTest(service=service):
                config = changed(service, ports=[{"target": 8000, "published": "8000"}])
                self.assert_refused(config, f"{service}: publishes a port")

    def test_the_app_must_fix_laptop_mode(self):
        self.assert_refused(changed("app", environment={}), "laptop mode")

    def test_private_must_be_internal(self):
        config = copy.deepcopy(SAFE_LAPTOP)
        config["networks"]["private"]["internal"] = False
        self.assert_refused(config, "must be internal")

    def test_the_app_joins_no_other_network(self):
        networks = {"private": None, "tunnel-out": None}
        self.assert_refused(changed("app", networks=networks), "app: must join only")

    def test_the_helper_never_joins_private(self):
        networks = {"helper-out": None, "private": None}
        self.assert_refused(changed("key-helper", networks=networks), "key-helper: must join")

    def test_the_helper_never_mounts_the_database(self):
        volumes = SAFE_LAPTOP["services"]["key-helper"]["volumes"] + [
            {"type": "volume", "source": "app-data", "target": "/data"}
        ]
        self.assert_refused(changed("key-helper", volumes=volumes), "only the 'cf-keys'")

    def test_the_tunnel_joins_only_private_and_tunnel_out(self):
        self.assert_refused(changed("tunnel", networks={"private": None}), "tunnel: must join")
        networks = {"private": None, "tunnel-out": None, "helper-out": None}
        self.assert_refused(changed("tunnel", networks=networks), "tunnel: must join")

    def test_only_the_tunnel_reads_the_tunnel_secrets_file(self):
        for service in ("app", "key-helper"):
            with self.subTest(service=service):
                env_files = [{"path": "/home/made-up/kittest/.env.tunnel", "required": False}]
                self.assert_refused(changed(service, env_file=env_files), ".env.tunnel")

    def test_only_the_tunnel_receives_the_tunnel_secret(self):
        environment = {RUN_MODE: "laptop", "TUNNEL_TOKEN": MADE_UP_TOKEN}
        self.assert_refused(changed("app", environment=environment), "tunnel secret")

    def test_the_app_reads_the_keys_read_only(self):
        volumes = [
            {"type": "volume", "source": "app-data", "target": "/data"},
            {"type": "volume", "source": "cf-keys", "target": "/keys", "read_only": False},
        ]
        self.assert_refused(changed("app", volumes=volumes), "writable")

    def test_the_helper_gets_no_secrets_file_or_extra_settings(self):
        env_files = [{"path": "/home/made-up/kittest/.env", "required": False}]
        self.assert_refused(changed("key-helper", env_file=env_files), "secrets file")
        environment = {"CF_TEAM_DOMAIN": "made-up", "DJANGO_SECRET_KEY": "made-up"}
        self.assert_refused(changed("key-helper", environment=environment), "beyond")

    def test_an_unknown_service_is_refused(self):
        config = copy.deepcopy(SAFE_LAPTOP)
        config["services"]["made-up-extra"] = {"networks": {"private": None}}
        self.assert_refused(config, "known services")

    def test_host_networking_or_privileged_is_refused_for_any_service(self):
        self.assert_refused(changed("tunnel", network_mode="host"), "network mode")
        self.assert_refused(changed("key-helper", privileged=True), "privileged")

    def test_the_tunnel_without_its_secret_means_the_secrets_files_are_missing(self):
        """Docker leaves out a missing .env.tunnel, so the check must notice (R-01)."""
        config = changed("tunnel", environment={}, env_file=[])
        self.assert_refused(config, "tunnel: doesn't get the tunnel secret")
        env_files = [{"path": "/home/made-up/kittest/.env.tunnel", "required": False}]
        self.assertEqual(check_laptop(changed("tunnel", environment={}, env_file=env_files)), [])


class HardeningTests(SimpleTestCase):
    """All three containers: non-root, all privileges dropped, read-only, no new
    privileges (review R-04)."""

    def assert_refused_for_each(self, words, **changes):
        for service in SERVICES:
            with self.subTest(service=service):
                problems = check_laptop(changed(service, **changes))
                self.assertIn(f"{service}: {words}", problems)

    def without(self, setting):
        for service in SERVICES:
            config = copy.deepcopy(SAFE_LAPTOP)
            del config["services"][service][setting]
            yield service, check_laptop(config)

    def test_a_non_root_user_is_required(self):
        for service, problems in self.without("user"):
            with self.subTest(service=service):
                self.assertIn(f"{service}: must set a non-root user", problems)
        for user in ("root", "0", "0:0", "root:kittest", ""):
            with self.subTest(user=user):
                self.assert_refused_for_each("must set a non-root user", user=user)

    def test_all_privileges_must_be_dropped(self):
        for service, problems in self.without("cap_drop"):
            with self.subTest(service=service):
                self.assertIn(f"{service}: must drop all privileges (cap_drop: ALL)", problems)
        self.assert_refused_for_each(
            "must drop all privileges (cap_drop: ALL)", cap_drop=["NET_RAW"]
        )

    def test_the_filesystem_must_be_read_only(self):
        for service, problems in self.without("read_only"):
            with self.subTest(service=service):
                self.assertIn(f"{service}: must have a read-only filesystem", problems)
        self.assert_refused_for_each("must have a read-only filesystem", read_only=False)

    def test_no_new_privileges_is_required(self):
        for service, problems in self.without("security_opt"):
            with self.subTest(service=service):
                self.assertIn(f"{service}: must set no-new-privileges", problems)
        self.assert_refused_for_each(
            "must set no-new-privileges", security_opt=["no-new-privileges:false"]
        )

    def test_other_ways_of_writing_the_settings_are_accepted(self):
        config = changed(
            "app",
            user="kittest",
            cap_drop=["all"],
            security_opt=["no-new-privileges", "label=disable"],
        )
        self.assertEqual(check_laptop(config), [])


def broken(text, after, extra_lines):
    """The made-up file with lines added straight after the first `after` line."""
    lines = text.splitlines()
    index = lines.index(after) + 1
    return "\n".join(lines[:index] + extra_lines + lines[index:])


class TunnelSecretFileTextTests(SimpleTestCase):
    """Read from the Compose file itself, whatever Docker resolves (review R-01)."""

    def assert_refused(self, text, words):
        problems = check_laptop_file_text(text)
        self.assertTrue(any(words in problem for problem in problems), problems)

    def test_the_made_up_file_passes(self):
        self.assertEqual(check_laptop_file_text(MADE_UP_LAPTOP_TEXT), [])

    def test_the_app_reading_the_tunnel_secrets_file_is_caught(self):
        text = broken(
            MADE_UP_LAPTOP_TEXT,
            "        required: false",
            ["      - path: .env.tunnel", "        required: false"],
        )
        self.assert_refused(text, "app mentions .env.tunnel or TUNNEL_TOKEN")

    def test_the_helper_getting_the_tunnel_secret_is_caught(self):
        text = broken(
            MADE_UP_LAPTOP_TEXT,
            "      CF_TEAM_DOMAIN: ${CF_TEAM_DOMAIN:-}",
            ["      TUNNEL_TOKEN: ${TUNNEL_TOKEN:-}"],
        )
        self.assert_refused(text, "key-helper mentions")

    def test_a_shared_part_outside_the_services_is_caught(self):
        text = "x-shared:\n  env_file: .env.tunnel\n" + MADE_UP_LAPTOP_TEXT
        self.assert_refused(text, "a part outside the services mentions")

    def test_comments_naming_the_file_are_not_settings(self):
        text = broken(
            MADE_UP_LAPTOP_TEXT,
            "  app:",
            ["    # The app never reads .env.tunnel or TUNNEL_TOKEN."],
        )
        self.assertEqual(check_laptop_file_text(text), [])

    def test_the_tunnel_must_still_read_its_file(self):
        text = MADE_UP_LAPTOP_TEXT.replace("path: .env.tunnel", "path: .env.other")
        self.assert_refused(text, "the tunnel must read .env.tunnel")

    def test_a_problem_never_shows_the_line_itself(self):
        text = broken(
            MADE_UP_LAPTOP_TEXT,
            f"      {RUN_MODE}: laptop",
            [f"      TUNNEL_TOKEN: {MADE_UP_TOKEN}"],
        )
        problems = check_laptop_file_text(text)
        self.assertTrue(problems)
        self.assertNotIn(MADE_UP_TOKEN, " ".join(problems))


class CommandBothWaysTests(SimpleTestCase):
    """A deliberate break fails the whole command whichever way it shows (R-01)."""

    def run_main(self, laptop, laptop_text):
        outputs = [
            SimpleNamespace(returncode=0, stdout=json.dumps(laptop)),
            SimpleNamespace(returncode=0, stdout=json.dumps(SAFE_DEV)),
        ]
        printed = io.StringIO()

        def file_text(path, *args, **kwargs):
            # The laptop file (and the Dockerfile) get the text under test; the
            # development file gets the made-up development text.
            if path.name == check_compose.DEV_FILE:
                return MADE_UP_DEV_TEXT
            return laptop_text

        module = "appkit.ops.check_compose"
        with (
            patch(f"{module}.subprocess.run", side_effect=outputs),
            patch(f"{module}.Path.read_text", autospec=True, side_effect=file_text),
            contextlib.redirect_stdout(printed),
        ):
            code = check_compose.main()
        return code, printed.getvalue()

    def test_the_safe_set_up_passes(self):
        code, printed = self.run_main(SAFE_LAPTOP, MADE_UP_LAPTOP_TEXT)
        self.assertEqual(code, 0, printed)

    def test_caught_in_the_file_when_docker_leaves_the_secrets_file_out(self):
        text = broken(
            MADE_UP_LAPTOP_TEXT,
            "        required: false",
            ["      - path: .env.tunnel", "        required: false"],
        )
        code, printed = self.run_main(SAFE_LAPTOP, text)
        self.assertEqual(code, 1)
        self.assertIn("app mentions .env.tunnel", printed)

    def test_caught_in_dockers_settings_when_the_file_looks_safe(self):
        environment = {RUN_MODE: "laptop", "TUNNEL_TOKEN": MADE_UP_TOKEN}
        code, printed = self.run_main(changed("app", environment=environment), MADE_UP_LAPTOP_TEXT)
        self.assertEqual(code, 1)
        self.assertIn("app: receives the tunnel secret", printed)
        self.assertNotIn(MADE_UP_TOKEN, printed)

    def test_missing_secrets_files_fail_the_command(self):
        config = changed("tunnel", environment={}, env_file=[])
        code, printed = self.run_main(config, MADE_UP_LAPTOP_TEXT)
        self.assertEqual(code, 1)
        self.assertIn("create .env.tunnel", printed)


class RunModeTextTests(SimpleTestCase):
    def test_the_made_up_laptop_file_fixes_the_run_mode(self):
        self.assertEqual(check_laptop_file_text(MADE_UP_LAPTOP_TEXT), [])

    def test_a_run_mode_from_a_setting_or_written_twice_is_refused(self):
        for text in (
            f"{RUN_MODE}: ${{{RUN_MODE}}}",
            f"{RUN_MODE}: laptop\n{RUN_MODE}: development",
            "nothing here",
        ):
            with self.subTest(text=text):
                self.assertTrue(check_laptop_file_text(text))


class DevDatabaseNameTests(SimpleTestCase):
    def dev(self, **environment):
        return {
            "services": {
                "app": {
                    "environment": {RUN_MODE: "development"} | environment,
                    "networks": {"private": None},
                    "ports": [{"host_ip": "127.0.0.1", "target": 8000}],
                }
            }
        }

    def test_development_needs_its_own_database_file_name(self):
        self.assertEqual(check_dev(self.dev(**{DB_PATH: "/data/dev-kittest.sqlite3"})), [])
        for path in ("/data/kittest.sqlite3", ""):
            with self.subTest(path=path):
                problems = check_dev(self.dev(**{DB_PATH: path}))
                self.assertTrue(any("database file name" in problem for problem in problems))
