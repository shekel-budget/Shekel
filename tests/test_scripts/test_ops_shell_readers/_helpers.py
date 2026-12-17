"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_scripts/test_ops_shell_readers.py``, moved verbatim by ``tools/split``.
"""

from __future__ import annotations

import gzip
import subprocess
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from tests._repo_root import REPO_ROOT
from tests.test_scripts._shell import (
    docker_stub,
    every_function_text,
    function_text,
    run_bash,
    section_text,
    trap_line,
)


_CONTAINER_LIB = REPO_ROOT / "scripts" / "_container_lib.sh"


_BACKUP_LIB = REPO_ROOT / "scripts" / "_backup_lib.sh"


_RECONCILE = REPO_ROOT / "scripts" / "reconcile_prod_to_canonical.sh"


_RESTORE = REPO_ROOT / "scripts" / "restore.sh"


#: The compose files the reconcile copies into production (its step 7).
_RECONCILED_COMPOSE = (
    REPO_ROOT / "docker-compose.yml",
    REPO_ROOT / "deploy" / "docker-compose.prod.yml",
)


def _fake_docker(bin_dir: Path, *, stdout: str, status: int) -> Path:
    """Install a ``docker`` stub that prints *stdout* and exits *status*.

    Every invocation's arguments are appended to ``docker.log`` beside it.

    Args:
        bin_dir: Directory placed first on ``PATH``.
        stdout: What the stub prints, verbatim.
        status: The stub's exit status.

    Returns:
        The invocation log's path.
    """
    bin_dir.mkdir(exist_ok=True)
    log = bin_dir / "docker.log"
    answer = bin_dir / "docker.out"
    answer.write_text(stdout, encoding="utf-8")
    stub = bin_dir / "docker"
    stub.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env bash
        printf '%s\\n' "$*" >>'{log}'
        cat '{answer}'
        exit {status}
        """), encoding="utf-8")
    stub.chmod(0o755)
    return log


#: The compose labels the stub's app container carries, as ``docker compose``
#: stamps them: its project, directory, files and service.
_LABELS = {
    "project": "probe-project",
    "project.working_dir": "/stacks/probe",
    "project.config_files": (
        "/stacks/probe/docker-compose.yml,"
        "/stacks/probe/docker-compose.override.yml"
    ),
    "service": "app",
}


#: The start ``restore.sh`` runs for :data:`_LABELS`, as the stub logs it.
_START = (
    "compose --project-name probe-project --project-directory /stacks/probe"
    " --file /stacks/probe/docker-compose.yml"
    " --file /stacks/probe/docker-compose.override.yml up --pull never -d app"
)


#: The database container's provisioning script, where the compose files
#: mount it (``deploy/postgres/provision_roles.sh``).
_PROVISION_ROLES = "/docker-entrypoint-initdb.d/10-provision-roles.sh"


#: The prerequisite check of that script, as the stub logs it.
_HOOK_CHECK = (
    'exec probe-db sh -c test -f "$1" && test -x "$1" sh ' + _PROVISION_ROLES
)


#: The hand-over, as the stub logs it, for the default database name.
_HAND_OVER = f"exec --env POSTGRES_DB=shekel probe-db {_PROVISION_ROLES}"


#: What the stub's ``pg_restore`` writes for a pre-deploy dump: a stand-in for
#: the dump as SQL.
_DUMP_SQL = "SELECT 'the dump as SQL';\n"


@dataclass(frozen=True)
class _AppContainer:
    """The app container as the stub ``docker`` reports it.

    By default it exists, carries :data:`_LABELS`, has no healthcheck and
    runs.  The stub tells no container apart by its running-check, so the
    database container's is answered with *running* and *status* too.

    Attributes:
        exists: Whether docker finds it.
        labels: Its compose labels, by key; a key left out is a label it
            lacks, which docker prints as empty.
        health: What the ``{{.State.Health.Status}}`` inspect prints, or
            ``None`` for no healthcheck (that inspect fails, so
            ``start_app`` reads ``none``).
        running: What the ``{{.State.Running}}`` inspect prints.
        status: That inspect's exit status.
    """

    exists: bool = True
    labels: dict[str, str] = field(default_factory=lambda: dict(_LABELS))
    health: str | None = None
    running: str = "true\n"
    status: int = 0


