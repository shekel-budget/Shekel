"""CI's three deploys of the image it just built: from scratch, an upgrade, and a restore.

Run by ``ci.yml``'s ``image`` job on the runner's daemon (ruling#3755), each ending in a
healthy app and a sign-in as the seeded owner:

1. **From scratch.**  The checkout's README Quick Start, steps 2 to 4, on an empty volume.
2. **Upgrade.**  Main's release installed by ITS README, then the checkout's README "Updating", to
   the image under test: by its "Moving to Another PostgreSQL Major" too, when the checkout's
   compose file pins another major than main's.
3. **Restore**, on the upgraded stack: ``scripts/backup.sh``, then ``scripts/restore.sh`` of that
   backup.

The first two, which install the checkout's compose file, also end with the web server searched for
the database superuser's password and the owner's, which it must not hold
(:func:`_check_web_credentials`).  The first ends with production's nightly jobs run in the
stack too, each by its timer's own command, which starts a script by its path
(:func:`_check_the_nightly_jobs`).

**The README is what runs.**  Each command block is taken from ``README.md`` (:func:`block`) and
run by bash in the install's folder, so a step the README lacks fails here as it would for
whoever follows it.  Both images are built by the job on this daemon and pulled from no registry,
and ``tools/ci/deploy_stand_ins.sh`` stands in for the registry and GitHub's files and nothing
else.

**Main's release is built from main's commit, not pulled** (ruling#5132): no commit pins the
published image, so CI's sealed machines cannot fetch it.  So a pull request no longer proves that
the published image can be pulled with no credential.

**It runs only where no such stack exists.**  The compose files fix every container's name and
the database volume's, and this removes what carries them when it ends, so a daemon that already
holds one, production's above all, is refused before anything is made (:func:`_refuse_a_stack`).
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from tools.ci import repo_root
from tools.ci.gitcmd import GitError, git
from tools.ci.sign_in import SeededOwner, SignInFailed

#: What ``docker-compose.yml`` names its project, its containers and its database volume by.
PROJECT = "shekel-prod"
_DATABASE_VOLUME = "shekel-prod-pgdata"
#: The newest release, by the address the README installs from: a block names its own image here.
RELEASED = "ghcr.io/shekel-budget/shekel:latest"

_STAND_INS = repo_root.REPO / "tools" / "ci" / "deploy_stand_ins.sh"

#: The services production's timers start each night, from the checkout, each run as the login of
#: the service it names, the audit log's cleanup as the database owner and the forecasts as the
#: web server; and the line of one that holds the command it runs in the stack's folder.
NIGHTLY = tuple(Path("packages") / "homelab-shekel" / f"shekel-{job}.service"
                for job in ("audit-cleanup", "keep-forecasts"))
_EXEC_START = re.compile(r"^ExecStart=(.+)$", re.MULTILINE)

#: The README's sections a block is taken from.
_DOWNLOAD = "### 2. Download Configuration Files"
_CONFIGURE = "### 3. Configure Environment"
_START = "### 4. Create the Database Volume and Start"
_UPDATE = "### Updating"
_MOVE = "### Moving to Another PostgreSQL Major"
#: The commands of that section's steps, one from each step's block, in its order.
_MOVES = ("docker stop shekel-prod-app", "docker exec shekel-prod-db pg_dump",
          "docker rm -f shekel-prod-db \\", "docker exec -i shekel-prod-db pg_restore -U")

#: The port a browser leaves out of an ``http://`` address.
_HTTP_PORT = 80

#: How long the app and Nginx have to report themselves healthy once ``up`` has returned.
_HEALTHY_SECONDS = 120

#: How many objects outside the system catalogs are not the owner login's: schemas (``public``
#: aside, which PostgreSQL gives ``pg_database_owner``), relations, routines and types.
NOT_THE_OWNERS = """
SELECT (SELECT count(*) FROM pg_namespace
        WHERE nspname !~ '^pg_' AND nspname NOT IN ('information_schema', 'public')
          AND nspowner <> 'shekel_owner'::regrole)
     + (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
          AND c.relowner <> 'shekel_owner'::regrole)
     + (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
          AND p.proowner <> 'shekel_owner'::regrole)
     + (SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
          AND t.typowner <> 'shekel_owner'::regrole)
