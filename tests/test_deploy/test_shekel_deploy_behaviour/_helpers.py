"""The helpers and constants every part of this package shares, first the module-level helpers of
``tests/test_deploy/test_shekel_deploy_behaviour.py``, moved by ``tools/split``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import time

from tests._empty import EMPTY_LIST
from tests._repo_root import REPO_ROOT
# The address the script pulls from, from the one module that reads the repository it names.
from tests.test_deploy._repository import image_address
from tests.test_deploy._stub_database import ROOM, ROWS, make_clusters
from tests.test_deploy.installed_tree import TREE_FILES, TREE_LINKS

from ._stub_programs import _FAKE_ANSWERS, _write_fake_docker, _write_fake_pacman


#: The digest of the image the stack runs before a deploy.
_OLD_DIGEST = "sha256:" + "a" * 64


#: The digest of the image a deploy targets.
_NEW_DIGEST = "sha256:" + "b" * 64


#: Where the stack's running image was published: an address that serves it no longer, as the
#: image's home before a move does, so the stack's machine is the one place it is held.
_EARLIER_HOME = "registry.example/earlier-home/shekel"


#: The stack's pin before a deploy, the full reference of the image it runs (ruling D11): at its
#: earlier home, so a script that rebuilt it from the address it pulls targets from would ask a
#: registry for an image no registry serves there.
_OLD = f"{_EARLIER_HOME}@{_OLD_DIGEST}"


#: The pin a deploy of the default target writes: the target's full reference at the address the
#: script pulls a new target from.
_NEW = f"{image_address()}@{_NEW_DIGEST}"


#: The images the stack's compose files pin beside the app's, the database's and Valkey's, as
#: ``docker compose config --images`` prints them.
_STACK_IMAGES = (
    "postgres:18-alpine@sha256:" + "d" * 64,
    "valkey/valkey:9-alpine@sha256:" + "e" * 64,
)


def _image_id(reference: str) -> str:
    """Return the local image ID the stub reports for the image at *reference*.

    ``stop_failed_container`` tells the target's container apart by image ID
    (``docker inspect --format '{{.Image}}'`` on the container against
    ``docker image inspect --format '{{.Id}}'`` on the pulled target), never by
    reference spelling.  The stub's IDs are derived from the reference but
    differ from it, so a script that compared an ID with a reference or a
    digest would be seen.

    Args:
        reference: An image's full reference, ``<address>@sha256:...``.

    Returns:
        A ``sha256:...`` image ID unique to that reference.
    """
    return "sha256:" + hashlib.sha256(reference.encode("ascii")).hexdigest()


def _commit(reference: str) -> str:
    """Return the commit the stub says the image at *reference* was built from, its label.

    Derived from the reference, as the stub ``docker`` derives it, and unlike both the reference
    and its image ID, so a script that compared a commit with either would be seen.

    Args:
        reference: An image's full reference, ``<address>@sha256:...``.

    Returns:
        A whole commit id, 40 hex digits.
    """
    return hashlib.sha256(f"commit:{reference}".encode("ascii")).hexdigest()[:40]


def _version(commit: str) -> str:
    """Return the version of production's package built from *commit*, as ``pacman -Q`` prints
    it: ``rCOUNT.COMMIT-REL``, the whole commit (ruling#5434).

    Args:
        commit: The commit the package was built from.

    Returns:
        The version.
    """
    return f"r8641.{commit}-1"


def _write_tree(root: pathlib.Path, *, leave_out: tuple[pathlib.Path, ...] = ()) -> pathlib.Path:
    """Copy the deploy's files and links into a tree at *root*, laid out as production's package
    installs them (``installed_tree``, which ``packages/homelab-shekel``'s test holds the package
    to).  The stack writes its settings file beside the script.

    Args:
        root: The tree's folder, made here.
        leave_out: The files, as ``TREE_FILES`` names them, the tree does not get.

    Returns:
        The tree's copy of the script.
    """
    for relative, source in TREE_FILES.items():
        if relative in leave_out:
            continue
        copy = root / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, copy)
    for relative, target in TREE_LINKS.items():
        (root / relative).symlink_to(target)
    return root / "deploy" / "shekel-deploy.sh"


def _write_settings(script: pathlib.Path, settings: dict[str, str]) -> pathlib.Path:
    """Write *settings*, one ``KEY=value`` line each, as the settings file beside *script*.

    Args:
        script: The tree's script; the file is written beside the file it resolves to.
        settings: The settings, by key.

    Returns:
        The file written.
    """
    path = script.resolve().parent / "shekel-deploy.conf"
    assert not path.is_relative_to(REPO_ROOT), (
        f"{script} resolves into the repository, whose settings file is production's: a "
        "test writes settings only into a tree of its own")
    path.write_text("".join(f"{key}={value}\n" for key, value in settings.items()),
                    encoding="utf-8")
    return path


def _marker_program(folder: pathlib.Path, name: str, marker: pathlib.Path) -> None:
    """Write a program called *name* into *folder* that records its run in *marker*.

    Args:
        folder: The folder it is written into, made here if absent.
        name: The program's name.
        marker: The file each run of it appends a line to.
    """
    folder.mkdir(exist_ok=True)
    program = folder / name
    program.write_text(f"#!/usr/bin/bash\nprintf '%s\\n' {name} >>'{marker}'\nexit 0\n",
                       encoding="utf-8")
    program.chmod(0o755)


@dataclasses.dataclass(frozen=True)
class Schema:
    """What the two images and the database say of the migrations.

    Attributes:
        old_migrations: The migration listing the CURRENT image reports.
        new_migrations: The TARGET image's.
        stamped: The revision ``alembic_version`` holds before the deploy.
        stamped_after: The revision it holds once the deploy has run; *stamped* when None, as
            where nothing migrated.
    """

    old_migrations: str = "0001_a.py\n"
    new_migrations: str = "0001_a.py\n"
    stamped: str = "0001"
    stamped_after: str | None = None


@dataclasses.dataclass(frozen=True)
class Machine:
    """What a run finds on the machine beyond the stack's own files.

    Attributes:
        held: The references the daemon holds; when None, the stack's pin, the version returned to
            beside it, and :data:`_STACK_IMAGES`, which the running stack started.  No registry
            serves the pin.
        served: The references a registry serves; when None, the target's and its address's
            ``:latest``, and none for a version returned to.
        repo_digests: What ``docker image inspect`` reports as the RepoDigests of ``:latest``; when
            None, the one line naming the target.
        recorded: The references the record of checked versions holds when the run starts; when
            None, the stack's pin and the version returned to beside it, as production's record
            holds the version it runs; ``[]`` for an empty one.
        settings: Settings joining or replacing the stack's, or left out where None
            (:meth:`_Stack.settings`), in the file written beside the script.
        settings_file: Whether to write that file; False runs the tree as it stands.
    """

    held: list[str] | None = None
    served: list[str] | None = None
    repo_digests: str | None = None
    recorded: list[str] | None = None
    settings: dict[str, str | None] | None = None
    settings_file: bool = True


@dataclasses.dataclass(frozen=True)
class Command:
    """What is typed, and what it is started with.

    Attributes:
        target: The digest to deploy: its image is at the address the script builds, or at the
            ``SHEKEL_IMAGE_REPO`` setting's.
        returning_to: The full reference of a version to return to, the target in place of
            *target*: passed as ``--rollback`` when *args* is None; a restore gives its *args*.
        pull_latest: Pass NO digest, so the script pulls ``:latest`` and resolves its digest from
            the RepoDigests.
        dry_run: Pass ``--dry-run``.
        script: The script to run, by its path, so its first line's interpreter runs it as
            production's does; the stack's tree's when None.  A link runs the tree it resolves to.
        args: The script's arguments, given whole.
        environment: Variables the run is started with beyond this process's own, which the script
            is to ignore.
    """

    target: str = _NEW_DIGEST
    returning_to: str | None = None
    pull_latest: bool = False
    dry_run: bool = False
    script: pathlib.Path | None = None
    args: list[str] | None = None
    environment: dict[str, str] | None = None

    def words(self) -> list[str]:
        """The script's arguments.

        Returns:
            *args* when given, else the target or the version returned to, with ``--dry-run`` where
            :attr:`dry_run` says so.
        """
        if self.args is not None:
            return self.args
        dry_run = ["--dry-run"] if self.dry_run else []
        if self.returning_to is not None:
            return ["--rollback", self.returning_to, *dry_run]
        return [*dry_run, *([] if self.pull_latest else [self.target])]


#: What the stub programs answer where neither the run nor the test says otherwise, by the name
#: each reads its answer under.  An ``_RC`` is an exit status.
_ANSWERS = {
    # The app's container.  Its health is what the health poll reports.
    "FAKE_APP_CONTAINER": "probe-app",
    "FAKE_APP_RUNNING": "true",
    "FAKE_HEALTH": "unhealthy",
    "FAKE_CONTAINER_LOG": "fake container log",
    "FAKE_LOGS_RC": "0",
    "FAKE_STOP_RC": "0",
    # The migrate service's: whether it is still running the deploy, the status of the stop of it,
    # and its log.  The log's own status is the app's log's unless it is given.
    "FAKE_MIGRATE_CONTAINER": "probe-migrate",
    "FAKE_MIGRATE_RUNNING": "false",
    "FAKE_MIGRATE_STOP_RC": "0",
    "FAKE_MIGRATE_LOG": "fake migrate log",
    # The deploy's own `docker compose up`; every later one, a re-pin's, and restore.sh's start;
    # and the image both containers run after such a later one, the pin's when empty.
    "FAKE_COMPOSE_RC": "0",
    "FAKE_REPIN_COMPOSE_RC": "0",
    "FAKE_REPIN_IMAGE_ID": "",
    # The compose files in place: the services they name, and a read of them that fails.
    "FAKE_SERVICES": "db\nvalkey\nmigrate\napp\n",
    "FAKE_CONFIG_RC": "0",
    "FAKE_CONFIG_ERR": "required variable OWNER_ROLE_PASSWORD is missing a value",
    # The images: the inspect of `:latest`, every read of a label, a reference whose registry takes
    # the pull and never answers it, and the probe for the migrate service's entrypoint in each
    # image (0 it holds it, 1 it does not, anything else docker failing).
    "FAKE_IMAGE_INSPECT_RC": "0",
    "FAKE_LABEL_RC": "0",
    "FAKE_STALLED_REF": "",
    "FAKE_STACK_IMAGES": "".join(f"{image}\n" for image in _STACK_IMAGES),
    "FAKE_OLD_LAYOUT_RC": "0",
    "FAKE_NEW_LAYOUT_RC": "0",
    # What `pacman -Qkk homelab-shekel` writes to stderr of files changed since their install,
    # which then exits 1; empty for none.
    "FAKE_FILES_CHANGED": "",
    # The database's container, its dump (truncated: an archive whose table of contents reads and
    # whose data is cut short), and every stamp read once the deploy has run.
    "FAKE_DB_RUNNING": "true",
    "FAKE_DB_INSPECT_RC": "0",
    "FAKE_PGDUMP_RC": "0",
    "FAKE_PGDUMP_ERR": "no space left on device",
    "FAKE_DUMP_TRUNCATED": "0",
    "FAKE_STAMP_REREAD_RC": "0",
    # The database's own stub (``_stub_database``): its server, and where a move of it fails.
    "FAKE_SERVER_MAJOR": "18",
    "FAKE_SERVER_VERSION": "",
    "FAKE_PINNED_MAJOR": "18",
    "FAKE_READY_RC": "0",
    "FAKE_LOADED": ROWS,
    "FAKE_ROLES": "role shekel_app\n",
    "FAKE_WRITTEN_DURING_THE_LOAD": "",
    "FAKE_LOAD_STALLS": "",
    "FAKE_STOP_STALLS": "",
    "FAKE_VOLUME_STALLS": "",
    "FAKE_VOLUME_ENDS_LATE": "",
    "FAKE_COPIED": "",
    "FAKE_UP_STALLS": "",
    "FAKE_HEALTH_STALLS": "",
    "FAKE_PAUSES": "",
    "FAKE_PAUSES_ON": "1",
    "FAKE_ENDS_BY_ITSELF": "",
    "FAKE_DISK_FILLED": "",
    "FAKE_ROOM": ROOM,
    "FAKE_NEXT_DIES": "",
    "FAKE_READS_NOTHING": "",
    "FAKE_FAILS": "",
    "FAKE_FAILS_ON": "1",
    "FAKE_ALWAYS_FAILS": "",
}


#: The app reports healthy, and the default said outright: it does not.
_HEALTHY = {"FAKE_HEALTH": "healthy"}
_UNHEALTHY = {"FAKE_HEALTH": "unhealthy"}


#: The deploy's own ``docker compose up`` fails.
_COMPOSE_FAILS = {"FAKE_COMPOSE_RC": "1"}


class _Stack:
    """A throwaway deploy target the real script can be pointed at."""

    def __init__(self, tmp_path: pathlib.Path):
        """Build the directory layout and the stub PATH.

        Args:
            tmp_path: pytest's per-test temporary directory.
        """
        self.root = tmp_path
        for path in (self.shekel_dir, self.backup_dir, self.bin_dir):
            path.mkdir(parents=True, exist_ok=True)
        self.tree = tmp_path / "tree"
        self.script = _write_tree(self.tree)
        #: The emergency command's entry in the tree: the deploy, checking no signature.
        self.unchecked = self.tree / "deploy" / "shekel-deploy-unchecked.sh"
        #: The restore's entry in the tree: the deploy by a third name (ruling#5486).
        self.restore = self.tree / "deploy" / "shekel-restore.sh"
        #: The unchecked restore's: the restore asking no record.
        self.restore_unchecked = self.tree / "deploy" / "shekel-restore-unchecked.sh"
        self.env_file.write_text(f"SHEKEL_IMAGE={_OLD}\n", encoding="utf-8")
        self.env_file.chmod(0o600)
        self.log.write_text("", encoding="utf-8")
        self.record_file.parent.mkdir()
        _write_fake_docker(self.bin_dir)
        _write_fake_pacman(self.bin_dir)
        # It accepts every signature until a test installs another.
        _install_cosign(self)

    @property
    def shekel_dir(self) -> pathlib.Path:
        """The stack's folder, its ``.env`` and compose files in it."""
        return self.root / "stack"

    @property
    def backup_dir(self) -> pathlib.Path:
        """The folder of dumps."""
        return self.root / "backups"

    @property
    def bin_dir(self) -> pathlib.Path:
        """The folder of the stub programs."""
        return self.root / "bin"

    @property
    def env_file(self) -> pathlib.Path:
        """The stack's ``.env``, which holds the pin."""
        return self.shekel_dir / ".env"

    @property
    def log(self) -> pathlib.Path:
        """The file each stub ``docker`` call is logged in, a call a line."""
        return self.root / "docker.log"

    @property
    def record_file(self) -> pathlib.Path:
        """Root's record of checked versions, in a folder of its own, which a run writes into."""
        return self.root / "record" / "checked-versions"

    @property
    def cosign_log(self) -> pathlib.Path:
        """What the stub ``cosign`` was handed, a call a line (:func:`_install_cosign`)."""
        return self.root / "cosign.log"

    def _pin_line(self) -> str | None:
        """The value of ``.env``'s first ``SHEKEL_IMAGE=`` line, as the script reads it.

        Returns:
            The value, or None when the file holds no such line.
        """
        for line in self.env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("SHEKEL_IMAGE="):
                return line.split("=", 1)[1]
        return None

    @property
    def pin(self) -> str:
        """The reference currently written into the stack's ``.env``.

        Returns:
            The ``SHEKEL_IMAGE`` value.
        """
        pin = self._pin_line()
        assert pin is not None, "the stack's .env lost its pin line entirely"
        return pin

    def settings(self, overrides: dict[str, str | None] | None = None) -> dict[str, str]:
        """The settings a run of this stack writes: every value naming something on the machine
        the stack's, every program its stub, then *overrides*.

        Args:
            overrides: Settings replacing or joining the stack's; one whose value is None is
                left out, so the script's own default applies.  Leave out only a setting whose
                default names something in the stack's folder: a program's default is the
                machine's own, and the run would start the real one.

        Returns:
            The settings, by key.
        """
        merged = {
            "SHEKEL_DIR": str(self.shekel_dir),
            "SHEKEL_BACKUP_DIR": str(self.backup_dir),
            "SHEKEL_CONTAINER_NAME": "probe-app",
            "SHEKEL_DB_CONTAINER": "probe-db",
            "SHEKEL_MIGRATE_CONTAINER": "probe-migrate",
            "SHEKEL_NTFY_TOKEN_FILE": str(self.root / "no-token"),
            "SHEKEL_HEALTH_TIMEOUT_S": "1",
            "SHEKEL_HEALTH_INTERVAL_S": "1",
            "SHEKEL_DOCKER": str(self.bin_dir / "docker"),
            "SHEKEL_COSIGN": str(self.bin_dir / "cosign"),
            "SHEKEL_CURL": str(self.bin_dir / "curl"),
            "SHEKEL_PACMAN": str(self.bin_dir / "pacman"),
            "SHEKEL_CHECKED_VERSIONS": str(self.record_file),
            **(overrides or {}),
        }
        return {key: value for key, value in merged.items() if value is not None}

    @property
    def record(self) -> list[str]:
        """The references the record of checked versions holds, in order.

        Returns:
            One a line; none when there is no record.
        """
        if not self.record_file.exists():
            return []
        return self.record_file.read_text(encoding="utf-8").splitlines()

    @property
    def pacman_calls(self) -> list[str]:
        """Every stub ``pacman`` call's arguments, in order.

        Returns:
            One line a call; none when pacman was never called.
        """
        path = self.root / "pacman.log"
        if not path.exists():
            return []
        return path.read_text(encoding="utf-8").splitlines()

    @property
    def docker_environments(self) -> list[tuple[str, str]]:
        """What each stub ``docker`` call was handed: its variables' names, then PATH and HOME.

        Returns:
            One pair a call, in order: the names, space-separated and sorted, and the line
            naming PATH's and HOME's values.
        """
        path = self.root / "docker-env.log"
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        return list(zip(lines[::2], lines[1::2]))

    @property
    def dumps(self) -> list[pathlib.Path]:
        """Completed dump artifacts in the stack's backup directory.

        Returns:
            Every ``*.dump`` file, excluding in-progress ``*.part`` files.
        """
        return sorted(self.backup_dir.glob("*.dump"))

    @property
    def invocations(self) -> list[str]:
        """Every stub ``docker`` invocation, in order.

        Returns:
            One entry per call, plus the ``compose-saw-*`` markers.
        """
        return self.log.read_text(encoding="utf-8").splitlines()

    def run(self, schema: Schema = Schema(), *, command: Command = Command(),
            machine: Machine = Machine(),
            answers: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """Run the real deploy script against this stack.

        Args:
            schema: The migrations each image holds, and the database's stamp.
            command: What is typed, and how it is started.
            machine: What the run finds on the machine.
            answers: The stubs' answers by name, replacing the usual ones (:meth:`_answers`).

        Returns:
            The completed process, stdout and stderr captured separately.
        """
        address = (machine.settings or {}).get("SHEKEL_IMAGE_REPO", image_address())
        target = command.returning_to or f"{address}@{command.target}"
        given = self._answers(target, schema, answers or {})
        self._write_lines("old_migrations.txt", schema.old_migrations)
        self._write_lines("new_migrations.txt", schema.new_migrations)
        self._write_images(target, f"{address}:latest", machine,
                           returning=command.returning_to is not None)
        for role in ("app", "migrate"):
            (self.root / f"running-{role}").unlink(missing_ok=True)
        make_clusters(self.root, major=given["FAKE_SERVER_MAJOR"], stamped=schema.stamped)
        (self.bin_dir / _FAKE_ANSWERS).write_text(
            "".join(f"export {key}={shlex.quote(value)}\n" for key, value in given.items()),
            encoding="utf-8",
        )
        script = command.script or self.script
        if machine.settings_file:
            _write_settings(script, self.settings(machine.settings))
        return self._start([str(script), *command.words()], command.environment or {})

    def _write_lines(self, name: str, text: str) -> None:
        """Write *text* as the stack's file *name*, one the stub programs read.

        Args:
            name: The file's name, in the stack's root.
            text: What it holds.
        """
        (self.root / name).write_text(text, encoding="utf-8")

    def _write_images(self, target: str, latest: str, machine: Machine, *,
                      returning: bool) -> None:
        """Write the images the daemon holds, those a registry serves, the RepoDigests of
        ``:latest`` and the record of checked versions, each as *machine* gives it or as
        production holds it.

        Args:
            target: The target's full reference.
            latest: Its address's ``:latest``.
            machine: What the run finds.
            returning: Whether the target is a version returned to.
        """
        pin = self._pin_line()
        # Production holds, and its record names, the version it runs and any it returns to.
        in_place = [] if pin is None else [pin]
        if returning:
            in_place.append(target)
        held, served, recorded = machine.held, machine.served, machine.recorded
        if held is None:
            held = [*in_place, *_STACK_IMAGES]
        if served is None:
            served = [] if returning else [target, latest]
        if recorded is None:
            recorded = in_place
        self._write_lines("held.txt", "".join(f"{reference}\n" for reference in held))
        self._write_lines("served.txt", "".join(f"{reference}\n" for reference in served))
        self._write_lines("repo_digests.txt", f"{target}\n" if machine.repo_digests is None
                          else machine.repo_digests)
        self.record_file.write_text(
            "".join(f"{reference}\n" for reference in recorded), encoding="utf-8")

    def _answers(self, target: str, schema: Schema, given: dict[str, str]) -> dict[str, str]:
        """What the stub programs answer a run: :data:`_ANSWERS`, where the stack's files are, what
        follows from the target, the pin and *schema*, and *given* over them all.

        Both containers run the TARGET's image once the deploy's own ``up`` has run, and before it
        the pin's, healthy, which is production's own state.  With the pin already the target's a
        run starts nothing, so what it finds is what it would have started.  The installed files
        are the target's own.  An image ID of ``""`` is no container, or an image that cannot be
        read; a commit of ``""`` an image without the label, a version of ``""`` no such package.

        Args:
            target: The target's full reference.
            schema: The migrations each image holds, and the database's stamp.
            given: The answers a test gives.

        Returns:
            Every answer, by name.
        """
        pin = self._pin_line() or ""
        usual = {**_ANSWERS, **given}
        started = given.get("FAKE_CONTAINER_IMAGE_ID", _image_id(target))
        answers = {
            **_ANSWERS,
            "FAKE_LOG": str(self.log),
            "FAKE_ENV_FILE": str(self.env_file),
            "FAKE_BACKUP_DIR": str(self.backup_dir),
            "FAKE_STACK_DIR": str(self.shekel_dir),
            "FAKE_REPO_DIGESTS_FILE": str(self.root / "repo_digests.txt"),
            "FAKE_HELD_FILE": str(self.root / "held.txt"),
            "FAKE_SERVED_FILE": str(self.root / "served.txt"),
            "FAKE_OLD_MIGRATIONS_FILE": str(self.root / "old_migrations.txt"),
            "FAKE_NEW_MIGRATIONS_FILE": str(self.root / "new_migrations.txt"),
            "FAKE_OLD_REF": pin,
            "FAKE_NEW_REF": target,
            "FAKE_STAMPED": schema.stamped,
            "FAKE_STAMPED_AFTER": (
                schema.stamped if schema.stamped_after is None else schema.stamped_after),
            "FAKE_CONTAINER_IMAGE_ID": started,
            "FAKE_MIGRATE_IMAGE_ID": started,
            "FAKE_FOUND_IMAGE_ID": started if pin == target else _image_id(pin),
            "FAKE_FOUND_HEALTH": usual["FAKE_HEALTH"] if pin == target else "healthy",
            "FAKE_TARGET_IMAGE_ID": _image_id(target),
            "FAKE_TARGET_COMMIT": _commit(target),
            "FAKE_INSTALLED_VERSION": _version(_commit(target)),
            "FAKE_MIGRATE_LOGS_RC": usual["FAKE_LOGS_RC"],
            "FAKE_PINNED_ENV": f"PG_MAJOR={usual['FAKE_PINNED_MAJOR']}",
        }
        unread = sorted(given.keys() - answers.keys())
        assert not unread, f"no stub program reads {', '.join(unread)}"
        return {**answers, **given}

    def _start(self, command: list[str],
               environment: dict[str, str]) -> subprocess.CompletedProcess:
        """Start *command*, the script and its arguments, as this account on this machine.

        Args:
            command: The script's path, then its arguments.
            environment: Variables it is started with beyond this process's own.

        Returns:
            The completed process, stdout and stderr captured separately.
        """
        return subprocess.run(
            command, env={**os.environ, **environment},
            capture_output=True, text=True, timeout=120, check=False,
        )


def _stopped_while_it_stalls(stack, schema: Schema, *, at: tuple[str, ...] = ("stalled",),
                             **run) -> subprocess.CompletedProcess:
    """A run stopped at the call its answers make stall, with every program it started, as
    stopping its unit stops it.

    Args:
        stack: The stack.
        schema: The release's migrations.
        at: The stub's lines to stop it at, in order, a signal each: ``stalled``, a call that
            goes on until it is stopped, and ``paused``, one that takes a second.
        **run: The rest of the run's groups, as ``stack.run`` takes them.

    Returns:
        The run, ended.
    """
    def start(command, environment):
        """Start the run in a group of its own, stop it at each line, and return it ended."""
        with subprocess.Popen(command, env={**os.environ, **environment}, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              start_new_session=True) as run:
            try:
                until = time.monotonic() + 30
                for line in at:
                    while f"{line}\n" not in stack.log.read_text(encoding="utf-8"):
                        assert time.monotonic() < until and run.poll() is None, stack.invocations
                        time.sleep(0.05)
                    os.killpg(run.pid, signal.SIGTERM)
                out, err = run.communicate(timeout=30)
            finally:
                # Leaving the block waits for the run, which a failure above leaves stalled.
                if run.poll() is None:
                    os.killpg(run.pid, signal.SIGKILL)
        return subprocess.CompletedProcess(command, run.returncode, out, err)

    # Pylint: ``protected-access`` -- how the stack starts a run is what this replaces.
    # pylint: disable-next=protected-access
    usual, stack._start = stack._start, start
    try:
        return stack.run(schema, **run)
    finally:
        # Pylint: ``protected-access`` -- as above.
        # pylint: disable-next=protected-access
        stack._start = usual


def _flat(text: str) -> str:
    """Collapse whitespace so an assertion can ignore terminal wrapping.

    The script wraps its messages for an 80-column terminal, so a phrase the
    operator reads as one sentence is split across lines in the raw output.

    Args:
        text: Captured stdout/stderr.

    Returns:
        The same text with every run of whitespace reduced to one space.
    """
    return " ".join(text.split())


def _as_read(text: str) -> str:
    """Return *text* as the operator reads it: one line of prose.

    Every line the script logs carries its ``[shekel-deploy]`` prefix, so a
    sentence wrapped across two lines has one inside it; the prefix is dropped
    before the wrapping is joined.

    Args:
        text: Captured stdout/stderr.

    Returns:
        The text without its prefixes, every run of whitespace one space.
    """
    return _flat(text.replace("[shekel-deploy] ", ""))


def _said(result: subprocess.CompletedProcess, calls: list[str]) -> str:
    """Render what a run printed and invoked, for an assertion's message.

    Finding BAL-618's CI failure carried no diagnosis: ``calls.index(...)``
    raised ``ValueError`` before any assertion's message could run, so the log
    held neither the script's output nor the stub's calls.  Every read in this
    module that could raise on a missing call is an assertion whose message
    renders this instead (plan step balance:X-dm).

    Args:
        result: The completed run.
        calls: The stub's invocation log, in order.

    Returns:
        The exit status, everything the script printed, and every call.
    """
    return (
        f"The script exited {result.returncode} and said:\n"
        f"{result.stdout}{result.stderr}\nInvocations: {calls}"
    )


def _refused_before_the_pre_flight(stack, result: subprocess.CompletedProcess) -> None:
    """Assert a refused run touched nothing: the pin is the stack's own, no dump was taken, and
    no container was run, entered or started.

    Args:
        stack: The stack that ran.
        result: The completed run, rendered in a failure's message.
    """
    calls = stack.invocations
    assert stack.pin == _OLD, _said(result, calls)
    assert stack.dumps == EMPTY_LIST, _said(result, calls)
    assert not [call for call in calls if call.startswith(("run ", "exec ", "compose"))], (
        _said(result, calls))


def _position(
    calls: list[str], call: str, result: subprocess.CompletedProcess,
) -> int:
    """Return where *call* first sits in *calls*, failing with the diagnosis.

    Args:
        calls: The stub's invocation log, in order.
        call: The invocation to find.
        result: The completed run, rendered if *call* is absent.

    Returns:
        The index of the first ``call`` in *calls*.
    """
    assert call in calls, f"{call!r} was never invoked.  {_said(result, calls)}"
    return calls.index(call)


#: A forward release: the target adds two migrations, and running them moves
#: the stamp to a revision the CURRENT image has never heard of.
_MIGRATION_BEARING = Schema(
    old_migrations="0001_a.py\n",
    new_migrations="0001_a.py\n0002_b.py\n0003_c.py\n",
    stamped="0001",
    stamped_after="0003",
)


#: A pure digest revert: identical migration sets, so the stamp cannot move.
_NO_MIGRATIONS = Schema(
    old_migrations="0001_a.py\n0002_b.py\n",
    new_migrations="0001_a.py\n0002_b.py\n",
    stamped="0002",
)


#: A DOWNGRADE: the target is older than the database.  It adds nothing, so
#: the retired "does this release add migrations" test called it safe -- while
#: it is precisely the image that cannot resolve today's schema.
_DOWNGRADE = Schema(
    old_migrations="0001_a.py\n0002_b.py\n0003_c.py\n",
    new_migrations="0001_a.py\n",
    stamped="0003",
)


#: A migration-bearing release whose deploy's step 3 ROLLED BACK (plan step balance:X-cv):
#: its migrations, seed and audit-trigger check are one transaction, so the stamp is unmoved.
_STEP_3_ROLLED_BACK = Schema(
    old_migrations="0001_a.py\n",
    new_migrations="0001_a.py\n0002_b.py\n",
    stamped="0001",
    stamped_after="0001",
)


#: Part of what ``init_database.py`` prints when step 3 refuses: the operator's pointer to
#: the repair, which only the failed container's log carries.  The audit-trigger check's
#: (``app.audit_infrastructure``); a ledger hook's until task#3077.
_REFUSAL_LINE = "Missing: budget.transactions (writes to them leave no audit row)."


def _refusal(output: str) -> str:
    """Return what the script printed from its refusal onward.

    Args:
        output: Captured stdout/stderr of a run that refused.

    Returns:
        The text after ``REFUSING to roll back.``: what the operator reads
        once the deploy has failed, apart from the pre-flight above it.
    """
    assert "REFUSING to roll back." in output, output
    return output.split("REFUSING to roll back.", 1)[1]


_NEW_SHORT = _NEW_DIGEST[7:19]
_OLD_SHORT = _OLD_DIGEST[7:19]


#: What the stub ``cosign`` prints on stdout for a signature it accepts, as cosign prints the
#: verified payload: the script drops it.
_PAYLOAD = '[{"critical": {"type": "cosign container image signature"}}]'

#: The issuer of every GitHub Actions token, which keyless signing records beside the SAN.
_ISSUER = "https://token.actions.githubusercontent.com"


def _install_cosign(stack, refusal: str | None = None,
                    refused: str | None = None) -> pathlib.Path:
    """Put a stub ``cosign`` where the stack's settings name it, logging each call's arguments.

    Args:
        stack: The stack whose stub it writes or replaces.
        refusal: What it writes to stderr before exiting 1, as cosign refuses a signature;
            None for one it accepts, exiting 0 with :data:`_PAYLOAD` on stdout.
        refused: The one reference it refuses, accepting every other; every one when None.

    Returns:
        The log it writes: a line a call, its arguments separated by tabs.
    """
    log = stack.cosign_log
    answer = f"printf '%s\\n' {shlex.quote(_PAYLOAD)}\nexit 0\n"
    if refusal is not None:
        refuses = f"printf '%s\\n' {shlex.quote(refusal)} >&2\nexit 1\n"
        answer = refuses if refused is None else (
            f"if [ \"${{!#}}\" = {shlex.quote(refused)} ]; then\n{refuses}fi\n{answer}")
    cosign = stack.bin_dir / "cosign"
    cosign.write_text(
        "#!/usr/bin/env bash\n"
        f"(IFS=$'\\t'; printf '%s\\n' \"$*\") >>'{log}'\n" + answer,
        encoding="utf-8",
    )
    cosign.chmod(0o755)
    return log


#: What the stub ``cosign`` says of an image CI never signed.
_UNSIGNED = "Error: no signatures found"


def _leave_unsigned(stack) -> None:
    """Make the stack's previous version, :data:`_OLD`, one CI never signed, as the emergency
    command may leave: the one kind of version that runs healthy and still never enters the
    record, since a deploy checks and adds any other it leaves (``admit_previous``).

    Args:
        stack: The stack whose stub ``cosign`` refuses that version alone.
    """
    _install_cosign(stack, refusal=_UNSIGNED, refused=_OLD)


def _verifies(log: pathlib.Path) -> list[list[str]]:
    """Each call the stub ``cosign`` logged, as its list of arguments.

    Args:
        log: The log :func:`_install_cosign` returned.

    Returns:
        One list a call, empty when the stub was never called.
    """
    if not log.exists():
        return []
    return [line.split("\t") for line in log.read_text(encoding="utf-8").splitlines()]
