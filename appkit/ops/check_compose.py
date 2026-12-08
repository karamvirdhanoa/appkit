"""Fails if a Compose file could expose the app or its secrets.

Rules: BR4.2, BR5.4, BR5.8, BR6.2 to BR6.4, NFR1.1, NFR1.2, NFR1.7, NFR1.8, NFR4.3,
and review findings R-04 (first slice), R-03 (Secure Access's Docker set-up),
and R-01 and R-04 (Secure Access's code review).

It reads Docker's resolved settings, so anything Compose merges in is checked
too. Because Docker may leave out a secrets file that isn't there, it also reads
the laptop file itself for the tunnel secret, and on GitHub it runs with
throwaway secrets files holding made-up values. Resolved settings can hold
secrets, so this prints only what's wrong, never a setting's value or a line.

Every laptop container must run as a non-root user, drop all privileges, have a
read-only filesystem and set no-new-privileges.

The laptop runs three services, each with its own rules:
- app: joins only `private`, fixes laptop mode, reads the keys read-only.
- tunnel: joins `private` and `tunnel-out`, and is the only one with the tunnel secret.
- key-helper: joins only `helper-out`, writes the keys, and gets nothing else.

Development runs an app and a key helper, both only on `private`, with no
tunnel secret; only the app has the test door on 127.0.0.1, and the helper must
name a non-root user.

Names come from the app's identity file, `app-identity.toml` (FR9.2, BR6.1): the
run-mode and database-path variables carry its `env_prefix`, the laptop's database
file is its `database_file`, and the Compose project, every built image and every
volume name must start with its `short_name` (outside images, such as Cloudflare's,
are exempt by a fixed list). A missing or wrong identity file fails the check
closed, with exit code 2.

Run it from the app's folder: python appkit/ops/check_compose.py
"""

import json
import subprocess
import sys
from pathlib import Path

# Run as `python appkit/ops/check_compose.py`, Python puts only appkit/ops/ on its
# path: add the folder that holds `appkit/`, so the identity reader (which loads no
# Django) can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from appkit.core.identity import FILE_NAME, REPO_ROOT, IdentityError, load_identity  # noqa: E402
from appkit.core.identity import identity as repo_identity  # noqa: E402

# The app's identity file, read afresh on each run of the check.
IDENTITY_FILE = REPO_ROOT / FILE_NAME

LAPTOP_FILE = "compose.laptop.yaml"
DEV_FILE = "compose.dev.yaml"
PRIVATE_NETWORK = "private"
TUNNEL_OUT_NETWORK = "tunnel-out"
HELPER_OUT_NETWORK = "helper-out"
KEYS_VOLUME = "cf-keys"
DEV_KEYS_VOLUME = "dev-cf-keys"
TUNNEL_SECRETS_FILE = ".env.tunnel"
TUNNEL_SECRET = "TUNNEL_TOKEN"  # noqa: S105 - the setting's name, not its value
HELPER_SETTINGS = {"CF_TEAM_DOMAIN"}
NO_NEW_PRIVILEGES = {"no-new-privileges", "no-new-privileges:true", "no-new-privileges=true"}
# Images the app doesn't build, exempt from the short-name rule.
OUTSIDE_IMAGES = frozenset({"cloudflare/cloudflared"})
TEST_DOOR_ADDRESS = "127.0.0.1"
TEST_DOOR_PORT = 8000
DOCKERFILE = "Dockerfile"
ASYNC_UNSAFE = "DJANGO_ALLOW_ASYNC_UNSAFE"

APP = "app"
TUNNEL = "tunnel"
HELPER = "key-helper"


def _services(config):
    return config.get("services") or {}


def _networks(service):
    return set(service.get("networks") or {})


def _environment(service):
    return service.get("environment") or {}


def _app(identity):
    """The identity given, or the repo's own."""
    return identity or repo_identity()


def _run_mode(service, app):
    return _environment(service).get(f"{app.env_prefix}RUN_MODE")