"""
#: Who owns schema ``public`` and who may use it.
_PUBLIC = ("SELECT pg_get_userbyid(nspowner), nspacl FROM pg_namespace "
           "WHERE nspname = 'public'")

#: The two passwords the web server must not hold (ruling#3412, ruling#3413), by the setting
#: each install gives it in, and the one it must: its own login's, whose finding shows the search
#: below read gunicorn.
_KEPT_FROM_THE_WEB_SERVER = ("POSTGRES_PASSWORD", "OWNER_ROLE_PASSWORD")
_THE_WEB_SERVERS_OWN = "APP_ROLE_PASSWORD"
#: Run in the app's container as its own user, handed ``{setting: password}`` on its input, never
#: in an argument: prints ``{setting: [each place the password is in]}``.  It searches by VALUE,
#: so a password is found under any variable's name, inside a URL (each is hex digits, which a URL
#: holds unchanged), and in any file the web server can read, wherever it is mounted.  The places
#: are gunicorn's environment (process 1, which the entrypoint execs) and every readable file under
#: the folder it is given, the kernel's own trees aside.  A file gone since it was listed, as
#: gunicorn's own temporary ones go, is passed over.
FIND_PASSWORDS = r"""
import json, os, stat, sys
root, environ = sys.argv[1], sys.argv[2]
wanted = {name: value.encode() for name, value in json.load(sys.stdin).items()}
places = {name: [] for name in wanted}
def search(path):
    with open(path, "rb") as file:
        held = file.read()
    for name, value in wanted.items():
        if value in held:
            places[name].append(path)
search(environ)
kernel = {os.path.join(root, tree) for tree in ("proc", "sys", "dev")}
for folder, folders, files in os.walk(root):
    folders[:] = [name for name in folders if os.path.join(folder, name) not in kernel]
    for path in (os.path.join(folder, name) for name in files):
        try:
            if stat.S_ISREG(os.lstat(path).st_mode):
                search(path)
        except (FileNotFoundError, PermissionError):
            continue
print(json.dumps(places))
"""
#: Gunicorn's environment, as the kernel shows it to the container's own user.
GUNICORNS_ENVIRONMENT = "/proc/1/environ"


class DeployFailed(Exception):
    """A deploy did not end as it must; the message says which check refused it."""


# ------------------------------------------------------------------------ commands


def _run(argv: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
    """Run ``argv`` in ``cwd`` with ``env`` beside this process's own; what it printed, which is
    printed here too.

    Raises:
        DeployFailed: when it exits non-zero, naming it.
    """
    done = subprocess.run(argv, cwd=cwd, env={**os.environ, **(env or {})}, check=False,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(textwrap.indent(done.stdout.rstrip(), "    "), flush=True)
    if done.returncode:
        raise DeployFailed(f"exit {done.returncode} from {' '.join(argv[:3])}")
    return done.stdout


def _docker(*args: str, given: str | None = None) -> str:
    """One docker command's output, stripped; ``given`` is what it reads on its input.

    Raises:
        DeployFailed: when it fails, with its error.
    """
    done = subprocess.run(["docker", *args], check=False, capture_output=True, text=True,
                          input=given)
    if done.returncode:
        raise DeployFailed(f"docker {' '.join(args[:2])}: {done.stderr.strip()}")
    return done.stdout.strip()


def _ask(sql: str, database: str = "shekel") -> str:
    """What ``sql`` answers in ``database``, asked as the superuser over the database
    container's own socket."""
    return _docker("exec", f"{PROJECT}-db", "psql", "-U", "shekel_user", "-d", database, "-XAtq",
                   "-v", "ON_ERROR_STOP=1", "-c", sql)


# ------------------------------------------------------------------- the README's blocks


def block(readme: str, heading: str, command: str) -> str:
    """The one bash block under ``heading`` in ``readme`` with a line that starts with
    ``command``, its list indentation taken off.

    Raises:
        DeployFailed: when the heading is missing, or not exactly one such block is under it.
    """
    _, found, rest = readme.partition(f"\n{heading}\n")
    if not found:
        raise DeployFailed(f"README.md has no section '{heading}'")
    # A single "#" at a line's start is a shell comment in a block, never a heading here.
    section = re.split(r"^#{2,3} ", rest, maxsplit=1, flags=re.MULTILINE)[0]
    blocks = [textwrap.dedent(match.group(1)) for match in re.finditer(
        r"^ *```bash\n(.*?)^ *```$", section, re.MULTILINE | re.DOTALL)]
    holding = [text for text in blocks
               if any(line.startswith(command) for line in text.splitlines())]
    if len(holding) != 1:
        raise DeployFailed(f"README.md '{heading}': {len(holding)} blocks run '{command}', not 1")
    return holding[0]


