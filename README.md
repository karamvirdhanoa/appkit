# appkit

The shared kit for the owner's small private web apps (Python and Django). It holds
the parts every app needs and none should write again, so each app only writes what
makes it different.

## What an app gets

Everything an app receives sits in one folder, `appkit/`:

- **Signing in** (`appkit/access/`): Cloudflare Access in front, checked on every
  request, and the app's own password login inside it; invites for the people the
  owner asks in; the passcode lock; the per-person guess limit. Neither login can be
  switched off.
- **Shared screens** (`appkit/web/`): sign-in, set-password, invites, passcode and
  the menu, with the shared style sheet, icons and phone script, in the app's own
  name, colour and letter.
- **Per-person records** (`appkit/records.py`): a base for each person's own records,
  so one person can never see another's.
- **Health and start checks** (`appkit/health/`): a health command that reports the
  database, the Cloudflare key file's age, the kit version and any pending database
  changes; and a start check that refuses to start an app that isn't safe to run.
- **The Cloudflare key helper** (`appkit/keyhelper/`), run in its own container.
- **Operations** (`appkit/ops/`): the Compose check, backup and restore.
- **Release tools** (`appkit/tools/`): the update script and the copy check.
- **Two-person test helpers** (`appkit/testing/`), for each app's own tests that
  prove one person can't read another's data. They are for tests only and never go
  into an app's image.

An app describes itself in its own `app-identity.toml` (name, short name, colour,
letter, setting prefix and so on). The one in this repo is made up, for the kit's own
tests.

## How an app takes a release

An app only ever takes a numbered, published release, never the kit's `main`:

```
python appkit/tools/update_kit.py v0.1.0
```

Run from the app's folder on a short-lived branch, it downloads that release from
GitHub with no key, checks every file against the release's fingerprint, swaps the
folder in one step and records the version in `appkit.lock.json`. It refuses to go
back to an older version or to replace a copy with local edits, and lists any new
database changes so the owner backs up first.

Every app's GitHub checks then run the copy check, which fails if the app's copy
differs from the release it names:

```
python appkit/tools/check_kit_copy.py
```

Nobody edits the copy by hand: a fix goes into the kit and comes back as a new
release. How a release is made, and how a brand-new app takes its first copy, is in
[RELEASING.md](RELEASING.md).

## What else is in this repo

None of this ships to apps:

- `kitproject/` and `kitdemo/`: the kit's own test-only Django project and a small
  example app with one per-person record.
- `tests/`: the kit's tests, including the journal's shared tests lifted unchanged.
- `checks/`: the repo's own checks (nothing-private, the history sweep, the schema
  reference script).
- `.github/workflows/`: `checks.yml` on every pull request, and `release.yml`, which
  attaches the package and fingerprint when a release is published.

## Running the kit's checks on the laptop

From this folder:

```
ruff format --check .
ruff check .
coverage run manage.py test tests --settings=kitproject.test_settings --exclude-tag browser --noinput
coverage report --fail-under=80
python manage.py makemigrations --check --dry-run --settings=kitproject.test_settings
python checks/nothing_private.py .
pip-audit -r requirements.txt
pip-audit -r requirements-dev.txt
```

The browser tests need Playwright's browsers:
`KIT_TEST_BROWSER=chromium python manage.py test tests --settings=kitproject.test_settings --tag browser --noinput`.
The real-Docker backup and restore tests run only with `KIT_DOCKER_TESTS=1`.

## Licence

There is no licence yet. The code is "all rights reserved", even though the repo is
public: you may read it, but not reuse it, until a licence is added.