def _image_name(image):
    """An image reference without its tag or digest."""
    name = str(image).split("@", 1)[0]
    last_part = name.rsplit("/", 1)[-1]
    if ":" in last_part:
        name = name[: len(name) - len(last_part)] + last_part.split(":", 1)[0]
    return name


def _name_problems(label, config, app):
    """The Compose project, every image it uses (but the outside ones) and every
    volume's name start with the app's short name, so two apps on one laptop can
    never share one (BR6.1). Service and volume keys are not names Docker uses."""
    prefix = app.short_name
    problems = []
    project = config.get("name")
    if project is not None and not str(project).startswith(prefix):
        problems.append(f"{label}: the project name must start with '{prefix}'")
    for name, service in _services(config).items():
        image = service.get("image")
        if image is None or _image_name(image) in OUTSIDE_IMAGES:
            continue
        if not str(image).startswith(prefix):
            problems.append(f"{name}: its image name must start with '{prefix}'")
    for key, volume in (config.get("volumes") or {}).items():
        volume_name = (volume or {}).get("name")
        if volume_name is not None and not str(volume_name).startswith(prefix):
            problems.append(f"{label}: volume '{key}' must have a name starting with '{prefix}'")
    return problems


def _env_files(service):
    """The secrets files a service reads, whichever way Compose writes them."""
    entries = service.get("env_file") or []
    if isinstance(entries, str | dict):
        entries = [entries]
    paths = []
    for entry in entries:
        path = entry.get("path", "") if isinstance(entry, dict) else str(entry)
        paths.append(Path(path).name)
    return paths


def _named_volumes(service):
    """Each named volume the service mounts, with whether it's read-only."""
    return {
        volume.get("source", ""): bool(volume.get("read_only"))
        for volume in service.get("volumes") or []
        if volume.get("type") != "bind"
    }


def _basic_problems(name, service):
    problems = []
    if service.get("ports"):
        problems.append(f"{name}: publishes a port")
    if service.get("network_mode"):
        problems.append(f"{name}: sets a network mode, such as host networking")
    if service.get("privileged"):
        problems.append(f"{name}: runs privileged")
    if any(volume.get("type") == "bind" for volume in service.get("volumes") or []):
        problems.append(f"{name}: uses a bind mount; data needs its own named volume")
    return problems


def _is_root(user):
    """True for a missing user or root, by name or number, with or without a group."""
    who = str(user or "").strip().split(":", 1)[0]
    return who in {"", "root", "0"}


def _hardening_problems(name, service):
    """Every laptop container is non-root, drops every privilege, has a read-only
    filesystem and can't gain new privileges (CLAUDE.md, NFR1.7, review R-04)."""
    problems = []
    if _is_root(service.get("user")):
        problems.append(f"{name}: must set a non-root user")
    cap_drop = [str(cap).upper() for cap in service.get("cap_drop") or []]
    if "ALL" not in cap_drop:
        problems.append(f"{name}: must drop all privileges (cap_drop: ALL)")
    if service.get("read_only") is not True:
        problems.append(f"{name}: must have a read-only filesystem")
    options = {str(option).replace(" ", "") for option in service.get("security_opt") or []}
    if not options & NO_NEW_PRIVILEGES:
        problems.append(f"{name}: must set no-new-privileges")
    return problems


def _tunnel_secret_problems(name, service):
    problems = []
    if TUNNEL_SECRETS_FILE in _env_files(service):
        problems.append(f"{name}: reads {TUNNEL_SECRETS_FILE}; only the tunnel may")
    if TUNNEL_SECRET in _environment(service):
        problems.append(f"{name}: receives the tunnel secret; only the tunnel may")
    return problems


def _tunnel_gets_its_secret(service):
    """Seen in the resolved settings only when .env.tunnel exists, so this proves
    the check ran with the secrets files in place (review R-01)."""
    return TUNNEL_SECRETS_FILE in _env_files(service) or TUNNEL_SECRET in _environment(service)