@dataclass(frozen=True)
class Release:
    """One version to install: its image, the commit that was built from, and the README at it."""

    image: str
    revision: str
    readme: str


def _at(checkout: Path, image: str, revision: str) -> Release:
    """The release ``image`` is, built from ``revision``, its README read from ``checkout``'s
    git, which takes the commit from ``origin`` when it does not hold it."""
    try:
        git(checkout, "cat-file", "-e", f"{revision}^{{commit}}")
    except GitError:
        shallow = git(checkout, "rev-parse", "--is-shallow-repository").strip() == "true"
        # A shallow clone takes the one commit.  A full one must not be given a depth, which
        # would cut its own history short.
        git(checkout, "fetch", "--quiet", "--no-tags", *(["--depth=1"] if shallow else []),
            "origin", revision)
    return Release(image, revision, git(checkout, "show", f"{revision}:README.md"))


# ------------------------------------------------------------------------ one install


@dataclass(frozen=True)
class Install:
    """A bundled install in ``folder``, its Nginx on ``port``, with its seeded ``owner``: of
    ``under_test``, the image the run grades, or of ``released``, main's release, upgraded to
    it."""

    folder: Path
    port: int
    owner: SeededOwner
    checkout: Path
    under_test: Release
    released: Release

    def follow(self, release: Release, heading: str, command: str) -> str:
        """Run the block of ``release``'s README under ``heading`` that runs ``command``, in this
        install's folder, the image it installs named as the README says a pinned one is, and
        asked of no registry; what it printed.

        Raises:
            DeployFailed: when the README has no such block, or a command of it fails.
        """
        text = block(release.readme, heading, command).replace(RELEASED, release.image)
        print(f"-- README, {heading.lstrip('# ')}: {command} ...", flush=True)
        return _run(["bash", "-euo", "pipefail", "-c", f'source "{_STAND_INS}"\n{text}'],
                    self.folder, {"BUILT": release.image, "REVISION": release.revision,
                                  "CHECKOUT": str(self.checkout)})

    @property
    def _env_file(self) -> Path:
        """The install's settings, which compose reads beside its file."""
        return self.folder / ".env"

    @property
    def origin(self) -> str:
        """The address a browser opens this install at, as the browser writes it: with the port
        only where it is not HTTP's own."""
        return "http://localhost" + ("" if self.port == _HTTP_PORT else f":{self.port}")

    def value(self, name: str) -> str | None:
        """What ``.env`` gives ``name``, or ``None`` when no line of it sets it."""
        line = re.search(rf"^{name}=(.*)$", self._env_file.read_text("utf-8"), re.MULTILINE)
        return None if line is None else line.group(1)

    def names(self, name: str) -> bool:
        """Whether ``.env`` has a line for ``name``: one that sets it, or one commented out, as
        ``.env.example`` holds ``PASSKEY_ORIGIN``'s for the README's step 3 to uncomment."""
        return re.search(rf"^(?:# )?{name}=", self._env_file.read_text("utf-8"),
                         re.MULTILINE) is not None

    def set(self, name: str, value: str) -> None:
        """Give ``name`` the value ``value`` in ``.env``, on the line it has, uncommented, else on
        a new one."""
        text, line = self._env_file.read_text("utf-8"), f"{name}={value}"
        if self.names(name):
            text = re.sub(rf"^(?:# )?{name}=.*$", line, text, flags=re.MULTILINE)
        else:
            text = f"{text.rstrip()}\n{line}\n"
        self._env_file.write_text(text, "utf-8")

    def lay_out(self, release: Release) -> None:
        """README steps 2 and 3: ``release``'s files, and ``.env`` with a value for each setting
        the step's table asks for that the file has a line for, and its image pinned, as the
        README pins one.  One it asks for and the file lacks is compose's to refuse."""
        self.folder.mkdir()
        self.follow(release, _DOWNLOAD, "docker pull")
        self.follow(release, _CONFIGURE, "cp .env.example .env")
        for name, value in {
                "POSTGRES_PASSWORD": secrets.token_hex(24),
                "SECRET_KEY": secrets.token_hex(32),
                "OWNER_ROLE_PASSWORD": secrets.token_hex(24),
                "APP_ROLE_PASSWORD": secrets.token_hex(24),
                "SHEKEL_VALKEY_PASSWORD": secrets.token_hex(24),
                "PASSKEY_ORIGIN": self.origin,
                "TOTP_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                "SEED_USER_EMAIL": self.owner.email,
                "SEED_USER_PASSWORD": self.owner.password,
                # Inside the seeded 14-day cadence whichever side of midnight the clock that
                # reads it is on.
                "SEED_USER_LAST_PAYDAY": (date.today() - timedelta(days=7)).isoformat(),
                "NGINX_PORT": str(self.port),
        }.items():
            if self.names(name):
                self.set(name, value)
        self.set("SHEKEL_IMAGE", release.image)

    def update_to(self, release: Release) -> None:
        """README "Updating": ``release``'s files, its pin, the database's move where they pin
        another PostgreSQL major, the one-time hand-over where the install predates the owner
        login, the passkey origin where it predates passkeys, and the new release's start."""
        self.follow(release, _DOWNLOAD, "docker pull")
        self.set("SHEKEL_IMAGE", release.image)
        predates_the_owner = not self.names("OWNER_ROLE_PASSWORD")
        if predates_the_owner:
            self.set("OWNER_ROLE_PASSWORD", secrets.token_hex(24))
        if self._moves_major(release):
            for command in _MOVES:
                self.follow(release, _MOVE, command)
        if predates_the_owner:
            self.follow(release, _UPDATE, "docker exec shekel-prod-db")
        if not self.names("PASSKEY_ORIGIN"):
            self.set("PASSKEY_ORIGIN", self.origin)
        self.follow(release, _UPDATE, "docker compose pull")

    def _moves_major(self, release: Release) -> bool:
        """Whether the compose file in place pins another PostgreSQL major than the database
        runs, read as the README has its reader compare them: from what its block prints.

        Raises:
            DeployFailed: when it prints either major not at all.
        """
        said = self.follow(release, _MOVE, "grep 'image: postgres:'")
        pinned = re.search(r"image: postgres:(\d+)", said)
        running = re.search(r"\(PostgreSQL\) (\d+)", said)
        if pinned is None or running is None:
            raise DeployFailed("the README's comparison of the PostgreSQL majors named not both")
        return pinned.group(1) != running.group(1)