def _restore_stub(bin_dir: Path, *, app: _AppContainer = _AppContainer(),
                  failing: frozenset[str] = frozenset()) -> Path:
    """Install the ``docker`` and ``sleep`` stubs the restore meets.

    The app container is *app*.  Each step named in *failing* exits 1:
    ``hook-check`` (the provisioning script's prerequisite check),
    ``config`` (the compose project's parse), ``decode`` (a pre-deploy
    dump's ``pg_restore -f /dev/null``), ``safety-dump`` (the ``pg_dump`` of
    the current database), ``dump-sql`` (the pre-deploy dump's ``pg_restore``
    writing it as SQL, which prints :data:`_DUMP_SQL` first, as one cut
    short does), ``restore`` (the restore's ``psql``), ``hand-over`` and
    ``up``.  What the restore's ``psql`` reads is kept in ``psql.in`` beside
    *bin_dir*.  Every other call exits 0 and prints nothing.  ``sleep``
    returns at once, so thirty retries cost nothing.  The logs and the
    labels are :func:`docker_stub`'s.

    Args:
        bin_dir: Directory placed first on ``PATH``.
        app: The app container docker reports.
        failing: The steps whose call exits 1.

    Returns:
        The invocation log's path.
    """
    (bin_dir.parent / "health.out").write_text(app.health or "", encoding="utf-8")
    (bin_dir.parent / "dump.sql").write_text(_DUMP_SQL, encoding="utf-8")
    (bin_dir.parent / "running.out").write_text(app.running, encoding="utf-8")
    health_arm = (
        "exit 1" if app.health is None
        else f"cat '{bin_dir.parent}/health.out'; exit 0"
    )

    def outcome(step: str) -> str:
        """The stub's exit for *step*'s call."""
        return "exit 1" if step in failing else "exit 0"

    return docker_stub(bin_dir, labels=app.labels, arms=f"""
        *State.Health.Status*) {health_arm} ;;
        *State.Running*) cat '{bin_dir.parent}/running.out'; exit {app.status} ;;
        "inspect probe-app") {"exit 0" if app.exists else "exit 1"} ;;
        "exec probe-db sh -c "*) {outcome("hook-check")} ;;
        "exec --env "*) {outcome("hand-over")} ;;
        "exec probe-db pg_dump "*) {outcome("safety-dump")} ;;
        "exec -i probe-db pg_restore -f /dev/null") cat >/dev/null; {outcome("decode")} ;;
        "exec -i probe-db pg_restore "*)
            cat >/dev/null; cat '{bin_dir.parent}/dump.sql'; {outcome("dump-sql")} ;;
        "exec -i probe-db psql "*)
            cat >>'{bin_dir.parent}/psql.in'; {outcome("restore")} ;;
        "exec -i "*) cat >/dev/null; {outcome("restore")} ;;
        "compose "*" config --quiet") {outcome("config")} ;;
        "compose "*" up "*) {outcome("up")} ;;
        """)


#: The restore's configuration block, read from its text: the probe names a
#: program sets before it keep their values, as an exported one would.
_RESTORE_CONFIG = section_text(
    _RESTORE, "# ── Configuration", "# ── Functions",
)