def _app_problems(service, app):
    problems = []
    if _run_mode(service, app) != "laptop":
        problems.append(f"{APP}: doesn't set laptop mode")
    if _networks(service) != {PRIVATE_NETWORK}:
        problems.append(f"{APP}: must join only the '{PRIVATE_NETWORK}' network")
    volumes = _named_volumes(service)
    if KEYS_VOLUME in volumes and not volumes[KEYS_VOLUME]:
        problems.append(f"{APP}: mounts '{KEYS_VOLUME}' writable; it must be read-only")
    return problems


def _tunnel_problems(service, app):
    problems = []
    if _networks(service) != {PRIVATE_NETWORK, TUNNEL_OUT_NETWORK}:
        problems.append(f"{TUNNEL}: must join only '{PRIVATE_NETWORK}' and '{TUNNEL_OUT_NETWORK}'")
    if _named_volumes(service):
        problems.append(f"{TUNNEL}: mounts a volume; it needs none")
    return problems


def _helper_problems(service, app):
    problems = []
    if _networks(service) != {HELPER_OUT_NETWORK}:
        problems.append(f"{HELPER}: must join only the '{HELPER_OUT_NETWORK}' network")
    volumes = _named_volumes(service)
    if set(volumes) != {KEYS_VOLUME}:
        problems.append(f"{HELPER}: must mount only the '{KEYS_VOLUME}' volume")
    if _env_files(service):
        problems.append(f"{HELPER}: reads a secrets file; it must get none")
    if set(_environment(service)) - HELPER_SETTINGS:
        problems.append(f"{HELPER}: gets settings beyond the Cloudflare team address")
    return problems


SERVICE_RULES = {APP: _app_problems, TUNNEL: _tunnel_problems, HELPER: _helper_problems}


def _private_is_internal(config):
    private = (config.get("networks") or {}).get(PRIVATE_NETWORK) or {}
    return private.get("internal") is True


def check_laptop(config, identity=None):
    """Return what's wrong with the laptop's resolved settings. Empty means safe.
    Names come from `identity`, by default the repo's own identity file."""
    app = _app(identity)
    services = _services(config)
    if not services:
        return ["laptop: no services found"]
    if APP not in services:
        return ["laptop: no app service found"]

    problems = _name_problems("laptop", config, app)
    for name, service in services.items():
        rules = SERVICE_RULES.get(name)
        if rules is None:
            problems.append(f"{name}: isn't one of the laptop's known services")
            continue
        problems.extend(_basic_problems(name, service))
        problems.extend(_hardening_problems(name, service))
        problems.extend(rules(service, app))
        if name != TUNNEL:
            problems.extend(_tunnel_secret_problems(name, service))
        elif not _tunnel_gets_its_secret(service):
            problems.append(
                f"{TUNNEL}: doesn't get the tunnel secret; create {TUNNEL_SECRETS_FILE} "
                "(made-up values on GitHub) before running this check"
            )
    if not _private_is_internal(config):
        problems.append(f"laptop: the '{PRIVATE_NETWORK}' network must be internal")
    return problems


def _without_comment(line):
    if line.lstrip().startswith("#"):
        return ""
    return line.split(" #", 1)[0].rstrip()


def _setting_lines_by_service(text):
    """Each setting line of the file, comments removed, with the service it sits
    under. Lines outside `services:` (or under a flow-style one) get None."""
    in_services = False
    service_indent = None
    service = None
    for raw_line in text.splitlines():
        line = _without_comment(raw_line)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            in_services = line.strip() == "services:"
            service_indent = None
            service = None
        elif in_services:
            if service_indent is None:
                service_indent = indent
            if indent == service_indent:
                service = line.strip().split(":", 1)[0].strip("'\" ")
        yield service, line