# ------------------------------------------------------------------ what each must end in


def _instant(container: str, which: str) -> datetime:
    """When ``container`` last started or finished: ``which`` is docker's ``StartedAt`` or
    ``FinishedAt``."""
    return datetime.fromisoformat(_docker(
        "inspect", "--format", f"{{{{.State.{which}}}}}", f"{PROJECT}-{container}"))


def _await_healthy(container: str) -> None:
    """Wait for ``container``'s own healthcheck to pass.

    Raises:
        DeployFailed: when it has not within :data:`_HEALTHY_SECONDS`.
    """
    deadline = time.monotonic() + _HEALTHY_SECONDS
    while (state := _docker("inspect", "--format", "{{.State.Health.Status}}",
                            f"{PROJECT}-{container}")) != "healthy":
        if time.monotonic() > deadline:
            raise DeployFailed(f"{container} is {state} after {_HEALTHY_SECONDS} s")
        time.sleep(1)


def _check_serving(install: Install) -> None:
    """The app and Nginx are healthy, and the seeded owner signs in through Nginx.

    Raises:
        DeployFailed: when either is not healthy in time.
        SignInFailed: when the sign-in does not reach the dashboard.
    """
    for container in ("app", "nginx"):
        _await_healthy(container)
    install.owner.sign_in(install.origin)
    print("   app and nginx healthy; the seeded owner signed in and read /dashboard", flush=True)


def _check_deployed(install: Install) -> None:
    """The deploy ran to exit 0 before the app started, the owner login owns every object, schema
    ``public`` is as a new database has it, and the stack serves.

    Raises:
        DeployFailed: when one does not hold.
        SignInFailed: when the sign-in does not reach the dashboard.
    """
    state = _docker("inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}",
                    f"{PROJECT}-migrate")
    if state != "exited 0":
        raise DeployFailed(f"the deploy, {PROJECT}-migrate, is '{state}', not 'exited 0'")
    if _instant("app", "StartedAt") < _instant("migrate", "FinishedAt"):
        raise DeployFailed("the app started before the deploy finished")
    if (count := _ask(NOT_THE_OWNERS)) != "0":
        raise DeployFailed(f"{count} objects are not shekel_owner's")
    if (public := _ask(_PUBLIC)) != (fresh := _ask(_PUBLIC, "postgres")):
        raise DeployFailed(f"schema public is '{public}', not a new database's '{fresh}'")
    print("   the deploy exited 0 before the app started; every object is shekel_owner's; "
          f"public is {public}", flush=True)
    _check_serving(install)


