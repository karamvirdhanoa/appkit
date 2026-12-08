"""The no-port check, using sample settings shaped like Docker's resolved output.

Lifted from the journal's `tests/u1_first_slice/test_check_compose.py` at `6ef01aa`,
with import-only changes: the samples' variable names carry the kit's test identity's
prefix (`KIT_`) where the journal's carried `MOOD_`, since the check reads the prefix
from the identity file. The checks on the journal's own Compose files and Dockerfile
(`RealComposeFileTests`) stay in the journal: the kit has no Compose file of its own
(the template's arrive in U4). The journal's larger Compose-check file
(`tests/u2_secure_access/test_check_compose.py`) is lifted as
`tests/health/test_check_compose_rules.py`.
"""

import contextlib
import copy
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from appkit.ops import check_compose
from appkit.ops.check_compose import check_dev, check_laptop

MADE_UP_SECRET = "made-up-secret-value"
RUN_MODE = "KIT_RUN_MODE"

SAFE_LAPTOP = {
    "services": {
        "app": {
            "environment": {RUN_MODE: "laptop", "DJANGO_SECRET_KEY": MADE_UP_SECRET},
            "networks": {"private": None},
            "volumes": [{"type": "volume", "source": "app-data", "target": "/data"}],
            # The hardening every laptop container needs (Secure Access review R-04).
            "user": "10001:10001",
            "cap_drop": ["ALL"],
            "read_only": True,
            "security_opt": ["no-new-privileges:true"],
        }
    },
    "networks": {"private": {"internal": True}},
    "volumes": {"app-data": {"name": "kittest-laptop-data"}},
}

SAFE_DEV = {
    "services": {
        "app": {
            "environment": {RUN_MODE: "development", "KIT_DB_PATH": "/data/dev-kittest.sqlite3"},
            "networks": {"private": None},
            "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8000"}],
            "volumes": [{"type": "volume", "source": "dev-data", "target": "/data"}],
        }
    },
    "volumes": {"dev-data": {"name": "kittest-dev-data"}},
}


def changed(config, **changes):
    """Copy a safe sample, changing only what the test is checking."""
    result = copy.deepcopy(config)
    result["services"]["app"].update(changes)
    return result


class LaptopCheckTests(SimpleTestCase):
    def assert_refused(self, config, words):
        self.assertTrue(any(words in problem for problem in check_laptop(config)))

    def test_safe_settings_pass(self):
        self.assertEqual(check_laptop(SAFE_LAPTOP), [])

    def test_a_published_port_fails(self):
        self.assert_refused(changed(SAFE_LAPTOP, ports=[{"target": 8000}]), "publishes a port")

    def test_a_loopback_port_also_fails_on_the_laptop(self):
        port = {"host_ip": "127.0.0.1", "target": 8000}
        self.assert_refused(changed(SAFE_LAPTOP, ports=[port]), "publishes a port")

    def test_a_missing_or_wrong_run_mode_fails(self):
        for environment in ({}, None, {RUN_MODE: "development"}, {"MOOD_RUN_MODE": "laptop"}):
            with self.subTest(environment=environment):
                config = changed(SAFE_LAPTOP, environment=environment)
                self.assert_refused(config, "laptop mode")

    def test_host_networking_fails(self):
        self.assert_refused(changed(SAFE_LAPTOP, network_mode="host"), "network mode")

    def test_another_network_fails(self):
        config = changed(SAFE_LAPTOP, networks={"private": None, "public": None})
        self.assert_refused(config, "only the 'private' network")

    def test_privileged_fails(self):
        self.assert_refused(changed(SAFE_LAPTOP, privileged=True), "privileged")

    def test_a_bind_mounted_database_fails(self):
        volumes = [{"type": "bind", "source": "./data", "target": "/data"}]
        self.assert_refused(changed(SAFE_LAPTOP, volumes=volumes), "bind mount")

    def test_no_services_fails(self):
        self.assertEqual(check_laptop({}), ["laptop: no services found"])