def _tunnel_secret_text_problems(text):
    """Read from the file itself, so it works even when Docker's resolved settings
    leave out a secrets file that isn't there (review R-01). Never prints a line."""
    problems = []
    tunnel_reads_its_file = False
    for service, line in _setting_lines_by_service(text):
        if TUNNEL_SECRETS_FILE not in line and TUNNEL_SECRET not in line:
            continue
        if service == TUNNEL:
            tunnel_reads_its_file = tunnel_reads_its_file or TUNNEL_SECRETS_FILE in line
            continue
        where = service or "a part outside the services"
        problem = (
            f"laptop file: {where} mentions {TUNNEL_SECRETS_FILE} or {TUNNEL_SECRET}; "
            "only the tunnel may"
        )
        if problem not in problems:
            problems.append(problem)
    if not tunnel_reads_its_file:
        problems.append(f"laptop file: the tunnel must read {TUNNEL_SECRETS_FILE}")
    return problems


def check_laptop_file_text(text, identity=None):
    """Rules read from the file itself: the run mode is a fixed value (BR5.8), and
    only the tunnel names the tunnel secret or its file (BR6.4, review R-01)."""
    run_mode = f"{_app(identity).env_prefix}RUN_MODE"
    problems = []
    lines = [line.strip() for line in text.splitlines()]
    mode_lines = [line for line in lines if line.startswith(run_mode)]
    if mode_lines != [f"{run_mode}: laptop"]:
        problems.append(f"laptop file: {run_mode} must be written once, as the fixed value laptop")
    return problems + _tunnel_secret_text_problems(text)


def _test_door_problems(name, service):
    problems = []
    for port in service.get("ports") or []:
        if port.get("host_ip") != TEST_DOOR_ADDRESS:
            problems.append(f"{name}: a port answers beyond this computer's own address")
        if port.get("target") != TEST_DOOR_PORT:
            problems.append(f"{name}: publishes something other than the test door")
    return problems


def _volume_names(config):
    names = set()
    for service in _services(config).values():
        for volume in service.get("volumes") or []:
            source = volume.get("source", "")
            named = (config.get("volumes") or {}).get(source) or {}
            names.add(named.get("name", source))
    return names


def _dev_app_problems(name, service, app):
    """The development app: development mode, its own database file, the test door
    only, and the development keys read-only."""
    problems = []
    if _run_mode(service, app) != "development":
        problems.append(f"{name}: doesn't set development mode")
    db_path = str(_environment(service).get(f"{app.env_prefix}DB_PATH", ""))
    if not db_path or Path(db_path).name == app.database_file:
        problems.append(f"{name}: must set its own database file name, not the laptop's")
    problems.extend(_test_door_problems(name, service))
    volumes = _named_volumes(service)
    if DEV_KEYS_VOLUME in volumes and not volumes[DEV_KEYS_VOLUME]:
        problems.append(f"{name}: mounts '{DEV_KEYS_VOLUME}' writable; it must be read-only")
    return problems


def _dev_helper_problems(service, app):
    """The development key helper, on its own rules (multi-tenancy U1): no run mode
    or database settings, no port, no secrets file, only the team address, and only
    the development key volume."""
    problems = []
    if _is_root(service.get("user")):
        problems.append(f"{HELPER}: must set a non-root user")
    environment = _environment(service)
    prefix = app.env_prefix
    if f"{prefix}RUN_MODE" in environment or f"{prefix}DB_PATH" in environment:
        problems.append(f"{HELPER}: gets run-mode or database settings; it needs neither")
    if set(environment) - HELPER_SETTINGS:
        problems.append(f"{HELPER}: gets settings beyond the Cloudflare team address")
    if service.get("ports"):
        problems.append(f"{HELPER}: publishes a port")
    if _env_files(service):
        problems.append(f"{HELPER}: reads a secrets file; it must get none")
    if set(_named_volumes(service)) != {DEV_KEYS_VOLUME}:
        problems.append(f"{HELPER}: must mount only the '{DEV_KEYS_VOLUME}' volume")
    return problems