def _check_verified(checkout: Path) -> None:
    """``deploy/verify_prod_deploy.sh`` passes, gunicorn's credentials among what it reads.

    Raises:
        DeployFailed: when it does not.
    """
    _run(["bash", str(checkout / "deploy" / "verify_prod_deploy.sh")], checkout)


def _check_web_credentials(install: Install) -> None:
    """The web server holds its own login's password and neither the superuser's nor the owner's,
    under any name: not in gunicorn's environment, nor in a file it can read.

    ``deploy/verify_prod_deploy.sh`` asks the same by name, since it knows no password of
    production's; here the install's ``.env`` holds each, so the passwords themselves are searched
    for.

    Raises:
        DeployFailed: when it holds either, naming the setting and each place, or when the search
            did not find the web server's own, and so read nothing.
    """
    passwords = {name: install.value(name)
                 for name in (_THE_WEB_SERVERS_OWN, *_KEPT_FROM_THE_WEB_SERVER)}
    # An empty password is in every file, and one the install never gave is nothing to search for.
    if blank := [name for name, password in passwords.items() if not password]:
        raise DeployFailed(f"the install's .env gives no {', '.join(blank)} to search for")
    places = json.loads(_docker("exec", "--interactive", f"{PROJECT}-app", "python", "-c",
                                FIND_PASSWORDS, "/", GUNICORNS_ENVIRONMENT,
                                given=json.dumps(passwords)))
    if GUNICORNS_ENVIRONMENT not in places[_THE_WEB_SERVERS_OWN]:
        raise DeployFailed(f"the search did not find the web server's own {_THE_WEB_SERVERS_OWN} "
                           f"in {GUNICORNS_ENVIRONMENT}, so it read nothing")
    if held := [f"{name} in {', '.join(places[name])}" for name in _KEPT_FROM_THE_WEB_SERVER
                if places[name]]:
        raise DeployFailed(f"the web server holds {'; '.join(held)}")
    print("   gunicorn's environment and no file the app can read holds the superuser's or the "
          "owner's password", flush=True)


def _check_the_nightly_jobs(install: Install) -> None:
    """The command each of production's timers runs at night exits 0 in this stack.

    Each starts its script by its path, where Python looks for the app beside the script and not
    in the image's working folder: the image's ``PYTHONPATH`` is what finds it (step#7298), for
    these commands and every one the runbooks start that way.  The command is the unit file's
    own, its program by name, so the one that is run each night is the one graded.

    Raises:
        DeployFailed: when a unit file holds not one command, or it does not exit 0.
    """
    for unit in NIGHTLY:
        commands = _EXEC_START.findall((install.checkout / unit).read_text(encoding="utf-8"))
        if len(commands) != 1:
            raise DeployFailed(f"{unit} holds {len(commands)} ExecStart lines, not one")
        program, *arguments = shlex.split(commands[0])
        _run([Path(program).name, *arguments], install.folder)
        print(f"   {unit.stem} ran by its timer's own command", flush=True)


# ------------------------------------------------------------------------ the three runs


def from_scratch(install: Install) -> None:
    """Run 1: the image under test installed by the checkout's README on an empty volume.

    Raises:
        DeployFailed, SignInFailed: when it does not end as it must.
    """
    install.lay_out(install.under_test)
    install.follow(install.under_test, _START, "docker volume create")
    _check_deployed(install)
    _check_verified(install.checkout)
    _check_web_credentials(install)
    _check_the_nightly_jobs(install)


def upgrade(install: Install) -> None:
    """Run 2: main's release, installed by its own README to a healthy app, then updated to the
    image under test by the checkout's README.  The release's Nginx is not asked for: a fault of
    it is published already, and no pull request could pass until the next release.

    Raises:
        DeployFailed, SignInFailed: when it does not end as it must.
    """
    install.lay_out(install.released)
    install.follow(install.released, _START, "docker volume create")
    _await_healthy("app")
    install.update_to(install.under_test)
    _check_deployed(install)
    _check_verified(install.checkout)
    _check_web_credentials(install)


