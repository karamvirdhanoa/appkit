"""The development setup behind its own Cloudflare Access application (US7.1, US7.2;
infrastructure-specification.md; security-design.md "Development mode behind a real
tunnel"). Made-up settings, addresses and emails only.

Lifted from the journal's `tests/mt1_first_slice/test_dev_setup.py` at `6ef01aa`.
Written again for the kit: the settings file is `kitproject/settings.py` with the kit's
`KIT_` names, the Compose check is `appkit/ops/check_compose.py`, and the samples use
the kit's `kittest` names. Kept in the journal: the check of its own `compose.dev.yaml`
(the kit has no Compose files until U4) and the `seed_dev` command tests (the made-up
seed data is the journal's own entries).
"""

import copy

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from appkit.ops.check_compose import check_dev, check_dev_file_text
from tests.core.test_run_settings import (
    LAPTOP_CLOUDFLARE,
    PREFIX,
    SITE_ADDRESS,
    development_settings,
    laptop_settings,
)

DEV_ADDRESS = "https://made-up-dev.example.invalid"
OWNER_EMAIL = "made-up-owner@example.invalid"

SAFE_DEV = {
    "services": {
        "key-helper": {
            "environment": {"CF_TEAM_DOMAIN": "made-up-team.cloudflareaccess.com"},
            "networks": {"private": None},
            "user": "10001:10001",
            "volumes": [{"type": "volume", "source": "dev-cf-keys", "target": "/keys"}],
        },
        "app": {
            "environment": {
                f"{PREFIX}RUN_MODE": "development",
                f"{PREFIX}DB_PATH": "/data/dev-kittest.sqlite3",
            },
            "networks": {"private": None},
            "user": "10001:10001",
            "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8000"}],
            "volumes": [
                {"type": "volume", "source": "dev-data", "target": "/data"},
                {"type": "volume", "source": "dev-cf-keys", "target": "/keys", "read_only": True},
            ],
        },
    },
    "volumes": {
        "dev-data": {"name": "kittest-dev-data"},
        "dev-cf-keys": {"name": "kittest-dev-cf-keys"},
    },
}


def changed(service, **changes):
    config = copy.deepcopy(SAFE_DEV)
    config["services"][service].update(changes)
    return config


class DevelopmentSettingsTests(SimpleTestCase):
    def test_each_cloudflare_setting_is_required_in_development_too(self):
        for name in LAPTOP_CLOUDFLARE:
            with self.subTest(name=name):
                with self.assertRaisesMessage(ImproperlyConfigured, name):
                    development_settings(**{name: ""})

    def test_the_development_address_is_allowed_beside_this_computer(self):
        loaded = development_settings(**{f"{PREFIX}DEV_SITE_ADDRESS": DEV_ADDRESS})
        self.assertEqual(
            loaded.ALLOWED_HOSTS, ["127.0.0.1", "localhost", "made-up-dev.example.invalid"]
        )
        self.assertIn(DEV_ADDRESS, loaded.CSRF_TRUSTED_ORIGINS)
        self.assertIs(loaded.SESSION_COOKIE_SECURE, False)

    def test_a_development_address_without_https_is_refused_without_quoting_it(self):
        made_up = "http://made-up-dev.example.invalid"
        with self.assertRaises(ImproperlyConfigured) as caught:
            development_settings(**{f"{PREFIX}DEV_SITE_ADDRESS": made_up})
        self.assertIn(f"{PREFIX}DEV_SITE_ADDRESS", str(caught.exception))
        self.assertNotIn(made_up, str(caught.exception))

    def test_the_laptops_settings_are_still_refused_in_development(self):
        with self.assertRaisesMessage(ImproperlyConfigured, f"{PREFIX}SITE_ADDRESS"):
            development_settings(**{f"{PREFIX}SITE_ADDRESS": SITE_ADDRESS})
        with self.assertRaisesMessage(ImproperlyConfigured, f"{PREFIX}DB_PATH"):
            development_settings(**{f"{PREFIX}DB_PATH": "/data/kittest.sqlite3"})

    def test_the_laptop_never_reads_the_development_settings(self):
        loaded = laptop_settings(
            **{f"{PREFIX}DEV_SITE_ADDRESS": DEV_ADDRESS, f"{PREFIX}DEV_OWNER_EMAIL": OWNER_EMAIL}
        )
        self.assertEqual(loaded.ALLOWED_HOSTS, ["kittest.example.invalid"])
        self.assertEqual(loaded.DEV_OWNER_EMAIL, "")

    def test_the_development_owner_email_is_lower_cased(self):
        loaded = development_settings(
            **{f"{PREFIX}DEV_OWNER_EMAIL": " Made-Up-Owner@Example.INVALID "}
        )
        self.assertEqual(loaded.DEV_OWNER_EMAIL, OWNER_EMAIL)


class DevelopmentComposeCheckTests(SimpleTestCase):
    def test_the_key_helper_on_its_own_rules_is_accepted(self):
        self.assertEqual(check_dev(SAFE_DEV), [])

    def test_a_key_helper_breaking_its_rules_is_refused(self):
        cases = {
            "run mode": {"environment": {f"{PREFIX}RUN_MODE": "development"}},
            "database": {"environment": {f"{PREFIX}DB_PATH": "/data/dev-kittest.sqlite3"}},
            "port": {"ports": [{"host_ip": "127.0.0.1", "target": 8000}]},
            "root": {"user": "0:0"},
            "no user": {"user": None},
            "secrets file": {"env_file": [{"path": ".env"}]},
            "other volume": {"volumes": [{"type": "volume", "source": "dev-data"}]},
        }
        for case, change in cases.items():
            with self.subTest(case=case):
                self.assertTrue(check_dev(changed("key-helper", **change)))

    def test_the_app_still_reads_the_keys_read_only(self):
        volumes = copy.deepcopy(SAFE_DEV["services"]["app"]["volumes"])
        volumes[1]["read_only"] = False
        self.assertTrue(check_dev(changed("app", volumes=volumes)))

    def test_any_other_development_service_still_fails(self):
        config = copy.deepcopy(SAFE_DEV)
        config["services"]["tunnel"] = {"networks": {"private": None, "tunnel-out": None}}
        self.assertTrue(check_dev(config))

    def test_the_tunnel_secret_is_refused_in_development(self):
        app = changed(
            "app",
            environment=SAFE_DEV["services"]["app"]["environment"]
            | {"TUNNEL_TOKEN": "made-up-secret"},
        )
        self.assertTrue(check_dev(app))
        self.assertTrue(check_dev_file_text("    env_file:\n      - path: .env.tunnel\n"))
        self.assertTrue(check_dev_file_text("      TUNNEL_TOKEN: made-up\n"))