def check_dev(config, laptop_config=None, identity=None):
    """Return what's wrong with the development settings. Empty means safe.

    Development runs the app and, since multi-tenancy, a key helper, each on its
    own rules. Both join only `private`; neither may get the tunnel secret (the
    development tunnel runs outside Docker). The helper must name a non-root user;
    the app runs as the image's non-root user. Names come from `identity`, by
    default the repo's own identity file."""
    app = _app(identity)
    services = _services(config)
    if not services:
        return ["development: no services found"]

    problems = _name_problems("development", config, app)
    for name, service in services.items():
        if name == HELPER:
            problems.extend(_dev_helper_problems(service, app))
        else:
            problems.extend(_dev_app_problems(name, service, app))
        if service.get("network_mode"):
            problems.append(f"{name}: sets a network mode, such as host networking")
        if service.get("privileged"):
            problems.append(f"{name}: runs privileged")
        if _networks(service) != {PRIVATE_NETWORK}:
            problems.append(f"{name}: must join only the '{PRIVATE_NETWORK}' network")
        problems.extend(_tunnel_secret_problems(name, service))

    if laptop_config and _volume_names(config) & _volume_names(laptop_config):
        problems.append("development: shares a volume with the laptop")
    return problems


def check_dev_file_text(text):
    """The development file never names the tunnel secret or its file: its tunnel runs
    on Windows with its own settings (docs/dev-cloudflare-setup.md). Never prints a line."""
    for line in text.splitlines():
        line = _without_comment(line)
        if TUNNEL_SECRETS_FILE in line or TUNNEL_SECRET in line:
            return [f"development file: mentions {TUNNEL_SECRETS_FILE} or {TUNNEL_SECRET}"]
    return []


def check_test_only_settings(name, text):
    """The browser tests' DJANGO_ALLOW_ASYNC_UNSAFE must never reach the app: it would
    let database calls run where Django normally refuses them (cicd-pipeline.md)."""
    for line in text.splitlines():
        if ASYNC_UNSAFE in _without_comment(line):
            return [f"{name}: sets {ASYNC_UNSAFE}, which is for the browser tests only"]
    return []


def _resolved_test_only_problems(name, config):
    return [
        f"{name}: {service_name} gets {ASYNC_UNSAFE}, which is for the browser tests only"
        for service_name, service in _services(config).items()
        if ASYNC_UNSAFE in _environment(service)
    ]


def read_resolved_settings(compose_file):
    """Ask Docker for the file's resolved settings. Its output is never printed."""
    command = ["docker", "compose", "-f", compose_file, "config", "--format", "json"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode != 0:
        raise RuntimeError(f"Docker couldn't read {compose_file}.")
    return json.loads(result.stdout)


def main():
    try:
        app = load_identity(IDENTITY_FILE)
    except IdentityError as error:
        # Fail closed: without the app's names nothing can be checked.
        print(f"Check failed: {error}")
        return 2
    try:
        laptop_config = read_resolved_settings(LAPTOP_FILE)
        dev_config = read_resolved_settings(DEV_FILE)
        texts = {
            name: Path(name).read_text(encoding="utf-8")
            for name in (LAPTOP_FILE, DEV_FILE, DOCKERFILE)
        }
    except (RuntimeError, OSError, json.JSONDecodeError) as error:
        print(f"Check failed: {error}")
        return 1

    problems = (
        check_laptop(laptop_config, app)
        + check_laptop_file_text(texts[LAPTOP_FILE], app)
        + check_dev(dev_config, laptop_config, app)
        + check_dev_file_text(texts[DEV_FILE])
        + _resolved_test_only_problems(LAPTOP_FILE, laptop_config)
        + _resolved_test_only_problems(DEV_FILE, dev_config)
    )
    for name, text in texts.items():
        problems += check_test_only_settings(name, text)
    for problem in problems:
        print(f"Problem: {problem}")
    if problems:
        return 1
    print("No problems: the laptop publishes nothing, and the test door stays on this computer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
