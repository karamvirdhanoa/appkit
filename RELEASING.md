# Releasing the kit

A release is a numbered version of the kit's `appkit/` folder that apps can take. Apps
only ever take a published release, never the kit's `main` (BR1.4, BR1.7).

**Who does what.** The agent prepares the release pull request and the notes. The
owner merges, makes the tag and the GitHub release, and presses Publish. Then the
release check on GitHub attaches the files. Nothing on a published release is ever
moved, replaced or deleted: a mistake is fixed by a new release.

## Version numbers

Versions look like `v1.2.3`:

- the **last** number goes up for a fix;
- the **middle** number goes up for something new that needs no change in the apps;
- the **first** number goes up when apps have to change something to take it.

The first release is `v0.1.0`. It becomes `v1.0.0` once the live journal runs on it.

## 1. The pull request that prepares a release

If the release brings new database changes (migrations), the same pull request adds
each new migration file to `tests/reference/released-migrations.json`, with its
SHA-256. To get the checksum:

```
python -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" appkit/access/migrations/0004_example.py
```

From then on, the kit's checks fail if a released migration is edited or removed
(BR5.4). The release check refuses to build a release whose migrations differ from
the list.

The kit's GitHub checks must pass before the owner merges.

## 2. The release notes

After the merge, the agent writes the notes. They must say (BR1.4):

- **What changed**, in plain words.
- **Security fix:** yes or no.
- **Do apps need to change anything:** no, or exactly what.
- **Stored data:** whether it changes, and which migrations (for example
  `access.0004_example`). If it does, apps back up before restarting.
- **Release commit:** the full commit id on `main` that the tag will point at.

Leave the last line to the release check: it adds `Fingerprint SHA-256: ...` itself.

## 3. Before `v0.1.0` only: the sweep, going public, protecting `main`

The repo is private while it is built (BR1.2). Before the first release:

1. The agent runs the whole-history sweep and shows the owner its result:

   ```
   python checks/history_sweep.py
   ```

   It repeats the nothing-private check on every commit, and reads every commit's
   author and committer address. A finding names the commit, never the address. It
   must pass (BR1.8, NFR8.3).
2. The owner turns on **Keep my email addresses private** in their GitHub email
   settings, if it isn't on already, so merges made on GitHub use the no-reply address.
3. The owner makes the repo **public** (Settings, General, Danger Zone, Change
   visibility). Apps need it public to fetch a release with no key.
4. The owner turns on protection for `main` (Settings, Branches): require a pull
   request before merging, and require both check jobs (`checks` and `browser-tests`)
   to pass.

## 4. Publishing

1. The owner creates the tag on the release commit, for example `v0.1.0`, and a
   GitHub release for it with the notes, then presses **Publish release**.
2. The **release check** (`.github/workflows/release.yml`) then runs by itself. It:
   - refuses a tag that isn't a version, and refuses to run twice on one release;
   - builds `appkit-<version>.tar.gz` (the `appkit/` folder only) and
     `appkit-<version>.fingerprint.json` (every file's SHA-256, the release commit,
     the identity schema version, the migrations, and whether stored data changes)
     from the tag, never from `main`;
   - attaches both files, or neither;
   - adds one line at the end of the notes, `Fingerprint SHA-256: <checksum>`;
   - downloads the fingerprint again and checks it against that line.
3. If the release check goes red, the release can't be used: the update script
   refuses it. Don't repair it. Fix the cause, and publish a new version.
4. The agent then checks the release: both files are attached, the notes line
   matches the fingerprint, and the update script takes the release in a throwaway
   folder.

The build can be tried on the laptop at any time without publishing anything:

```
python appkit/tools/build_release.py v0.1.0 --commit HEAD --out ../appkit-build-try --released tests/reference/released-migrations.json
```

## 5. How an app takes a release

From the app's folder, on a short-lived branch:

```
python appkit/tools/update_kit.py v0.1.0
```

It downloads the release from GitHub (no key), checks every file, swaps the folder in
one step and writes `appkit.lock.json`. It lists any new migrations: back up the
database before restarting. Then the app's pull request runs its copy check:

```
python appkit/tools/check_kit_copy.py
```

It fails if the app's copy differs in any way from the release it names (Python's
own cache files aside). Nobody edits the copy by hand.

## 6. Bootstrap: a fresh app with no copy yet

A new app (the template) has no `appkit/` folder to run the update script from, so
it fetches the release first, checks the updater against the fingerprint, and only
then runs it (C4). In Git Bash or a Linux shell, from the app's folder:

```
V=v0.1.0
B=https://github.com/karamvirdhanoa/appkit/releases/download/$V
mkdir .appkit-bootstrap && cd .appkit-bootstrap
curl -fsSL --proto '=https' -O "$B/appkit-$V.fingerprint.json" -O "$B/appkit-$V.tar.gz"
sha256sum "appkit-$V.fingerprint.json"
```

The checksum printed must equal the `Fingerprint SHA-256` line at the end of the
release's notes on GitHub. If it doesn't, stop. Then:

```
tar -xzf "appkit-$V.tar.gz"
python -c "
import hashlib, json, sys
files = json.load(open(sys.argv[1]))['files']
names = ['tools/update_kit.py', 'tools/kitrelease.py', 'tools/check_kit_copy.py']
bad = [n for n in names if hashlib.sha256(open('appkit/' + n, 'rb').read()).hexdigest() != files[n]]
sys.exit('Stop: ' + ', '.join(bad) + ' did not match the fingerprint.' if bad else 0)
" "appkit-$V.fingerprint.json" && echo "The updater matches the fingerprint."
cd ..
python .appkit-bootstrap/appkit/tools/update_kit.py "$V"
```

The update script then downloads the release again and checks every file, as for any
update. Afterwards, delete the `.appkit-bootstrap` folder (it holds only the
downloaded release).