def _restore_functions(tmp_path: Path, program: str, *args: str,
                       **stub) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Run *program* with the restore's configuration and functions defined.

    The probe containers are ``probe-db`` and ``probe-app``; the stub is
    :func:`_restore_stub`'s, given *stub*.

    Args:
        tmp_path: pytest's per-test temporary directory.
        program: Bash source run after the definitions, its inputs ``$1`` ...
        args: Its positional parameters.
        **stub: :func:`_restore_stub`'s keyword arguments.

    Returns:
        The completed process and the docker stub's invocation log, a line
        per call.
    """
    log = _restore_stub(tmp_path / "bin", **stub)
    result = run_bash(
        'source "$1"; DB_CONTAINER=probe-db; APP_CONTAINER=probe-app; '
        'eval "$2"; eval "$3"; shift 3\n' + program,
        str(_BACKUP_LIB), _RESTORE_CONFIG, every_function_text(_RESTORE),
        *args, path_prefix=tmp_path / "bin",
    )
    return result, log.read_text(encoding="utf-8").splitlines()


#: A pre-deploy dump's name, as ``shekel-deploy``'s ``take_dump`` makes it.
_PREDEPLOY_DUMP = "shekel_prod_predeploy_bbbbbbbbbbbb_20261114_120000.dump"


def _restore_main(tmp_path: Path, *, safety_dump: bool = False,
                  predeploy: bool = False, skip_confirm: bool = True,
                  dump_dir: Path | None = None, **stub,
                  ) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Run the restore's ``main`` from its text, with its exit trap armed.

    The backup is a real ``.sql.gz``, so the artifact's validation runs for
    real; or, for *predeploy*, a pre-deploy dump named as ``shekel-deploy``
    names one (:data:`_PREDEPLOY_DUMP`), whose decode is the stub's.
    ``--skip-confirm`` answers the prompt, unless *skip_confirm* is false: the
    prompt is then printed and reads no answer.  The safety dump is skipped
    unless *safety_dump*, and is then written in *dump_dir*.

    Args:
        tmp_path: pytest's per-test temporary directory.
        safety_dump: Whether the safety dump is taken.
        predeploy: Whether the artifact is a pre-deploy dump.
        skip_confirm: Whether ``--skip-confirm`` is passed.
        dump_dir: ``BACKUP_LOCAL_DIR``; ``dumps`` under *tmp_path*, which
            does not exist yet, when not given.
        **stub: :func:`_restore_stub`'s keyword arguments.

    Returns:
        The completed process and the docker stub's log, a line per call.
    """
    if predeploy:
        backup = tmp_path / _PREDEPLOY_DUMP
        backup.write_bytes(b"PGDMP stand-in")
    else:
        backup = tmp_path / "shekel_backup_20261112_020000.sql.gz"
        backup.write_bytes(gzip.compress(b"SELECT 1;\n"))
    flags = (["--skip-confirm"] if skip_confirm else []) + (
        [] if safety_dump else ["--skip-safety-dump"])
    return _restore_functions(
        tmp_path, 'BACKUP_LOCAL_DIR="$1"; eval "$2"; shift 2; main "$@"',
        str(dump_dir or tmp_path / "dumps"), trap_line(_RESTORE), *flags, str(backup),
        **stub,
    )


def _extract_env_value(env_file_text: str | None, key: str, tmp_path: Path,
                       ) -> subprocess.CompletedProcess:
    """Run reconcile's ``extract_env_value`` against a temporary ``.env``.

    Args:
        env_file_text: The ``.env`` to write, or ``None`` for no file.
        key: The key asked for.
        tmp_path: The temporary ``PROD_ROOT``.

    Returns:
        The completed process.
    """
    if env_file_text is not None:
        (tmp_path / ".env").write_text(env_file_text, encoding="utf-8")
    return run_bash(
        'PROD_ROOT="$1"; eval "$2"; value=$(extract_env_value "$3"); '
        'printf "%s" "$value"',
        str(tmp_path), function_text(_RECONCILE, "extract_env_value"), key,
    )


def _strings(node: object) -> list[str]:
    """Every string a parsed YAML document holds, its keys' and its values',
    at any depth.

    Args:
        node: A parsed document, or any node within one.

    Returns:
        The strings, in no promised order.
    """
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for key, value in node.items() for s in (*_strings(key), *_strings(value))]
    if isinstance(node, list):
        return [s for item in node for s in _strings(item)]
    return []
