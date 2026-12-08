"""Made-up people for the tests: a client arriving through Cloudflare Access, signing
in through both login layers, the app's named pages, the not-found sweep and the
two-person test base (contract C7, FR1.5, BR5.1, BR5.3, BR5.4, BR7.3).

Importing this module outside a test run raises an error naming `APPKIT_TESTING`, and
every class and function here checks it again when used (called, or a test class set
up). Only test settings set it True.

Nothing here knows an app's records. An app's tests fill in the two-person base's
hooks: `make_people()` returns its two made-up people, and `rows_of(person)`
returns that person's stored rows.
"""

import secrets
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.http.request import HttpHeaders
from django.test import Client, TestCase
from django.urls import URLResolver, get_resolver, reverse
from django.utils import timezone

from appkit.testing.cloudflare import MADE_UP_EMAIL, TOKEN_HEADER, make_token

TESTING_SETTING = "APPKIT_TESTING"
NOT_FOUND = 404


def require_testing():
    """Refuse unless this is a test run (`settings.APPKIT_TESTING` is True)."""
    if getattr(settings, TESTING_SETTING, False) is not True:
        raise ImproperlyConfigured(
            f"The test helpers work only in a test run, with {TESTING_SETTING} = True."
        )


# Refused at import outside a test run (BR7.3).
require_testing()


class TokenClient(Client):
    """A test client arriving through Cloudflare Access, with a valid made-up token.

    The token names `email` (default: the made-up person's email), which is who
    the app takes this device to be. `force_login` signs the client in as an
    account and, as Cloudflare would for that person, switches the token to that
    account's made-up email, so the session and the note agree.
    """

    def __init__(self, *args, token=None, email=None, headers=None, **kwargs):
        require_testing()
        token_header = {TOKEN_HEADER: token or make_token(email=email or MADE_UP_EMAIL)}
        super().__init__(*args, headers=token_header | (headers or {}), **kwargs)

    def use_email(self, email):
        """From now on, arrive as `email`, through a fresh made-up note."""
        self.defaults.update(HttpHeaders.to_wsgi_names({TOKEN_HEADER: make_token(email=email)}))

    def force_login(self, user, backend=None):
        if getattr(user, "email", ""):
            self.use_email(user.email)
        return super().force_login(user, backend)


@dataclass(frozen=True)
class Person:
    """A made-up person: their account, and what signing in needs."""

    name: str
    email: str
    password: str
    account: object
    words: tuple = ()


def make_person(email, password, owner=False, name=None, words=()):
    """Contract C7: a made-up account with this email and password (the owner mark only
    when `owner`). Returns a `Person`; its `name` is the email's first part unless given."""
    require_testing()
    now = timezone.now()
    account = get_user_model()(
        internal_name="owner" if owner else f"person-{secrets.token_hex(8)}",
        email=email.strip().lower(),
        is_owner=owner,
        password_changed_at=now,
    )
    account.set_password(password)
    account.save()
    short_name = name or email.split("@", 1)[0].replace("-", "_").replace(".", "_")
    return Person(short_name, account.email, password, account, tuple(words))


def sign_in(person, device=None):
    """A device arriving through Cloudflare with the person's made-up note, then
    signing in on the sign-in page with their password, as a person does. Needs
    only `person.email`, `person.password` and `person.name`."""
    require_testing()
    device = device or TokenClient(email=person.email)
    page = device.get("/sign-in")
    if page.status_code != 200 or person.email not in page.content.decode():
        raise AssertionError(f"the sign-in page didn't name {person.name}")
    signed_in = device.post("/sign-in", {"password": person.password})
    if signed_in.status_code != 302 or signed_in["Location"] != "/":
        raise AssertionError(f"{person.name} wasn't signed in")
    return device


def signed_in_client(person):
    """Contract C7: a test client signed in as `person` through both layers."""
    return sign_in(person)


