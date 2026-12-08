"""The two-person test helpers (contract C7, FR1.5, BR5.1 to BR5.4, BR7.3). For tests only.

- `cloudflare`: a made-up Cloudflare (throwaway signing key, key files, tokens).
  No Django, so the test settings can use it while they load.
- `people`: made-up people signing in through both login layers, the named-page
  list, the not-found sweep and the two-person test base.
- `browser`: the browser test bases.

Importing `people` or `browser` raises an error naming `APPKIT_TESTING` unless the
settings carry `APPKIT_TESTING = True`, which only test settings set; each of their
functions and classes checks again when used. Every app leaves this folder out of its
image, and the start check refuses to start if it is there anyway.

The contract's names (C7) are importable from this package itself, along with the
names U2 used in the journal (BR2.10). They load on first use, so importing
`appkit.testing.cloudflare` from the test settings loads nothing that needs Django.
"""

import importlib

_NAMES = {
    # Contract C7.
    "fake_cloudflare_keys": "cloudflare",
    "cloudflare_token": "cloudflare",
    "make_person": "people",
    "signed_in_client": "people",
    "TwoPersonTestCase": "people",
    "route_sweep": "people",
    "PhoneBrowserTestCase": "browser",
    # U2's names, kept as aliases for this release.
    "new_key_file": "cloudflare",
    "make_token": "cloudflare",
    "write_key_file": "cloudflare",
    "TokenClient": "people",
    "sign_in": "people",
    "named_routes": "people",
    "plain_addresses": "people",
    "TwoPeopleBase": "people",
    "require_testing": "people",
    "BrowserTestCase": "browser",
}

__all__ = sorted(_NAMES)


def __getattr__(name):
    if name not in _NAMES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(f"{__name__}.{_NAMES[name]}")
    return getattr(module, name)
