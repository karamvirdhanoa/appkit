# appkit

The shared kit for the owner's small private web apps (draft; finished before the first
release).

The kit holds the parts every app needs and none should write again: signing in behind
Cloudflare Access with the app's own password, invites, the passcode lock, the shared
screens, health and start checks, the Cloudflare key helper, the Compose check, the
per-person record base and the two-person test helpers.

- Everything an app receives sits in one folder, `appkit/`. An app takes only a numbered
  release of it, put in place by the update script and guarded by the copy check.
- The rest of this repo is the kit's own test project (`kitproject/`, `kitdemo/`), its
  tests (`tests/`) and its repo checks (`checks/`). None of it ships.
- An app's own names come from its `app-identity.toml`; the one here is made up, for the
  kit's tests only.

Running the kit's checks on the laptop, from this folder:

```
ruff format --check .
ruff check .
coverage run manage.py test tests --exclude-tag browser --noinput
coverage report --fail-under=80
python manage.py makemigrations --check --dry-run
python -m checks.nothing_private
```

There is no licence yet: the code is "all rights reserved".
