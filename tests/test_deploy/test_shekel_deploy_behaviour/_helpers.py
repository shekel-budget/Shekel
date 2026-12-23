"""The helpers and constants every part of this package shares, first the module-level helpers of
``tests/test_deploy/test_shekel_deploy_behaviour.py``, moved by ``tools/split``.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import time

from tests._repo_root import REPO_ROOT
# The script, the functions it sources and the address it pulls from, from the one module that
# reads the repository the script names.
from tests.test_deploy._repository import (
    DEPLOY_LIB as _DEPLOY_LIB, DEPLOY_SCRIPT as _DEPLOY_SCRIPT, image_address,
)
from tests.test_deploy.installed_tree import TREE_FILES, TREE_LINKS

from ._stub_database import ROOM, ROWS, make_clusters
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


class _Stack:
    """A throwaway deploy target the real script can be pointed at."""

    def __init__(self, tmp_path: pathlib.Path):
        """Build the directory layout and the stub PATH.

        Args:
            tmp_path: pytest's per-test temporary directory.
        """
        self.root = tmp_path
        self.shekel_dir = tmp_path / "stack"
        self.backup_dir = tmp_path / "backups"
        self.bin_dir = tmp_path / "bin"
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
        self.env_file = self.shekel_dir / ".env"
        self.env_file.write_text(f"SHEKEL_IMAGE={_OLD}\n", encoding="utf-8")
        self.env_file.chmod(0o600)
        self.log = tmp_path / "docker.log"
        self.log.write_text("", encoding="utf-8")
        #: Root's record of checked versions, in a folder of its own, which a run writes into.
        self.record_file = tmp_path / "record" / "checked-versions"
        self.record_file.parent.mkdir()
        _write_fake_docker(self.bin_dir)
        _write_fake_pacman(self.bin_dir)
        #: What the stub ``cosign`` was handed, a call a line; it accepts every signature until
        #: a test installs another with :func:`_install_cosign`.
        self.cosign_log = _install_cosign(self)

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

    def run(self, *, target: str = _NEW_DIGEST, old_migrations: str = "0001_a.py\n",
            new_migrations: str = "0001_a.py\n", health: str = "unhealthy",
            db_running: str = "true", pgdump_rc: str = "0",
            pgdump_err: str = "no space left on device",
            dump_truncated: str = "0", stamped: str = "0001",
            stamped_after: str | None = None, dry_run: bool = False,
            compose_rc: str = "0",
            container_log: str = "fake container log",
            logs_rc: str = "0", container_image_id: str | None = None,
            migrate_image_id: str | None = None,
            found_image_id: str | None = None,
            found_health: str | None = None,
            target_image_id: str | None = None,
            target_commit: str | None = None,
            label_rc: str = "0",
            installed: str | None = None,
            files_changed: str = "",
            repin_compose_rc: str = "0",
            repin_image_id: str = "",
            stop_rc: str = "0",
            stamp_reread_rc: str = "0",
            pull_latest: bool = False,
            repo_digests: str | None = None,
            served: list[str] | None = None,
            held: list[str] | None = None,
            stalled: str = "",
            rollback: str | None = None,
            restore: str | None = None,
            recorded: list[str] | None = None,
            image_inspect_rc: str = "0",
            db_inspect_rc: str = "0",
            migrate_running: str = "false",
            migrate_stop_rc: str = "0",
            migrate_log: str = "fake migrate log",
            migrate_logs_rc: str | None = None,
            old_layout_rc: str = "0",
            new_layout_rc: str = "0",
            services: str = "db\nvalkey\nmigrate\napp\n",
            config_rc: str = "0",
            answers: dict[str, str] | None = None,
            script: pathlib.Path | None = None,
            args: list[str] | None = None,
            settings: dict[str, str | None] | None = None,
            settings_file: bool = True,
            environment: dict[str, str] | None = None,
            ) -> subprocess.CompletedProcess:
        """Run the real deploy script against this stack.

        Args:
            target: Digest to deploy, the script's argument: its image is at
                the address the script builds, or ``SHEKEL_IMAGE_REPO`` when
                *environment* sets it.
            old_migrations: Migration listing the CURRENT image reports.
            new_migrations: Migration listing the TARGET image reports.
            health: What the health poll reports (``healthy``/``unhealthy``).
            db_running: Whether the database container is up.
            pgdump_rc: Exit status for ``pg_dump``.
            pgdump_err: What ``pg_dump`` writes to stderr when it fails.
            dump_truncated: ``1`` to write an archive whose TOC reads but
                whose data blocks are cut short.
            stamped: The revision ``alembic_version`` holds before the deploy.
            stamped_after: The revision it holds once the deploy has run
                (defaults to *stamped*, i.e. nothing migrated).
            dry_run: Pass ``--dry-run``.
            compose_rc: Exit status for the deploy's own ``docker compose up``.
            container_log: What ``docker logs`` prints for the container.
            logs_rc: Exit status for ``docker logs`` (non-zero: no log).
            container_image_id: The image ID the app container runs once the
                deploy's own ``up`` has run, as ``docker inspect`` reports it;
                ``""`` for no container.  Defaults to the TARGET's, the
                container a deploy starts.
            migrate_image_id: The same of the migrate container; defaults to
                *container_image_id*.
            found_image_id: The image ID both containers run as the run finds
                them, before it starts anything; ``""`` for no container.
                Defaults to the pin's, production's own state.
            found_health: The app's health then.  Defaults to ``healthy``.
                With the pin already the target's a run starts nothing, so
                there these two default to *container_image_id* and
                *health*.
            target_image_id: The pulled target's image ID; ``""`` for one
                that cannot be read.  Defaults to the TARGET's.
            target_commit: The commit the TARGET's label names; ``""`` for an
                image without the label.  Defaults to the TARGET's own
                (:func:`_commit`); every other image's label is its own.
            label_rc: Exit status for every read of an image's label.
            installed: The version ``pacman -Q homelab-shekel`` prints;
                ``""`` for no such package.  Defaults to the version built
                from the TARGET's commit (:func:`_version`), so the installed
                files are its own.
            files_changed: What ``pacman -Qkk homelab-shekel`` writes to stderr
                of files changed since their install, which then exits 1;
                ``""`` for none.
            repin_compose_rc: Exit status for every later ``docker compose
                up``, a re-pin's, and for restore.sh's start.
            repin_image_id: The image ID both containers run after a later
                ``up`` that succeeds, or restore.sh's start; defaults to that
                of the reference ``.env`` then pins.
            stop_rc: Exit status for ``docker stop``.
            stamp_reread_rc: Exit status for every stamp read once the deploy
                has run (non-zero: the re-read fails).
            pull_latest: Pass NO digest, so the script pulls ``:latest`` and
                resolves its digest from the RepoDigests.
            repo_digests: What ``docker image inspect`` reports as the
                RepoDigests of ``:latest``; defaults to the one line naming
                *target* at the address the script pulls from.
            served: The references a registry serves; defaults to the
                target's and its address's ``:latest``, and to none for a
                *rollback*.
            held: The references the daemon holds; defaults to the stack's
                pin, the *rollback* target beside it, and :data:`_STACK_IMAGES`,
                which the running stack started.  No registry serves the pin.
            stalled: A reference whose registry accepts the pull and never
                answers it.
            rollback: A full reference to return to, the target in place of
                *target*: passed as ``--rollback`` (then ``--dry-run`` per
                *dry_run*) when *args* is absent.
            restore: The version a restore returns to, the target in place of
                *target*, held and recorded as a *rollback* target is; the run
                is then given *args* and *script*, the restore's entry.
            recorded: The references the record of checked versions holds
                when the run starts; defaults to the stack's pin, and the
                *rollback* or *restore* target beside it, as production's
                record holds the version it runs; ``[]`` for an empty one.
            image_inspect_rc: Exit status for that inspect.
            db_inspect_rc: Exit status for the database container's
                running-check (non-zero: docker cannot find it).
            migrate_running: Whether the migrate container is still running
                the deploy (``true``/``false``).
            migrate_stop_rc: Exit status for ``docker stop`` of the migrate
                container.
            migrate_log: What ``docker logs`` prints for the migrate container.
            migrate_logs_rc: Exit status for that ``docker logs``; defaults
                to *logs_rc*, so a run whose logs fail fails both.
            old_layout_rc: Exit status of the probe for the migrate service's
                entrypoint in the CURRENT image: ``0`` it holds it, ``1`` it
                does not, anything else docker failing.
            new_layout_rc: The same probe's, in the TARGET image.
            services: What ``docker compose config --services`` prints of the
                compose files in place, one service a line.
            config_rc: Exit status for that read (non-zero: files compose
                cannot read).
            answers: The stub's answers by name, joining or replacing the ones
                this method gives: the database's (``_stub_database``) have no
                argument of their own.
            script: The script to run, by its path, so its first line's
                interpreter runs it as production's does; defaults to the
                stack's tree's.  A link runs the tree it resolves to.
            args: The script's arguments, given whole; when absent they are
                ``--dry-run`` per *dry_run*, then *target* unless
                *pull_latest*, or those of a *rollback*.
            settings: Settings joining or replacing the stack's, or left out
                where None (:meth:`settings`), in the file written beside the
                script, unless *settings_file* is False.
            settings_file: Whether to write that file; False runs the tree as
                it stands.
            environment: Variables the run is started with beyond this
                process's own, which the script is to ignore.

        Returns:
            The completed process, stdout and stderr captured separately.
        """
        old_listing = self.root / "old_migrations.txt"
        new_listing = self.root / "new_migrations.txt"
        old_listing.write_text(old_migrations, encoding="utf-8")
        new_listing.write_text(new_migrations, encoding="utf-8")
        address = (settings or {}).get("SHEKEL_IMAGE_REPO", image_address())
        returning_to = rollback or restore
        target_reference = f"{address}@{target}" if returning_to is None else returning_to
        digests = self.root / "repo_digests.txt"
        digests.write_text(
            f"{target_reference}\n" if repo_digests is None else repo_digests,
            encoding="utf-8",
        )
        pin = self._pin_line()
        # Production holds, and its record names, the version it runs and any it returns to.
        in_place = [reference for reference in (pin, returning_to) if reference is not None]
        if held is None:
            held = [*in_place, *_STACK_IMAGES]
        if recorded is None:
            recorded = in_place
        self.record_file.write_text(
            "".join(f"{reference}\n" for reference in recorded), encoding="utf-8")
        holding = self.root / "held.txt"
        holding.write_text("".join(f"{reference}\n" for reference in held), encoding="utf-8")
        if served is None:
            served = [] if returning_to is not None else [target_reference, f"{address}:latest"]
        serving = self.root / "served.txt"
        serving.write_text(
            "".join(f"{reference}\n" for reference in served), encoding="utf-8",
        )
        for role in ("app", "migrate"):
            (self.root / f"running-{role}").unlink(missing_ok=True)
        container = (
            _image_id(target_reference) if container_image_id is None else container_image_id
        )
        # The containers as the run finds them.
        at_target = pin == target_reference
        if found_image_id is None:
            found_image_id = container if at_target else _image_id(pin or "")
        if found_health is None:
            found_health = health if at_target else "healthy"
        given = {
            "FAKE_APP_CONTAINER": "probe-app",
            "FAKE_APP_RUNNING": "true",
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
            "FAKE_LOG": str(self.log),
            "FAKE_ENV_FILE": str(self.env_file),
            "FAKE_BACKUP_DIR": str(self.backup_dir),
            "FAKE_STACK_DIR": str(self.shekel_dir),
            "FAKE_REPO_DIGESTS_FILE": str(digests),
            "FAKE_HELD_FILE": str(holding),
            "FAKE_SERVED_FILE": str(serving),
            "FAKE_STALLED_REF": stalled,
            "FAKE_STACK_IMAGES": "".join(f"{image}\n" for image in _STACK_IMAGES),
            "FAKE_OLD_REF": "" if pin is None else pin,
            "FAKE_NEW_REF": target_reference,
            "FAKE_IMAGE_INSPECT_RC": image_inspect_rc,
            "FAKE_DB_INSPECT_RC": db_inspect_rc,
            "FAKE_OLD_MIGRATIONS_FILE": str(old_listing),
            "FAKE_NEW_MIGRATIONS_FILE": str(new_listing),
            "FAKE_HEALTH": health,
            "FAKE_FOUND_HEALTH": found_health,
            "FAKE_FOUND_IMAGE_ID": found_image_id,
            "FAKE_DB_RUNNING": db_running,
            "FAKE_PGDUMP_RC": pgdump_rc,
            "FAKE_PGDUMP_ERR": pgdump_err,
            "FAKE_DUMP_TRUNCATED": dump_truncated,
            "FAKE_STAMPED": stamped,
            "FAKE_STAMPED_AFTER": (
                stamped if stamped_after is None else stamped_after
            ),
            "FAKE_COMPOSE_RC": compose_rc,
            "FAKE_REPIN_COMPOSE_RC": repin_compose_rc,
            "FAKE_REPIN_IMAGE_ID": repin_image_id,
            "FAKE_CONTAINER_LOG": container_log,
            "FAKE_LOGS_RC": logs_rc,
            "FAKE_CONTAINER_IMAGE_ID": container,
            "FAKE_MIGRATE_IMAGE_ID": container if migrate_image_id is None else migrate_image_id,
            "FAKE_TARGET_IMAGE_ID": (
                _image_id(target_reference) if target_image_id is None
                else target_image_id
            ),
            "FAKE_TARGET_COMMIT": (
                _commit(target_reference) if target_commit is None else target_commit
            ),
            "FAKE_LABEL_RC": label_rc,
            "FAKE_INSTALLED_VERSION": (
                _version(_commit(target_reference)) if installed is None else installed
            ),
            "FAKE_FILES_CHANGED": files_changed,
            "FAKE_STOP_RC": stop_rc,
            "FAKE_MIGRATE_CONTAINER": "probe-migrate",
            "FAKE_MIGRATE_RUNNING": migrate_running,
            "FAKE_MIGRATE_STOP_RC": migrate_stop_rc,
            "FAKE_MIGRATE_LOG": migrate_log,
            "FAKE_MIGRATE_LOGS_RC": (
                logs_rc if migrate_logs_rc is None else migrate_logs_rc
            ),
            "FAKE_OLD_LAYOUT_RC": old_layout_rc,
            "FAKE_NEW_LAYOUT_RC": new_layout_rc,
            "FAKE_SERVICES": services,
            "FAKE_CONFIG_RC": config_rc,
            "FAKE_CONFIG_ERR": "required variable OWNER_ROLE_PASSWORD is missing a value",
            "FAKE_STAMP_REREAD_RC": stamp_reread_rc,
            **(answers or {}),
        }
        given.setdefault("FAKE_PINNED_ENV", f"PG_MAJOR={given['FAKE_PINNED_MAJOR']}")
        make_clusters(self.root, major=given["FAKE_SERVER_MAJOR"], stamped=stamped)
        (self.bin_dir / _FAKE_ANSWERS).write_text(
            "".join(f"export {key}={shlex.quote(value)}\n" for key, value in given.items()),
            encoding="utf-8",
        )
        script = script or self.script
        if settings_file:
            _write_settings(script, self.settings(settings))
        if args is None and rollback is not None:
            args = ["--rollback", rollback] + (["--dry-run"] if dry_run else [])
        elif args is None:
            args = []
            if dry_run:
                args.append("--dry-run")
            if not pull_latest:
                args.append(target)
        return self._start([str(script), *args], environment or {})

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


def _stopped_while_it_stalls(stack, *, at: tuple[str, ...] = ("stalled",),
                             **kwargs) -> subprocess.CompletedProcess:
    """A run stopped at the call its answers make stall, with every program it started, as
    stopping its unit stops it.

    Args:
        stack: The stack.
        at: The stub's lines to stop it at, in order, a signal each: ``stalled``, a call that
            goes on until it is stopped, and ``paused``, one that takes a second.
        **kwargs: The run's, as ``stack.run`` takes them.

    Returns:
        The run, ended.
    """
    def start(command, environment):
        """Start the run in a group of its own, stop it at each line, and return it ended."""
        # Pylint: ``consider-using-with`` -- the run is signalled while it goes on.
        # pylint: disable-next=consider-using-with
        run = subprocess.Popen(command, env={**os.environ, **environment}, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=True)
        until = time.monotonic() + 30
        for line in at:
            while f"{line}\n" not in stack.log.read_text(encoding="utf-8"):
                assert time.monotonic() < until and run.poll() is None, stack.invocations
                time.sleep(0.05)
            os.killpg(run.pid, signal.SIGTERM)
        out, err = run.communicate(timeout=30)
        return subprocess.CompletedProcess(command, run.returncode, out, err)

    # Pylint: ``protected-access`` -- how the stack starts a run is what this replaces.
    # pylint: disable-next=protected-access
    usual, stack._start = stack._start, start
    try:
        return stack.run(**kwargs)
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
    assert stack.dumps == [], _said(result, calls)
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
_MIGRATION_BEARING = {
    "old_migrations": "0001_a.py\n",
    "new_migrations": "0001_a.py\n0002_b.py\n0003_c.py\n",
    "stamped": "0001",
    "stamped_after": "0003",
}


#: A pure digest revert: identical migration sets, so the stamp cannot move.
_NO_MIGRATIONS = {
    "old_migrations": "0001_a.py\n0002_b.py\n",
    "new_migrations": "0001_a.py\n0002_b.py\n",
    "stamped": "0002",
}


#: A DOWNGRADE: the target is older than the database.  It adds nothing, so
#: the retired "does this release add migrations" test called it safe -- while
#: it is precisely the image that cannot resolve today's schema.
_DOWNGRADE = {
    "old_migrations": "0001_a.py\n0002_b.py\n0003_c.py\n",
    "new_migrations": "0001_a.py\n",
    "stamped": "0003",
}


#: A migration-bearing release whose deploy's step 3 ROLLED BACK (plan step balance:X-cv):
#: its migrations, seed and audit-trigger check are one transaction, so the stamp is unmoved.
_STEP_3_ROLLED_BACK = {
    "old_migrations": "0001_a.py\n",
    "new_migrations": "0001_a.py\n0002_b.py\n",
    "stamped": "0001",
    "stamped_after": "0001",
}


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
    log = stack.root / "cosign.log"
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