def restore(install: Install) -> None:
    """Run 3: a backup of the upgraded stack, restored onto it.

    Raises:
        DeployFailed, SignInFailed: when it does not end as it must.
    """
    backups = install.folder / "backups"
    env = {"BACKUP_LOCAL_DIR": str(backups)}
    scripts = install.checkout / "scripts"
    _run(["bash", str(scripts / "backup.sh"), "--no-nas"], install.checkout, env)
    (backup,) = backups.glob("shekel_backup_*.sql.gz")
    deployed = _instant("migrate", "FinishedAt")
    said = _run(["bash", str(scripts / "restore.sh"), "--skip-confirm", str(backup)],
                install.checkout, env)
    handed = re.search(r"(\d+) object\(s\) handed to shekel_owner", said)
    if handed is None or handed.group(1) == "0":
        raise DeployFailed("the restore handed nothing to shekel_owner")
    if _instant("migrate", "FinishedAt") == deployed:
        raise DeployFailed("the restore's start ran no deploy")
    _check_deployed(install)


# ---------------------------------------------------------------------------- the stack


def _refuse_a_stack() -> None:
    """Refuse a daemon that holds a container or a volume of the stack's names, running or not.

    Raises:
        DeployFailed: when it does, naming them.
    """
    held = [*_docker("ps", "--all", "--filter", f"name={PROJECT}", "--format",
                     "{{.Names}}").split(),
            *_docker("volume", "ls", "--filter", f"name={PROJECT}", "--format",
                     "{{.Name}}").split()]
    if held:
        raise DeployFailed("this daemon already holds a Shekel stack, which these runs would "
                           f"replace and then remove: {', '.join(held)}")


@contextlib.contextmanager
def _own_stack(folder: Path) -> Iterator[None]:
    """The stack's names, free when this begins and freed when it ends; a failure inside first
    prints each container's state and the end of its log."""
    _refuse_a_stack()
    compose = ["docker", "compose", "--project-name", PROJECT]
    try:
        yield
    except (DeployFailed, SignInFailed, urllib.error.URLError):
        subprocess.run([*compose, "ps", "--all"], cwd=folder, check=False)
        subprocess.run([*compose, "logs", "--no-color", "--tail", "60"], cwd=folder, check=False)
        raise
    finally:
        # By the project's name, from a folder with no compose file, so a stack whose files are
        # what failed is removed too.  The database volume is external: compose leaves it.
        subprocess.run([*compose, "down", "--volumes", "--remove-orphans"], cwd=folder,
                       check=False, capture_output=True)
        _docker("volume", "rm", "--force", _DATABASE_VOLUME)


def main(argv: list[str] | None = None) -> int:
    """Run the three deploys of ``--image``; 0 when each ends as it must, else 1."""
    parser = argparse.ArgumentParser(prog="python -m tools.ci.deploy_runs",
                                     description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--image", required=True, help="the image under test, on this daemon")
    parser.add_argument("--released", required=True,
                        help="main's release, built on this daemon, which the upgrade starts from")
    parser.add_argument("--released-revision", required=True,
                        help="the commit of main's that --released was built from")
    parser.add_argument("--port", type=int, default=80,
                        help="the host port the bundled Nginx takes (default: 80)")
    args = parser.parse_args(argv)
    under_test = _at(repo_root.REPO, args.image, git(repo_root.REPO, "rev-parse", "HEAD").strip())
    released = _at(repo_root.REPO, args.released, args.released_revision)
    run = "the daemon"
    try:
        with tempfile.TemporaryDirectory(prefix="shekel-deploys-") as made:
            work = Path(made)
            for stack in ((from_scratch,), (upgrade, restore)):
                install = Install(work / stack[0].__name__, args.port,
                                  SeededOwner("owner@example.com", secrets.token_hex(16)),
                                  repo_root.REPO, under_test, released)
                with _own_stack(work):
                    for step in stack:
                        run = step.__name__
                        print(f"== {run}", flush=True)
                        step(install)
    except (DeployFailed, SignInFailed, urllib.error.URLError) as failed:
        print(f"FAILED, {run}: {failed}", file=sys.stderr)
        return 1
    print("All three deploys ended as they must.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