def named_routes():
    """Every named address of the app as (name, pattern, takes parameters), from
    Django's own URL list, so a page added later is walked too."""
    require_testing()
    found = []

    def walk(patterns, prefix=""):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns, prefix + str(pattern.pattern))
            elif pattern.name:
                route = prefix + str(pattern.pattern)
                found.append((pattern.name, route, bool(pattern.pattern.converters)))

    walk(get_resolver().url_patterns)
    return found


def plain_addresses():
    """(name, address) for every named page that takes no parameter."""
    return [(name, reverse(name)) for name, _, takes in named_routes() if not takes]


def route_sweep(client, routes):
    """Contract C7: visit each address in `routes` with `client`, signed in as the wrong
    person, and expect "not found" from every one. Raises AssertionError naming each
    address that answered anything else; returns the number of addresses visited."""
    require_testing()
    wrong = []
    for address in routes:
        status = client.get(address).status_code
        if status != NOT_FOUND:
            wrong.append(f"{address} answered {status}")
    if wrong:
        raise AssertionError("not 'not found': " + "; ".join(wrong))
    return len(routes)


class TwoPeopleBase:
    """Two made-up people, each signed in on their own device, and each person's
    rows kept from before the test, for `assert_unchanged`.

    An app's test fills in the hooks `make_people()` and `rows_of(person)`. Each
    person needs `name` (a short word, used for `<name>_device`), `email`,
    `password` and `words` (made-up words only they used).
    """

    @classmethod
    def setUpClass(cls):
        require_testing()
        super().setUpClass()

    # The app's hooks --------------------------------------------------------

    def make_people(self):
        """Return the app's two made-up people."""
        raise NotImplementedError("the app's test fills in make_people()")

    def rows_of(self, person):
        """Return every stored row that is this person's, as plain values."""
        raise NotImplementedError("the app's test fills in rows_of(person)")

    # The base ---------------------------------------------------------------

    @property
    def people(self):
        return self._people

    def set_up_people(self):
        """Make the two people through the hook and keep them."""
        require_testing()
        self._people = tuple(self.make_people())
        if len(self._people) != 2:
            raise AssertionError("make_people() must return two people")
        return self._people

    def sign_in_both(self):
        require_testing()
        self.devices = {}
        for person in self.people:
            self.devices[person.name] = sign_in(person)
            setattr(self, f"{person.name}_device", self.devices[person.name])
        self.before = {person.name: self.rows_of(person) for person in self.people}

    def device_of(self, person):
        return self.devices[person.name]

    def pairs(self):
        """(viewer, other) both ways: the first and the second, then the reverse."""
        first, second = self.people
        return ((first, second), (second, first))

    def keep(self, person):
        """Take `person`'s rows now, as the new "before" for `assert_unchanged`; for
        a test that changes their rows on purpose first."""
        self.before[person.name] = self.rows_of(person)

    def assert_unchanged(self, person):
        self.assertEqual(self.rows_of(person), self.before[person.name])

    def assert_none_of_their_words(self, text, other):
        for word in other.words:
            self.assertNotIn(word, text)


PERSON_A_EMAIL = "alex@example.com"
PERSON_B_EMAIL = "sam@example.com"
MADE_UP_PASSWORD = "made-up correct horse 4821"


class TwoPersonTestCase(TwoPeopleBase, TestCase):
    """Contract C7: a test case with `person_a` and `person_b` already made and signed
    in, each on their own device (`person_a_device`, `person_b_device`). An app's test
    fills in `rows_of(person)`, and may override `make_people()`."""

    def make_people(self):
        return (
            make_person(PERSON_A_EMAIL, MADE_UP_PASSWORD, name="person_a", words=("alpaca",)),
            make_person(PERSON_B_EMAIL, MADE_UP_PASSWORD, name="person_b", words=("bison",)),
        )

    def setUp(self):
        super().setUp()
        self.person_a, self.person_b = self.set_up_people()
        self.sign_in_both()