class DevCheckTests(SimpleTestCase):
    def assert_refused(self, config, words, laptop=None):
        self.assertTrue(any(words in problem for problem in check_dev(config, laptop)))

    def test_safe_settings_pass(self):
        self.assertEqual(check_dev(SAFE_DEV, SAFE_LAPTOP), [])

    def test_a_door_open_beyond_this_computer_fails(self):
        for host_ip in ("0.0.0.0", "", "192.168.1.20"):  # noqa: S104
            with self.subTest(host_ip=host_ip):
                ports = [{"host_ip": host_ip, "target": 8000}]
                self.assert_refused(changed(SAFE_DEV, ports=ports), "own address")

    def test_a_port_with_no_address_fails(self):
        self.assert_refused(changed(SAFE_DEV, ports=[{"target": 8000}]), "own address")

    def test_another_published_port_fails(self):
        ports = [{"host_ip": "127.0.0.1", "target": 5432}]
        self.assert_refused(changed(SAFE_DEV, ports=ports), "other than the test door")

    def test_laptop_mode_fails(self):
        config = changed(SAFE_DEV, environment={RUN_MODE: "laptop"})
        self.assert_refused(config, "development mode")

    def test_sharing_the_laptops_volume_fails(self):
        shared = copy.deepcopy(SAFE_DEV)
        shared["volumes"]["dev-data"]["name"] = "kittest-laptop-data"
        self.assert_refused(shared, "shares a volume", laptop=SAFE_LAPTOP)

    def test_no_services_fails(self):
        self.assertEqual(check_dev({}), ["development: no services found"])


class CommandTests(SimpleTestCase):
    def run_main(self, laptop=SAFE_LAPTOP, dev=SAFE_DEV):
        outputs = [
            SimpleNamespace(returncode=0, stdout=json.dumps(laptop)),
            SimpleNamespace(returncode=0, stdout=json.dumps(dev)),
        ]
        printed = io.StringIO()
        # The kit has no Compose files or Dockerfile of its own (the template's arrive
        # in U4), so the text checks are handed empty made-up texts and stand aside;
        # these tests are about the command's exit codes and what it prints.
        module = "appkit.ops.check_compose"
        with (
            patch(f"{module}.subprocess.run", side_effect=outputs),
            patch(f"{module}.Path.read_text", return_value=""),
            patch(f"{module}.check_laptop_file_text", return_value=[]),
            patch(f"{module}.check_dev_file_text", return_value=[]),
            patch(f"{module}.check_test_only_settings", return_value=[]),
            contextlib.redirect_stdout(printed),
        ):
            code = check_compose.main()
        return code, printed.getvalue()

    def test_safe_files_exit_cleanly(self):
        code, printed = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("No problems", printed)

    def test_a_problem_exits_with_failure_and_never_prints_a_secret(self):
        code, printed = self.run_main(laptop=changed(SAFE_LAPTOP, ports=[{"target": 8000}]))
        self.assertEqual(code, 1)
        self.assertIn("publishes a port", printed)
        self.assertNotIn(MADE_UP_SECRET, printed)

    def test_docker_failing_counts_as_a_failure(self):
        failed = SimpleNamespace(returncode=1, stdout="")
        printed = io.StringIO()
        with patch("appkit.ops.check_compose.subprocess.run", return_value=failed):
            with contextlib.redirect_stdout(printed):
                self.assertEqual(check_compose.main(), 1)
        self.assertIn("Docker couldn't read", printed.getvalue())

    def test_docker_not_being_installed_counts_as_a_failure(self):
        printed = io.StringIO()
        with patch("appkit.ops.check_compose.subprocess.run", side_effect=FileNotFoundError):
            with contextlib.redirect_stdout(printed):
                self.assertEqual(check_compose.main(), 1)
