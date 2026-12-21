"""The helpers and constants every part of this package shares, first the module-level helpers of
``tests/test_deploy/test_shekel_deploy_behaviour.py``, moved by ``tools/split``.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import shlex
import shutil
import subprocess
import textwrap

from tests._repo_root import REPO_ROOT
# The script and the functions it sources, from the one module that reads the repository the
# script names.
from tests.test_deploy._repository import (
    DEPLOY_LAUNCHER as _DEPLOY_LAUNCHER, DEPLOY_LIB as _DEPLOY_LIB,
    DEPLOY_SCRIPT as _DEPLOY_SCRIPT, image_address,
)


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


#: What a readable ``pg_dump -Fc`` archive starts with.  The stub writes it and
#: the stub's ``pg_restore -l`` requires it, so "the dump is validated before
#: it is renamed into place" becomes an observable fact rather than a claim.
_DUMP_MAGIC = "PGDMP-FAKE"


#: The terminator only a COMPLETE archive carries.
_DUMP_END = "ENDOFARCHIVE"


#: The file beside the stub ``docker`` that holds its scripted answers, one ``export FAKE_*=``
#: line each, written by :meth:`_Stack.run` before each run.
_FAKE_ANSWERS = "fake_answers.sh"


#: The tree each stack runs: the script and the two files it loads, laid out as an installed
#: tree lays them out (the script's header, "Where it runs"), the launcher production starts it
#: through, the emergency command's entry (:data:`_TREE_LINKS`), and the settings file the stack
#: writes beside the script.  The restore the script's refusals name is the tree's own, which the
#: tests read and never run, so it is named and never copied.
_TREE_FILES = {
    pathlib.Path("deploy") / "shekel-deploy.sh": _DEPLOY_SCRIPT,
    pathlib.Path("deploy") / "_shekel_deploy_lib.sh": _DEPLOY_LIB,
    pathlib.Path("deploy") / "shekel-deploy-launcher.sh": _DEPLOY_LAUNCHER,
    pathlib.Path("scripts") / "_container_lib.sh": REPO_ROOT / "scripts" / "_container_lib.sh",
}


#: The links an installed tree holds, by what each points to, as the repository holds them: the
#: emergency command's entry, the deploy started by another name (the script's header, "The
#: signature check is not an option").
_TREE_LINKS = {
    pathlib.Path("deploy") / "shekel-deploy-unchecked.sh": pathlib.Path("shekel-deploy.sh"),
}


def _write_tree(root: pathlib.Path, *, leave_out: tuple[pathlib.Path, ...] = ()) -> pathlib.Path:
    """Copy the deploy's files and links into a tree at *root*, laid out as production's is
    installed.

    Args:
        root: The tree's folder, made here.
        leave_out: The files, as :data:`_TREE_FILES` names them, the tree does not get.

    Returns:
        The tree's copy of the script.
    """
    for relative, source in _TREE_FILES.items():
        if relative in leave_out:
            continue
        copy = root / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, copy)
    for relative, target in _TREE_LINKS.items():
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


def _write_fake_docker(bin_dir: pathlib.Path) -> None:
    """Install a scripted ``docker`` stub onto a PATH directory.

    Args:
        bin_dir: Directory placed first on ``PATH`` for the run.
    """
    stub = bin_dir / "docker"
    stub.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env bash
        # Scripted stand-in for the docker CLI.  Every invocation is logged so
        # the test can assert ORDER; behaviour is driven by FAKE_* variables,
        # read from the file beside it, since the deploy hands the programs it
        # runs none of its caller's environment.  The environment it was handed
        # is logged first, two lines a call, its variables' names and then
        # PATH's and HOME's values, before that file adds to it.
        {{
            env -0 | tr '\\0' '\\n' | grep -o '^[^=]*=' | tr -d '=' | LC_ALL=C sort | tr '\\n' ' '
            printf '\\nPATH=%s HOME=%s\\n' "${{PATH-}}" "${{HOME-}}"
        }} >>"${{BASH_SOURCE[0]%/*}}/../docker-env.log"
        . "${{BASH_SOURCE[0]%/*}}/{_FAKE_ANSWERS}"
        # `compose config` reads the compose files and starts nothing, so it is
        # logged apart: a line that begins `compose` can start a container.
        if [ "$1 ${{2-}}" = "compose config" ]; then
            printf 'files-read: %s\\n' "$*" >>"$FAKE_LOG"
            [ "$FAKE_CONFIG_RC" != "0" ] && {{
                printf 'fake compose: %s\\n' "$FAKE_CONFIG_ERR" >&2
                exit "$FAKE_CONFIG_RC"
            }}
            printf 'files-read-in: %s\\n' "$PWD" >>"$FAKE_LOG"
            printf '%s' "$FAKE_SERVICES"
            exit 0
        fi
        printf '%s\\n' "$*" >>"$FAKE_LOG"

        # An image is named by its full reference, and the daemon tells the
        # images it HOLDS (FAKE_HELD_FILE, one reference a line) from those a
        # registry SERVES (FAKE_SERVED_FILE).  The pin's image is held and, at
        # an address that serves it no longer, not served.
        named() {{
            # The reference a call names: its one argument holding a digest.
            local arg
            for arg in "$@"; do
                case "$arg" in *@sha256:*) printf '%s\\n' "$arg"; return 0 ;; esac
            done
            return 1
        }}
        held() {{ grep -qxF -- "$1" "$FAKE_HELD_FILE"; }}
        served() {{ grep -qxF -- "$1" "$FAKE_SERVED_FILE"; }}
        # An image's ID, as _image_id derives it: unlike its reference.
        image_id() {{
            printf 'sha256:%s\\n' "$(printf '%s' "$1" | sha256sum | cut -d' ' -f1)"
        }}
        # The image a container runs: what the last `up` after the deploy's
        # own started, once one has, written beside this stub; before then
        # what the deploy's own `up` left, FAKE_CONTAINER_IMAGE_ID for the app
        # and FAKE_MIGRATE_IMAGE_ID for the migrate container.
        running() {{
            local role=app answer="$FAKE_CONTAINER_IMAGE_ID"
            if [ "$1" = "$FAKE_MIGRATE_CONTAINER" ]; then
                role=migrate
                answer="$FAKE_MIGRATE_IMAGE_ID"
            fi
            if [ -f "${{BASH_SOURCE[0]%/*}}/../running-$role" ]; then
                cat "${{BASH_SOURCE[0]%/*}}/../running-$role"
            else
                printf '%s\\n' "$answer"
            fi
        }}

        case "$1" in
        info) exit 0 ;;
        pull)
            # `docker pull -q <ref>`: only a reference a registry serves
            # pulls, and pulling it puts it among the images held.
            ref="${{!#}}"
            if ! served "$ref"; then
                printf 'Error response from daemon: %s: denied\\n' "$ref" >&2
                exit 1
            fi
            printf '%s\\n' "$ref" >>"$FAKE_HELD_FILE"
            exit 0
            ;;
        image)
            # `docker image inspect --format {{{{.Id}}}} <ref>`: a held
            # image's ID, the target's FAKE_TARGET_IMAGE_ID (an empty one
            # models one that cannot be read), refused in docker's words for
            # one the daemon does not hold, or resolving :latest to its
            # digests.
            for arg in "$@"; do
                if [ "$arg" = '{{{{.Id}}}}' ]; then
                    ref=$(named "$@") || exit 1
                    if ! held "$ref"; then
                        printf 'Error response from daemon: No such image: %s\\n' "$ref" >&2
                        exit 1
                    fi
                    if [ "$ref" != "$FAKE_NEW_REF" ]; then
                        image_id "$ref"
                        exit 0
                    fi
                    [ -z "$FAKE_TARGET_IMAGE_ID" ] && exit 1
                    printf '%s\\n' "$FAKE_TARGET_IMAGE_ID"
                    exit 0
                fi
            done
            # :latest's RepoDigests, from a FILE like the listings: the
            # regression's list outgrows an environment string.
            # FAKE_IMAGE_INSPECT_RC models an inspect that fails.
            [ "$FAKE_IMAGE_INSPECT_RC" != "0" ] && exit "$FAKE_IMAGE_INSPECT_RC"
            cat "$FAKE_REPO_DIGESTS_FILE"
            exit 0
            ;;
        run)
            # The pre-flight's two questions of the image the WHOLE
            # reference names: whether it holds the migrate service's
            # entrypoint, and its migrations, one line per file, read from a
            # FILE, since the regression's listing is larger than one
            # environment string may be (128 KiB, MAX_ARG_STRLEN).  docker
            # runs the copy it holds, pulls one a registry serves, and finds
            # nothing else.
            ref=$(named "$@") || exit 125
            if ! held "$ref"; then
                if ! served "$ref"; then
                    printf "Unable to find image '%s' locally: denied\\n" "$ref" >&2
                    exit 125
                fi
                printf '%s\\n' "$ref" >>"$FAKE_HELD_FILE"
            fi
            # Whether the image holds the migrate service's entrypoint
            # (FAKE_OLD_LAYOUT_RC, FAKE_NEW_LAYOUT_RC: 0 it does, 1 it does
            # not, else docker failing).
            case "$*" in
            *owner_entrypoint*)
                case "$ref" in
                "$FAKE_OLD_REF") exit "$FAKE_OLD_LAYOUT_RC" ;;
                "$FAKE_NEW_REF") exit "$FAKE_NEW_LAYOUT_RC" ;;
                esac
                printf 'stub: no layout for %s\\n' "$ref" >&2
                exit 125
                ;;
            esac
            case "$ref" in
            "$FAKE_OLD_REF") cat "$FAKE_OLD_MIGRATIONS_FILE" ;;
            "$FAKE_NEW_REF") cat "$FAKE_NEW_MIGRATIONS_FILE" ;;
            *)
                printf 'stub: no listing for %s\\n' "$ref" >&2
                exit 1
                ;;
            esac
            exit 0
            ;;
        inspect)
            # The db running-check, the health poll, and the image ID a
            # container runs (`running`; an empty one models no container).
            for arg in "$@"; do
                case "$arg" in
                *State.Running*)
                    # The migrate container's running-check: whether a
                    # deploy is still running there.
                    if [ "${{@: -1}}" = "$FAKE_MIGRATE_CONTAINER" ]; then
                        printf '%s\\n' "$FAKE_MIGRATE_RUNNING"
                        exit 0
                    fi
                    # FAKE_DB_INSPECT_RC models a container docker cannot find.
                    [ "$FAKE_DB_INSPECT_RC" != "0" ] && exit "$FAKE_DB_INSPECT_RC"
                    printf '%s\\n' "$FAKE_DB_RUNNING"
                    exit 0
                    ;;
                *State.Health*)  printf '%s\\n' "$FAKE_HEALTH";     exit 0 ;;
                '{{{{.Image}}}}')
                    image=$(running "${{@: -1}}")
                    [ -z "$image" ] && exit 1
                    printf '%s\\n' "$image"
                    exit 0
                    ;;
                esac
            done
            exit 0
            ;;
        stop)
            # Stopping the failed container before the stamp is re-read
            # (plan step balance:X-cv).  FAKE_STOP_RC models a daemon that
            # refuses, and FAKE_MIGRATE_STOP_RC one that refuses the migrate
            # container.
            [ "$2" = "$FAKE_MIGRATE_CONTAINER" ] && exit "$FAKE_MIGRATE_STOP_RC"
            exit "$FAKE_STOP_RC"
            ;;
        exec)
            for arg in "$@"; do
                case "$arg" in
                psql)
                    # public.alembic_version.  The stamp ADVANCES once the
                    # deploy has run, which is what a migration at the
                    # deploy's step 3 does and what makes the post-failure
                    # re-read mean something.  FAKE_STAMP_REREAD_RC models a
                    # re-read that fails (finding BAL-535).
                    if grep -q '^compose' "$FAKE_LOG"; then
                        [ "$FAKE_STAMP_REREAD_RC" != "0" ] && exit "$FAKE_STAMP_REREAD_RC"
                        printf '%s\\n' "$FAKE_STAMPED_AFTER"
                    else
                        printf '%s\\n' "$FAKE_STAMPED"
                    fi
                    exit 0
                    ;;
                pg_dump)
                    [ "$FAKE_PGDUMP_RC" != "0" ] && {{
                        printf 'fake pg_dump: %s\\n' "$FAKE_PGDUMP_ERR" >&2
                        exit "$FAKE_PGDUMP_RC"
                    }}
                    # What the backup directory holds while the archive is
                    # written: only a .part file, or a Ctrl-C here would
                    # leave a truncated dump wearing a valid name.
                    saw=$(ls -A "$FAKE_BACKUP_DIR")
                    printf 'pg_dump-saw %s\\n' "${{saw//$'\\n'/ }}" >>"$FAKE_LOG"
                    # A truncated archive keeps the header (so a TOC-only
                    # read still succeeds) and loses the terminator.
                    if [ "$FAKE_DUMP_TRUNCATED" = "1" ]; then
                        printf '{_DUMP_MAGIC}|payl'
                    else
                        printf '{_DUMP_MAGIC}|payload|{_DUMP_END}'
                    fi
                    exit 0
                    ;;
                pg_restore)
                    # -l reads only the table of contents; -f decodes every
                    # data block.  Modelled separately ON PURPOSE: measured on
                    # a real archive, -l accepts a 99%-truncated dump, so a
                    # script that validated with -l would rename a corrupt
                    # artifact into place and the test must be able to see it.
                    body=$(cat)
                    for a in "$@"; do
                        if [ "$a" = "-l" ]; then
                            case "$body" in
                            {_DUMP_MAGIC}*) exit 0 ;;
                            *) exit 1 ;;
                            esac
                        fi
                    done
                    case "$body" in
                    *{_DUMP_END}) exit 0 ;;
                    *) exit 1 ;;
                    esac
                    ;;
                esac
            done
            exit 0
            ;;
        logs)
            # The failed containers' logs, which the script saves beside the
            # dump before a re-pin recreates them (plan step balance:X-cv).
            # FAKE_LOGS_RC and FAKE_MIGRATE_LOGS_RC model a container with
            # none.
            if [ "$2" = "$FAKE_MIGRATE_CONTAINER" ]; then
                [ "$FAKE_MIGRATE_LOGS_RC" != "0" ] && exit "$FAKE_MIGRATE_LOGS_RC"
                printf '%s\\n' "$FAKE_MIGRATE_LOG"
                exit 0
            fi
            [ "$FAKE_LOGS_RC" != "0" ] && exit "$FAKE_LOGS_RC"
            printf '%s\\n' "$FAKE_CONTAINER_LOG"
            exit 0
            ;;
        compose)
            # Record whether a dump already existed when the deploy ran.
            if compgen -G "$FAKE_BACKUP_DIR/*.dump" >/dev/null; then
                printf 'compose-saw-dump\\n' >>"$FAKE_LOG"
            else
                printf 'compose-saw-NO-dump\\n' >>"$FAKE_LOG"
            fi
            # The deploy's own `up` exits FAKE_COMPOSE_RC and leaves what
            # `running` answers first.  A later one, the re-pin's, exits
            # FAKE_REPIN_COMPOSE_RC and, when it succeeds, starts the image
            # .env pins, or FAKE_REPIN_IMAGE_ID's when that is set, in both
            # containers.
            if [ "$(grep -c '^compose up' "$FAKE_LOG")" -le 1 ]; then
                exit "$FAKE_COMPOSE_RC"
            fi
            [ "$FAKE_REPIN_COMPOSE_RC" != "0" ] && exit "$FAKE_REPIN_COMPOSE_RC"
            image="$FAKE_REPIN_IMAGE_ID"
            if [ -z "$image" ]; then
                image=$(image_id "$(sed -n 's/^SHEKEL_IMAGE=//p' "$FAKE_ENV_FILE")")
            fi
            for role in app migrate; do
                printf '%s\\n' "$image" >"${{BASH_SOURCE[0]%/*}}/../running-$role"
            done
            exit 0
            ;;
        esac
        exit 0
        """), encoding="utf-8")
    stub.chmod(0o755)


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
        self.restore_script = self.tree / "scripts" / "restore.sh"
        self.env_file = self.shekel_dir / ".env"
        self.env_file.write_text(f"SHEKEL_IMAGE={_OLD}\n", encoding="utf-8")
        self.env_file.chmod(0o600)
        self.log = tmp_path / "docker.log"
        self.log.write_text("", encoding="utf-8")
        #: Root's record of checked versions, in a folder of its own, which a run writes into.
        self.record_file = tmp_path / "record" / "checked-versions"
        self.record_file.parent.mkdir()
        _write_fake_docker(self.bin_dir)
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

    def settings(self, overrides: dict[str, str] | None = None) -> dict[str, str]:
        """The settings a run of this stack writes: every value naming something on the machine
        the stack's, every program its stub, then *overrides*.

        Args:
            overrides: Settings replacing or joining the stack's.

        Returns:
            The settings, by key.
        """
        return {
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
            "SHEKEL_CHECKED_VERSIONS": str(self.record_file),
            **(overrides or {}),
        }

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
            target_image_id: str | None = None,
            repin_compose_rc: str = "0",
            repin_image_id: str = "",
            stop_rc: str = "0",
            stamp_reread_rc: str = "0",
            pull_latest: bool = False,
            repo_digests: str | None = None,
            served: list[str] | None = None,
            held: list[str] | None = None,
            rollback: str | None = None,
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
            script: pathlib.Path | None = None,
            args: list[str] | None = None,
            settings: dict[str, str] | None = None,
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
            target_image_id: The pulled target's image ID; ``""`` for one
                that cannot be read.  Defaults to the TARGET's.
            repin_compose_rc: Exit status for every later ``docker compose
                up``, a re-pin's.
            repin_image_id: The image ID both containers run after a later
                ``up`` that succeeds; defaults to that of the reference
                ``.env`` then pins.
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
                pin, and the *rollback* target beside it.  No registry serves
                the pin.
            rollback: A full reference to return to, the target in place of
                *target*: passed as ``--rollback`` (then ``--dry-run`` per
                *dry_run*) when *args* is absent.
            recorded: The references the record of checked versions holds
                when the run starts; defaults to the stack's pin, and the
                *rollback* target beside it, as production's record holds the
                version it runs; ``[]`` for an empty one.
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
            script: The script to run, by its path, so its first line's
                interpreter runs it as production's does; defaults to the
                stack's tree's.  A link runs the tree it resolves to.
            args: The script's arguments, given whole; when absent they are
                ``--dry-run`` per *dry_run*, then *target* unless
                *pull_latest*, or those of a *rollback*.
            settings: Settings joining or replacing the stack's
                (:meth:`settings`) in the file written beside the script,
                unless *settings_file* is False.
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
        target_reference = f"{address}@{target}" if rollback is None else rollback
        digests = self.root / "repo_digests.txt"
        digests.write_text(
            f"{target_reference}\n" if repo_digests is None else repo_digests,
            encoding="utf-8",
        )
        pin = self._pin_line()
        if held is None:
            held = ([] if pin is None else [pin]) + ([] if rollback is None else [rollback])
        if recorded is None:
            recorded = ([] if pin is None else [pin]) + ([] if rollback is None else [rollback])
        self.record_file.write_text(
            "".join(f"{reference}\n" for reference in recorded), encoding="utf-8")
        holding = self.root / "held.txt"
        holding.write_text("".join(f"{reference}\n" for reference in held), encoding="utf-8")
        if served is None:
            served = [] if rollback is not None else [target_reference, f"{address}:latest"]
        serving = self.root / "served.txt"
        serving.write_text(
            "".join(f"{reference}\n" for reference in served), encoding="utf-8",
        )
        for role in ("app", "migrate"):
            (self.root / f"running-{role}").unlink(missing_ok=True)
        container = (
            _image_id(target_reference) if container_image_id is None else container_image_id
        )
        answers = {
            "FAKE_LOG": str(self.log),
            "FAKE_ENV_FILE": str(self.env_file),
            "FAKE_BACKUP_DIR": str(self.backup_dir),
            "FAKE_REPO_DIGESTS_FILE": str(digests),
            "FAKE_HELD_FILE": str(holding),
            "FAKE_SERVED_FILE": str(serving),
            "FAKE_OLD_REF": "" if pin is None else pin,
            "FAKE_NEW_REF": target_reference,
            "FAKE_IMAGE_INSPECT_RC": image_inspect_rc,
            "FAKE_DB_INSPECT_RC": db_inspect_rc,
            "FAKE_OLD_MIGRATIONS_FILE": str(old_listing),
            "FAKE_NEW_MIGRATIONS_FILE": str(new_listing),
            "FAKE_HEALTH": health,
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
        }
        (self.bin_dir / _FAKE_ANSWERS).write_text(
            "".join(f"export {key}={shlex.quote(value)}\n" for key, value in answers.items()),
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
        return subprocess.run(
            [str(script), *args], env={**os.environ, **(environment or {})},
            capture_output=True, text=True, timeout=120, check=False,
        )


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


def _install_cosign(stack, refusal: str | None = None) -> pathlib.Path:
    """Put a stub ``cosign`` where the stack's settings name it, logging each call's arguments.

    Args:
        stack: The stack whose stub it writes or replaces.
        refusal: What it writes to stderr before exiting 1, as cosign refuses a signature;
            None for one it accepts, exiting 0 with :data:`_PAYLOAD` on stdout.

    Returns:
        The log it writes: a line a call, its arguments separated by tabs.
    """
    log = stack.root / "cosign.log"
    answer = (
        f"printf '%s\\n' {shlex.quote(_PAYLOAD)}\nexit 0\n" if refusal is None
        else f"printf '%s\\n' {shlex.quote(refusal)} >&2\nexit 1\n"
    )
    cosign = stack.bin_dir / "cosign"
    cosign.write_text(
        "#!/usr/bin/env bash\n"
        f"(IFS=$'\\t'; printf '%s\\n' \"$*\") >>'{log}'\n" + answer,
        encoding="utf-8",
    )
    cosign.chmod(0o755)
    return log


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
