"""The database's logins and its owner, made by ``deploy/postgres/provision_roles.sh``
inside the database container (ruling#3412, ruling#3413, and ruling#5627 for the exporter's).

Each test starts its own cluster from the image ``docker-compose.yml``'s ``db`` service pins,
run as that service runs it (its user, a read-only root with tmpfs at the paths it writes, no
capabilities, no new privileges), on the daemon's default bridge, with the script mounted as the
image's first-boot hook and the cluster's data in memory, where every throwaway test database
keeps its own (ruling#4660).  The script's two callers are each graded: the first boot,
which runs the hook once while the cluster is made, and an operator's ``docker exec`` of the
same file in the running container.  A login is graded by logging in with its password at the
container's BRIDGE address, as the app and deploy containers reach it over a network: the
image's ``pg_hba.conf`` trusts the socket and loopback with no password at all (initdb's
default; a login at 127.0.0.1 with a wrong password measured accepted, 2026-11-10), and asks a
password of every other address.  The superuser's work runs over the socket, which is how an
operator's run reaches it with no password.

``scripts/restore.sh`` is the script's third caller: it hands a restored database over with the
same file.  One class runs that script whole on a pre-deploy dump, as a failed release's rollback
does (ruling#3675), against the cluster and no app container, which only a real database can
grade: the one transaction that drops the app's schemas before the dump goes in, and its rollback
when the dump is cut short.  ``tests/test_scripts/test_ops_shell_readers/`` grades the rest of
the script against a stub ``docker``.

The last class runs what the deploy then runs as the owner, ``scripts/init_db.sql`` and
``scripts/init_db_role.sql`` (``scripts/deploy.sh``'s first two steps), each as the deploy runs
it, logged in as the owner at the bridge address, so a grant that needs a superuser's right
fails here.

``docker``-marked: ``scripts/test.sh`` deselects them unless asked
(``PYTEST_MARKER_EXPR=docker``), CI runs them, and this package's conftest refuses the system
daemon outside CI.  A cluster that does not start FAILS the test rather than skipping it.
"""
from __future__ import annotations

import contextlib
import gzip
import os
import secrets
import shutil
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import pytest

from tests._repo_root import REPO_ROOT
from tests.test_deploy._compose import hardening_args, service
from tools.ci.deploy_runs import NOT_THE_OWNERS

pytestmark = pytest.mark.docker

#: The db service as ``docker-compose.yml`` declares it.
_DB = service("db")
#: The script under test, as committed.
_SCRIPT = REPO_ROOT / "deploy" / "postgres" / "provision_roles.sh"
#: The deploy's two SQL files, as committed, in the order ``scripts/deploy.sh`` runs them.
_SCHEMAS_SQL = REPO_ROOT / "scripts" / "init_db.sql"
_GRANTS_SQL = REPO_ROOT / "scripts" / "init_db_role.sql"
#: What ``scripts/deploy.sh`` hands psql for each file beyond what every one of its runs takes:
#: the grants run as one transaction (ruling#3534; deploy.sh's side is pinned by
#: ``test_entrypoints.py``, ``test_grants_the_web_login_its_privileges_in_one_transaction``).
_DEPLOY_OPTIONS = {_SCHEMAS_SQL: (), _GRANTS_SQL: ("--single-transaction",)}
#: Where the image runs a first-boot hook from, and where an operator runs the script.
_HOOK = "/docker-entrypoint-initdb.d/10-provision-roles.sh"
#: The superuser and database the service's environment names.
_SUPERUSER = _DB["environment"]["POSTGRES_USER"]
_DATABASE = _DB["environment"]["POSTGRES_DB"]
_OWNER = "shekel_owner"
_APP = "shekel_app"
#: The monitoring exporter's login, and the file its password is mounted as (ruling#5627).
_EXPORTER = "postgres_exporter"
_EXPORTER_FILE = "postgres_exporter_password"
#: How long one docker command may take, a cold pull of the pinned image included.
_DOCKER_TIMEOUT_S = 90
#: How long a started container has to accept a TCP login, its first boot included.
_READY_S = 60.0
#: How long a session the test waits on may take to reach the state it waits for (a grant
#: held open, a file waiting on it): each is a statement or two away, so 30 s is generous.
_AWAIT_S = 30.0
#: How often that wait reads the database.
_POLL_S = 0.2
#: Every login attribute the script pins off, as ``pg_roles`` names them.
_ESCALATING = ("rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls")
#: A schema of every kind of object the app's migrations make, made by the superuser as
#: every database before this script was (the census of 2026-11-10 over a production-shaped
#: database: schemas, tables with their indexes and column sequences, and functions, one of
#: them a trigger's), with a grant to the app login made before the hand-over.
_APP_SHAPED_SCHEMA = f"""
CREATE SCHEMA budget;
CREATE SCHEMA system;
CREATE TABLE public.alembic_version (version_num varchar(32) PRIMARY KEY);
CREATE TABLE budget.accounts (id serial PRIMARY KEY, name text NOT NULL);
CREATE TABLE budget.entries (id integer GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                             account_id integer REFERENCES budget.accounts (id), amount numeric);
CREATE INDEX idx_entries_account ON budget.entries (account_id);
CREATE TABLE system.audit_log (id bigserial PRIMARY KEY, row_data text);
CREATE FUNCTION system.audit_trigger_func() RETURNS trigger LANGUAGE plpgsql AS
    $$BEGIN INSERT INTO system.audit_log (row_data) VALUES (NEW::text); RETURN NEW; END$$;
CREATE TRIGGER audit_entries AFTER INSERT ON budget.entries
    FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func();
CREATE FUNCTION budget.assert_balanced() RETURNS integer LANGUAGE sql AS $$SELECT 1$$;
GRANT USAGE ON SCHEMA budget, system TO {_APP};
GRANT SELECT, INSERT ON budget.accounts, budget.entries TO {_APP};
GRANT SELECT, INSERT ON system.audit_log TO {_APP};
GRANT USAGE ON ALL SEQUENCES IN SCHEMA budget, system TO {_APP};
"""
#: The application name a session that holds a lock for a test connects under (``_holding``).
_BLOCKER = "shekel-test-blocker"
#: A password the script takes and ``passwordcheck``, the server's own module, refuses: letters
#: alone, and over the 16-character floor.
_LETTERS_ONLY = "onlyLettersAndNothingElse"
#: Every membership of another role either login holds, as ``role>login``.
_MEMBERSHIPS = f"""
SELECT string_agg(roleid::regrole || '>' || member::regrole, ',' ORDER BY roleid::regrole::text)
FROM pg_auth_members WHERE member IN ('{_OWNER}'::regrole, '{_APP}'::regrole)
"""
#: Every membership the exporter's login holds, and whether it has the role's rights by it.
_EXPORTER_MEMBERSHIPS = f"""
SELECT string_agg(roleid::regrole || ':' || inherit_option, ',' ORDER BY roleid::regrole::text)
FROM pg_auth_members WHERE member = '{_EXPORTER}'::regrole
"""
#: Memberships granted by hand in each way one can be: by the superuser, of a role that runs
#: programs on the server and of the other login; with the right to grant it on, which the owner
#: then used, so a revoke has to cascade; and by a role of its own, whose grant a revoke that
#: names no grantor leaves standing.
_GRANTED_BY_HAND = f"""
CREATE ROLE helper;
GRANT pg_execute_server_program, {_OWNER} TO {_APP};
GRANT pg_read_all_data TO {_OWNER} WITH ADMIN OPTION;
GRANT pg_monitor TO helper WITH ADMIN OPTION;
SET ROLE {_OWNER};
GRANT pg_read_all_data TO helper;
SET ROLE helper;
GRANT pg_monitor TO {_APP};
"""
#: ``scripts/restore.sh``, as committed, run whole by the restore's class.
_RESTORE = REPO_ROOT / "scripts" / "restore.sh"
#: A pre-deploy dump's name, as ``shekel-deploy``'s ``take_dump`` makes it: the restore tells a
#: pre-deploy dump from a nightly backup by its ``.dump``.
_PREDEPLOY_DUMP = "shekel_prod_predeploy_bbbbbbbbbbbb_20261114_120000.dump"
#: Added to the app-shaped schema for the restore: the two tables its verification counts, which
#: it exits 1 without, the dump's stamp, and an account.
_RESTORE_COUNTED = """
CREATE SCHEMA auth;
CREATE TABLE auth.users (id serial PRIMARY KEY);
CREATE TABLE budget.pay_periods (id serial PRIMARY KEY);
INSERT INTO public.alembic_version (version_num) VALUES ('a');
INSERT INTO budget.accounts (name) VALUES ('Checking');
"""
#: What a failed release's committed migration leaves, written as the owner the migrate service
#: logs in as: a table the dump lacks that references one it holds (finding#3674's case, on
#: which ``pg_restore --clean``'s own ``DROP SCHEMA budget`` refused), the stamp moved on, and a
#: row written since the dump.
_FAILED_RELEASE = """
CREATE TABLE budget.release_table (id integer PRIMARY KEY,
                                   account_id integer REFERENCES budget.accounts (id));
UPDATE public.alembic_version SET version_num = 'b';
INSERT INTO budget.accounts (name) VALUES ('Savings');
"""
#: The stamp, the accounts' names in order, and whether the release's table exists.
_STATE = """
SELECT (SELECT version_num FROM public.alembic_version),
       (SELECT string_agg(name, ',' ORDER BY id) FROM budget.accounts),
       to_regclass('budget.release_table') IS NOT NULL
"""
#: ``_STATE`` as the dump holds it, and as the failed release left it.
_DUMPED_STATE = "a|Checking|f"
_FAILED_STATE = "b|Checking,Savings|t"
#: How much of a dump the cut-short copy keeps: the cut the 2026-11-14 measurement made, which
#: ``pg_restore -l`` passed and the restore's decode check refused.
_KEPT_FRACTION = 0.95
#: A ``docker`` placed first on ``PATH``: it answers the restore's decode check of a dump
#: (``dump_decodes``, ``scripts/_container_lib.sh``: ``docker exec -i <db> pg_restore -f
#: /dev/null``) with yes, its input read and dropped, and runs every other call through the real
#: ``docker``, whose path is formatted in.  It lets a dump cut short reach the restore's
#: transaction, as a dump that changed after its check would.
_DECODE_ANSWERED_YES = """#!/bin/sh
if [ "$1 $2 $4 $5 $6" = "exec -i pg_restore -f /dev/null" ]; then
    cat >/dev/null
    exit 0
fi
exec '{docker}' "$@"
"""


def _password() -> str:
    """A password the script accepts: random, and well over its 16-character floor."""
    return secrets.token_urlsafe(24)


def _docker(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run ``docker`` with ``args``, its output captured; its exit status is the caller's."""
    return subprocess.run(["docker", *args], input=stdin, capture_output=True, text=True,
                          timeout=_DOCKER_TIMEOUT_S, check=False)


@dataclass
class _Cluster:
    """A running cluster: its container, and the host folder mounted at ``/run/secrets``."""

    container: str
    secrets_dir: Path
    address: str

    def superuser(self, sql: str) -> str:
        """Run ``sql`` as the bootstrap superuser over the socket; its tuples-only output.

        Raises:
            AssertionError: when psql exits non-zero, with its error.
        """
        done = _docker("exec", "-i", self.container, "psql", "-U", _SUPERUSER, "-d", _DATABASE,
                       "-v", "ON_ERROR_STOP=1", "--no-psqlrc", "-tAq", stdin=sql)
        assert done.returncode == 0, f"superuser SQL failed: {done.stderr}"
        return done.stdout.strip()

    def login(self, role: str, password: str, sql: str = "SELECT current_user"
              ) -> subprocess.CompletedProcess[str]:
        """Log in as ``role`` with ``password`` at the container's bridge address, where a
        password is asked, and run ``sql``; the completed run."""
        return _docker("exec", "-e", f"PGPASSWORD={password}", self.container, "psql",
                       "-h", self.address, "-U", role, "-d", _DATABASE, "-v", "ON_ERROR_STOP=1",
                       "--no-psqlrc", "-tAqc", sql)

    def file_command(self, role: str, password: str, sql_file: Path) -> list[str]:
        """``docker``'s arguments to log in as ``role`` with ``password`` at the bridge address
        and run the deploy's ``sql_file``, read from standard input, as ``scripts/deploy.sh``
        runs it: stopping at its first error, with that file's options."""
        return ["exec", "-i", "-e", f"PGPASSWORD={password}", self.container, "psql",
                "-h", self.address, "-U", role, "-d", _DATABASE, "-v", "ON_ERROR_STOP=1",
                "--no-psqlrc", "-q", *_DEPLOY_OPTIONS[sql_file], "-f", "-"]

    def run_file(self, role: str, password: str, sql_file: Path
                 ) -> subprocess.CompletedProcess[str]:
        """Log in as ``role`` with ``password`` at the bridge address and run the deploy's
        ``sql_file`` as ``scripts/deploy.sh`` runs it."""
        return _docker(*self.file_command(role, password, sql_file),
                       stdin=sql_file.read_text(encoding="utf-8"))

    def log(self) -> str:
        """Everything the container has logged, the server's own log."""
        done = _docker("logs", self.container)
        assert done.returncode == 0, done.stderr
        return done.stdout + done.stderr

    def provision(self, *env: str) -> subprocess.CompletedProcess[str]:
        """Run the script as an operator does, in the running container, with ``env``'s
        ``NAME=value`` pairs added to the container's environment for that run."""
        flags = [flag for pair in env for flag in ("-e", pair)]
        return _docker("exec", *flags, self.container, _HOOK)


def _write_secret(path: Path, text: str) -> None:
    """Write ``text`` to the secret file ``path``, 0644 as production's password files are, so
    the container's user reads it."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o644)


def _secrets_folder(tmp_path: Path, files: dict[str, str] | None) -> Path:
    """The host folder a cluster mounts at ``/run/secrets``, made in ``tmp_path`` and holding
    ``files``, name to text."""
    folder = tmp_path / "secrets"
    folder.mkdir(mode=0o755)
    for name, text in (files or {}).items():
        _write_secret(folder / name, text)
    return folder


def _run_args(name: str, secrets_dir: Path, env: dict[str, str]) -> list[str]:
    """``docker run``'s arguments for the db service named ``name``: its image, user,
    read-only root with its tmpfs mounts, dropped capabilities and security options, its data
    in memory, ``secrets_dir`` at ``/run/secrets`` and the script as its hook."""
    args = ["run", "-d", "--name", name, "--user", _DB["user"], *hardening_args(_DB)]
    # A tmpfs where the service mounts its named volume, the image's declared VOLUME, so no
    # page and no sync of a test's cluster reaches the disk production shares
    # (ruling#4660).  A tmpfs takes the mode of the image's directory it covers, here 1777, so the
    # service's user makes its data directory in it.
    args += ["--mount", "type=tmpfs,dst=/var/lib/postgresql"]
    args += ["-v", f"{secrets_dir}:/run/secrets:ro", "-v", f"{_SCRIPT}:{_HOOK}:ro"]
    for key, value in {"POSTGRES_USER": _SUPERUSER, "POSTGRES_DB": _DATABASE,
                       "POSTGRES_PASSWORD": _password(), **env}.items():
        args += ["-e", f"{key}={value}"]
    return [*args, _DB["image"]]


@contextlib.contextmanager
def _started(tmp_path: Path, *, files: dict[str, str] | None = None, **env: str
             ) -> Iterator[_Cluster]:
    """A cluster started with ``env`` added to the service's environment and ``files``, name to
    text, mounted at ``/run/secrets``, once it accepts a TCP connection; removed afterwards.

    Raises:
        AssertionError: when the container will not start, or stops or never accepts a
            connection, with its log.
    """
    name = f"shekel-test-provision-{secrets.token_hex(4)}"
    secrets_dir = _secrets_folder(tmp_path, files)
    started = _docker(*_run_args(name, secrets_dir, env))
    try:
        assert started.returncode == 0, f"docker run failed: {started.stderr}"
        _wait_ready(name)
        address = _docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}"
                          "{{end}}", name).stdout.strip()
        assert address, f"{name} has no bridge address"
        yield _Cluster(name, secrets_dir, address)
    finally:
        _docker("rm", "-f", name)


def _wait_ready(name: str) -> None:
    """Wait for ``name`` to accept a TCP connection: the server the image starts for its first
    boot listens on its socket only, so this waits past the hook to the real server.

    Raises:
        AssertionError: when the container stops, or the wait runs out, with its log.
    """
    deadline = time.monotonic() + _READY_S
    while time.monotonic() < deadline:
        if _docker("exec", name, "pg_isready", "-h", "127.0.0.1", "-U", _SUPERUSER,
                   "-d", _DATABASE, "-q").returncode == 0:
            return
        state = _docker("inspect", "-f", "{{.State.Running}}", name).stdout.strip()
        if state != "true":
            break
        time.sleep(0.5)
    log = _docker("logs", name)
    raise AssertionError(f"{name} never accepted a connection:\n{log.stdout}\n{log.stderr}")


@contextlib.contextmanager
def _background(args: list[str], stdin: int | IO[str]) -> Iterator[subprocess.Popen[str]]:
    """``docker`` with ``args``, started in the background reading ``stdin``, its output
    captured; killed on the way out if it is still running, and waited for."""
    with subprocess.Popen(["docker", *args], stdin=stdin, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.kill()


def _await_row(cluster: _Cluster, sql: str, what: str) -> str:
    """Read ``sql`` as the superuser until it returns a row; that row.

    Raises:
        AssertionError: when none comes within ``_AWAIT_S``, naming ``what``.
    """
    deadline = time.monotonic() + _AWAIT_S
    while time.monotonic() < deadline:
        row = cluster.superuser(sql)
        if row:
            return row
        time.sleep(_POLL_S)
    raise AssertionError(f"never saw {what} within {_AWAIT_S} s")


@contextlib.contextmanager
def _holding(cluster: _Cluster, sql: str) -> Iterator[tuple[subprocess.Popen[str], str]]:
    """A superuser's session that has run ``sql`` in a transaction it holds open, so what
    ``sql`` locks stays locked; the process, whose standard input takes the ``ROLLBACK`` that lets
    go, and its server pid."""
    with _background(["exec", "-i", "-e", f"PGAPPNAME={_BLOCKER}", cluster.container, "psql",
                      "-U", _SUPERUSER, "-d", _DATABASE, "-v", "ON_ERROR_STOP=1",
                      "--no-psqlrc", "-q"], stdin=subprocess.PIPE) as blocker:
        assert blocker.stdin is not None
        blocker.stdin.write(f"BEGIN;\n{sql};\n")
        blocker.stdin.flush()
        yield blocker, _await_row(cluster, (
            "SELECT pid FROM pg_stat_activity "
            f"WHERE application_name = '{_BLOCKER}' AND state = 'idle in transaction'"
        ), f"a session holding open: {sql}")


def _first_boot_refused(tmp_path: Path, *, files: dict[str, str] | None = None, **env: str
                        ) -> str:
    """Start a cluster whose first boot must refuse; the container's log once it has stopped.

    Raises:
        AssertionError: when the container accepts a connection instead, or does not stop.
    """
    name = f"shekel-test-provision-{secrets.token_hex(4)}"
    secrets_dir = _secrets_folder(tmp_path, files)
    started = _docker(*_run_args(name, secrets_dir, env))
    try:
        assert started.returncode == 0, f"docker run failed: {started.stderr}"
        deadline = time.monotonic() + _READY_S
        while _docker("inspect", "-f", "{{.State.Running}}", name).stdout.strip() == "true":
            assert time.monotonic() < deadline, "the first boot did not refuse: still running"
            time.sleep(0.5)
        status = _docker("inspect", "-f", "{{.State.ExitCode}}", name).stdout.strip()
        assert status not in ("", "0"), f"the first boot did not refuse: exit {status!r}"
        log = _docker("logs", name)
        return log.stdout + log.stderr
    finally:
        _docker("rm", "-f", name)


def _attributes(cluster: _Cluster, role: str) -> dict[str, str]:
    """``role``'s login and escalating attributes as ``pg_roles`` holds them, ``t`` or ``f``."""
    columns = ("rolcanlogin", *_ESCALATING)
    row = cluster.superuser(f"SELECT {', '.join(columns)} FROM pg_roles "
                            f"WHERE rolname = '{role}'")
    assert row, f"no role {role}"
    return dict(zip(columns, row.split("|"), strict=True))


def _take_dump(cluster: _Cluster, dump: Path) -> None:
    """Write the dump ``shekel-deploy``'s ``take_dump`` takes, ``pg_dump -Fc`` of the whole
    database as the superuser, to ``dump``.

    Raises:
        AssertionError: when pg_dump exits non-zero, with its error.
    """
    dump.parent.mkdir(exist_ok=True)
    with dump.open("wb") as out:
        done = subprocess.run(["docker", "exec", cluster.container, "pg_dump", "-U", _SUPERUSER,
                               "-d", _DATABASE, "-Fc"], stdout=out, stderr=subprocess.PIPE,
                              timeout=_DOCKER_TIMEOUT_S, check=False)
    assert done.returncode == 0, f"pg_dump failed: {done.stderr!r}"


def _dump_then_fail_a_release(cluster: _Cluster, owner: str, dump: Path, *,
                              before_hand_over: bool = False) -> None:
    """Lay out what a failed release's rollback finds: the app-shaped database built by the
    superuser and handed to the owner, the pre-deploy dump in ``dump``, and then the failed
    release's committed migration, written as the owner.

    The dump is taken after the hand-over, as every dump since the cutover is, or before it when
    ``before_hand_over``, so that it names the superuser as each object's owner, as a dump from
    before the cutover does.

    Raises:
        AssertionError: when a step fails, with its error.
    """
    cluster.superuser(_APP_SHAPED_SCHEMA + _RESTORE_COUNTED)
    if before_hand_over:
        _take_dump(cluster, dump)
    handed = cluster.provision()
    assert handed.returncode == 0, handed.stderr
    if not before_hand_over:
        _take_dump(cluster, dump)
    failed = cluster.login(_OWNER, owner, _FAILED_RELEASE)
    assert failed.returncode == 0, failed.stderr
    assert cluster.superuser(_STATE) == _FAILED_STATE


def _cut_short(dump: Path, folder: Path) -> Path:
    """Copy the first ``_KEPT_FRACTION`` of ``dump`` into ``folder`` under the same name, so it
    is still read as a pre-deploy dump; the copy's path."""
    folder.mkdir()
    data = dump.read_bytes()
    cut = folder / dump.name
    cut.write_bytes(data[:int(len(data) * _KEPT_FRACTION)])
    return cut


def _restore(cluster: _Cluster, dump: Path, backups: Path, *, path_prefix: Path | None = None
             ) -> subprocess.CompletedProcess[str]:
    """Run ``scripts/restore.sh`` whole on ``dump``, as a rollback runs it but for the prompt
    (``--skip-confirm``): the cluster its database container, its superuser the login, no app
    container (a name docker finds nothing by, so nothing is stopped or started), and the safety
    dump written under ``backups``.  ``path_prefix`` goes first on ``PATH``."""
    env = {**os.environ, "DB_CONTAINER": cluster.container,
           "APP_CONTAINER": f"{cluster.container}-no-app", "PGUSER": _SUPERUSER,
           "PGDATABASE": _DATABASE, "BACKUP_LOCAL_DIR": str(backups)}
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env['PATH']}"
    return subprocess.run(["bash", str(_RESTORE), "--skip-confirm", str(dump)], env=env,
                          capture_output=True, text=True, timeout=_DOCKER_TIMEOUT_S, check=False)


@pytest.mark.timeout(120)
class TestFirstBoot:
    """The hook the image runs once, when it makes the cluster."""

    def test_makes_both_logins_with_their_passwords_and_no_escalating_attribute(
        self, tmp_path: Path,
    ) -> None:
        """A first boot makes ``shekel_owner`` and ``shekel_app``, each logging in with its
        own password and holding no attribute that reaches past the database's rows, and the
        owner owns the database."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            for role, password in ((_OWNER, owner), (_APP, app)):
                assert cluster.login(role, password).stdout.strip() == role
                assert _attributes(cluster, role) == {
                    "rolcanlogin": "t", **dict.fromkeys(_ESCALATING, "f")}
            assert cluster.superuser(
                "SELECT pg_get_userbyid(datdba) FROM pg_database "
                f"WHERE datname = '{_DATABASE}'") == _OWNER
            # Each password is its own login's alone.
            assert cluster.login(_APP, owner).returncode != 0
            assert cluster.login(_OWNER, app).returncode != 0

    def test_a_short_password_stops_the_first_boot(self, tmp_path: Path) -> None:
        """A password under 16 characters stops the cluster's creation, naming where it came
        from and its length, and never its value."""
        short = "fifteen-chars!!"
        log = _first_boot_refused(tmp_path, OWNER_ROLE_PASSWORD=short,
                                  APP_ROLE_PASSWORD=_password())
        assert "the password in OWNER_ROLE_PASSWORD is shorter than 16 characters (got 15)" in log
        assert short not in log

    def test_a_missing_password_stops_the_first_boot(self, tmp_path: Path) -> None:
        """No file and no variable for a login stops the cluster's creation by name."""
        log = _first_boot_refused(tmp_path, OWNER_ROLE_PASSWORD=_password())
        assert "no password for APP_ROLE_PASSWORD: APP_ROLE_PASSWORD is empty or unset" in log


@pytest.mark.timeout(120)
class TestOperatorRun:
    """The same file, run by hand in the running container."""

    def test_hands_a_superuser_owned_database_to_the_owner(self, tmp_path: Path) -> None:
        """Every object the app's migrations make, made by the superuser as before this
        script, is the owner's after one run: the database, its schemas, its tables with
        their indexes and sequences, its functions.  The owner can then do what a migration
        does, and the app login keeps the grants it had."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(_APP_SHAPED_SCHEMA)
            assert int(cluster.superuser(NOT_THE_OWNERS)) > 0

            ran = cluster.provision()

            assert ran.returncode == 0, ran.stderr
            assert int(cluster.superuser(NOT_THE_OWNERS)) == 0
            # Two schemas, four tables (alembic_version, accounts, entries, audit_log) and two
            # functions: 8.  The database was the owner's from the first boot.
            assert "8 object(s) handed to shekel_owner" in ran.stderr
            migration = cluster.login(_OWNER, owner, (
                "ALTER TABLE budget.entries ADD COLUMN memo text; "
                "DROP TRIGGER audit_entries ON budget.entries; "
                "CREATE TRIGGER audit_entries AFTER INSERT ON budget.entries "
                "FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func(); "
                "CREATE OR REPLACE FUNCTION budget.assert_balanced() RETURNS integer "
                "LANGUAGE sql AS 'SELECT 2'; "
                "CREATE SCHEMA salary; "
                "UPDATE public.alembic_version SET version_num = 'b' "))
            assert migration.returncode == 0, migration.stderr
            written = cluster.login(_APP, app, (
                "INSERT INTO budget.accounts (name) VALUES ('Checking') RETURNING id"))
            assert written.returncode == 0, written.stderr

    def test_a_second_run_changes_no_login_or_owner(self, tmp_path: Path) -> None:
        """Run again with the same passwords, it hands over nothing and every login logs in as
        before, with the same attributes."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(_APP_SHAPED_SCHEMA)
            assert cluster.provision().returncode == 0
            before = {role: _attributes(cluster, role) for role in (_OWNER, _APP)}

            again = cluster.provision()

            assert again.returncode == 0, again.stderr
            assert "0 object(s) handed to shekel_owner" in again.stderr
            assert {role: _attributes(cluster, role) for role in (_OWNER, _APP)} == before
            assert int(cluster.superuser(NOT_THE_OWNERS)) == 0
            assert cluster.login(_OWNER, owner).returncode == 0
            assert cluster.login(_APP, app).returncode == 0

    def test_a_login_altered_by_hand_is_put_back(self, tmp_path: Path) -> None:
        """An escalating attribute granted to either login by hand is taken away again by the
        next run, so the pins hold on a role the script did not just make."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(f"ALTER ROLE {_OWNER} SUPERUSER CREATEDB CREATEROLE "
                              f"REPLICATION BYPASSRLS; ALTER ROLE {_APP} NOLOGIN CREATEROLE;")

            ran = cluster.provision()

            assert ran.returncode == 0, ran.stderr
            for role in (_OWNER, _APP):
                assert _attributes(cluster, role) == {
                    "rolcanlogin": "t", **dict.fromkeys(_ESCALATING, "f")}

    def test_a_membership_granted_by_hand_is_gone(self, tmp_path: Path) -> None:
        """A role granted to either login by hand, whoever granted it and whatever was granted
        on from it, is revoked by the next run: no attribute shows it, and it is that role's
        rights, running programs on the server among them."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(_GRANTED_BY_HAND)
            assert cluster.superuser(_MEMBERSHIPS) == (
                f"pg_execute_server_program>{_APP},pg_monitor>{_APP},"
                f"pg_read_all_data>{_OWNER},{_OWNER}>{_APP}")
            runs_a_program = "COPY (SELECT 1) TO PROGRAM 'cat'"
            assert cluster.login(_APP, app, runs_a_program).returncode == 0

            ran = cluster.provision()

            assert ran.returncode == 0, ran.stderr
            assert cluster.superuser(_MEMBERSHIPS) == ""
            refused = cluster.login(_APP, app, runs_a_program)
            assert refused.returncode != 0
            assert "permission denied to COPY to or from an external program" in refused.stderr

    def test_a_password_the_server_refuses_is_not_printed(self, tmp_path: Path) -> None:
        """A change of password the server refuses names the login and the cause, prints the
        password neither to the operator nor in the server's log, and leaves the old one."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(f"ALTER DATABASE {_DATABASE} "
                              "SET session_preload_libraries = 'passwordcheck'")

            ran = cluster.provision(f"OWNER_ROLE_PASSWORD={_LETTERS_ONLY}")

            assert ran.returncode != 0
            why = (f"the login {_OWNER} could not be set: "
                   "password must contain both letters and nonletters")
            assert why in ran.stderr
            assert why in cluster.log()
            assert _LETTERS_ONLY not in ran.stdout + ran.stderr + cluster.log()
            assert cluster.login(_OWNER, owner).returncode == 0

    @pytest.mark.parametrize(("stop", "said"), [
        ("pg_cancel_backend", "canceling statement due to user request"),
        ("pg_terminate_backend", "terminating connection due to administrator command"),
    ])
    def test_a_change_stopped_midway_prints_no_password(
        self, tmp_path: Path, stop: str, said: str,
    ) -> None:
        """A run cancelled, or its session terminated, while it waits to set a password (here on
        a session holding the owner's row) prints the password neither to the operator nor in the
        server's log.  PL/pgSQL's own handler sees neither."""
        owner, app, rotated = _password(), _password(), _password()
        with (_started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster,
              _holding(cluster, f"ALTER ROLE {_OWNER} CONNECTION LIMIT 5") as (_, holder),
              _background(["exec", "-e", f"OWNER_ROLE_PASSWORD={rotated}", cluster.container,
                           _HOOK], stdin=subprocess.DEVNULL) as run):
            waiting = _await_row(cluster, (
                "SELECT pid FROM pg_stat_activity "
                f"WHERE pg_blocking_pids(pid) @> ARRAY[{holder}]"
            ), "the run waiting to set the owner's password")

            assert cluster.superuser(f"SELECT {stop}({waiting})") == "t"

            out, error = run.communicate(timeout=_DOCKER_TIMEOUT_S)
            assert run.returncode != 0
            assert said in error
            assert said in cluster.log()
            assert rotated not in out + error + cluster.log()
            assert cluster.login(_OWNER, owner).returncode == 0

    def test_a_password_file_overrides_the_variable_and_rotates_the_password(
        self, tmp_path: Path,
    ) -> None:
        """A file mounted at ``/run/secrets/owner_role_password`` is read in place of the
        variable: the run sets the owner's password to the file's (its trailing newline
        dropped), the old one stops working, and the app login, with no file, keeps the
        variable's."""
        owner, app, rotated = _password(), _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            _write_secret(cluster.secrets_dir / "owner_role_password", f"{rotated}\n")

            ran = cluster.provision()

            assert ran.returncode == 0, ran.stderr
            assert cluster.login(_OWNER, rotated).returncode == 0
            assert cluster.login(_OWNER, owner).returncode != 0
            assert cluster.login(_APP, app).returncode == 0

    def test_an_empty_password_file_is_refused_before_any_change(self, tmp_path: Path) -> None:
        """An empty mounted file is refused by name, and the database is left as it was: the
        owner's password still works and nothing is handed over."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(_APP_SHAPED_SCHEMA)
            left = cluster.superuser(NOT_THE_OWNERS)
            _write_secret(cluster.secrets_dir / "owner_role_password", "")

            ran = cluster.provision()

            assert ran.returncode != 0
            assert ("no password for OWNER_ROLE_PASSWORD: "
                    "/run/secrets/owner_role_password is empty or unset") in ran.stderr
            assert cluster.login(_OWNER, owner).returncode == 0
            assert cluster.superuser(NOT_THE_OWNERS) == left

    @pytest.mark.parametrize(("definition", "named"), [
        ("CREATE VIEW budget.balances AS SELECT * FROM budget.entries", "view budget.balances"),
        ("CREATE TYPE budget.mood AS ENUM ('calm')", "type budget.mood"),
    ])
    def test_an_object_of_a_kind_it_does_not_hand_over_is_refused_by_name(
        self, tmp_path: Path, definition: str, named: str,
    ) -> None:
        """A view and a type of its own, kinds the app's migrations do not make and one from
        each of the two catalogs the check reads, are refused by name, and the one transaction
        leaves every table it had already handed over with the superuser."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(f"{_APP_SHAPED_SCHEMA}{definition};")

            ran = cluster.provision()

            assert ran.returncode != 0
            assert f"the {named} is owned by {_SUPERUSER}, not shekel_owner" in ran.stderr
            assert cluster.superuser(
                "SELECT pg_get_userbyid(relowner) FROM pg_class "
                "WHERE oid = 'budget.accounts'::regclass") == _SUPERUSER


@pytest.mark.timeout(120)
class TestTheExportersLogin:
    """The monitoring exporter's login, made where its password file is mounted and nowhere else
    (ruling#5627)."""

    def test_a_mounted_file_makes_a_login_that_reads_statistics_and_no_data(
        self, tmp_path: Path,
    ) -> None:
        """A first boot with the file mounted makes the login with the file's password, no
        attribute past the database's rows and the one membership it is for.  It reads what only
        a member of ``pg_monitor`` may (the write-ahead log's files, which its ``wal`` collector
        lists) and is refused a table of Shekel's."""
        password = _password()
        with _started(tmp_path, files={_EXPORTER_FILE: f"{password}\n"},
                      OWNER_ROLE_PASSWORD=_password(), APP_ROLE_PASSWORD=_password()) as cluster:
            cluster.superuser(_APP_SHAPED_SCHEMA)

            assert _attributes(cluster, _EXPORTER) == {
                "rolcanlogin": "t", **dict.fromkeys(_ESCALATING, "f")}
            assert cluster.superuser(_EXPORTER_MEMBERSHIPS) == "pg_monitor:true"
            listed = cluster.login(_EXPORTER, password, "SELECT count(*) > 0 FROM pg_ls_waldir()")
            assert (listed.returncode, listed.stdout.strip()) == (0, "t"), listed.stderr
            refused = cluster.login(_EXPORTER, password, "SELECT * FROM budget.accounts")
            assert refused.returncode != 0
            assert "permission denied for schema budget" in refused.stderr

    def test_with_no_file_the_login_is_neither_made_nor_changed(self, tmp_path: Path) -> None:
        """A stack that mounts no file has no such login after its first boot, a variable of the
        password's name notwithstanding; and one made there by hand is left as it is, its
        password and its memberships, by an operator's run."""
        with _started(tmp_path, OWNER_ROLE_PASSWORD=_password(), APP_ROLE_PASSWORD=_password(),
                      POSTGRES_EXPORTER_PASSWORD=_password()) as cluster:
            made = f"SELECT count(*) FROM pg_roles WHERE rolname = '{_EXPORTER}'"
            assert cluster.superuser(made) == "0"
            by_hand = _password()
            cluster.superuser(f"CREATE ROLE {_EXPORTER} LOGIN PASSWORD '{by_hand}'; "
                              f"GRANT pg_read_all_stats TO {_EXPORTER}")

            ran = cluster.provision()

            assert ran.returncode == 0, ran.stderr
            assert "shekel_owner and shekel_app provisioned; 0 object(s)" in ran.stderr
            assert cluster.login(_EXPORTER, by_hand).returncode == 0
            assert cluster.superuser(_EXPORTER_MEMBERSHIPS) == "pg_read_all_stats:true"

    def test_a_run_puts_the_login_back_and_a_second_changes_nothing(self, tmp_path: Path) -> None:
        """With the file mounted, a run sets a login altered by hand back whole: the file's
        password, no escalating attribute, and ``pg_monitor`` alone, its rights held though the
        login was altered not to inherit them.  Run again, it leaves the same login."""
        password = _password()
        with _started(tmp_path, files={_EXPORTER_FILE: password},
                      OWNER_ROLE_PASSWORD=_password(), APP_ROLE_PASSWORD=_password()) as cluster:
            cluster.superuser(
                f"REVOKE pg_monitor FROM {_EXPORTER}; "
                f"ALTER ROLE {_EXPORTER} CREATEROLE NOINHERIT PASSWORD '{_password()}'; "
                f"GRANT pg_read_all_data, {_OWNER} TO {_EXPORTER}")

            for _run in ("the put back", "the second"):
                ran = cluster.provision()

                assert ran.returncode == 0, ran.stderr
                assert ("shekel_owner, shekel_app and postgres_exporter provisioned; 0 object(s)"
                        in ran.stderr)
                assert _attributes(cluster, _EXPORTER) == {
                    "rolcanlogin": "t", **dict.fromkeys(_ESCALATING, "f")}
                assert cluster.superuser(_EXPORTER_MEMBERSHIPS) == "pg_monitor:true"
                assert cluster.login(_EXPORTER, password,
                                     "SELECT count(*) FROM pg_ls_waldir()").returncode == 0

    def test_an_empty_file_stops_the_first_boot(self, tmp_path: Path) -> None:
        """A mounted file that holds nothing is refused by name, as the other logins' are, never
        read as a stack with no exporter."""
        log = _first_boot_refused(tmp_path, files={_EXPORTER_FILE: ""},
                                  OWNER_ROLE_PASSWORD=_password(), APP_ROLE_PASSWORD=_password())
        assert (f"no password for POSTGRES_EXPORTER_PASSWORD: /run/secrets/{_EXPORTER_FILE} "
                "is empty or unset") in log


@pytest.mark.timeout(120)
class TestTheRestoreOfAPreDeployDump:
    """``scripts/restore.sh`` on a pre-deploy dump, run whole as a failed release's rollback runs
    it (ruling#3675): one transaction that drops the app's schemas and restores the dump
    into them, then the hand-over with this file."""

    def test_a_table_the_dump_lacks_goes_and_the_dump_comes_back_whole(
        self, tmp_path: Path,
    ) -> None:
        """The release's table, which references a dumped one, is gone; the stamp and the rows
        are the dump's; every object is still the owner's, the web login writes through the
        grant the dump holds, and the audit trigger is back.  The failed state is kept first,
        in the safety dump."""
        owner, app = _password(), _password()
        dump, backups = tmp_path / "dumps" / _PREDEPLOY_DUMP, tmp_path / "backups"
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            _dump_then_fail_a_release(cluster, owner, dump)

            ran = _restore(cluster, dump, backups)

            assert ran.returncode == 0, ran.stdout + ran.stderr
            assert cluster.superuser(_STATE) == _DUMPED_STATE
            assert int(cluster.superuser(NOT_THE_OWNERS)) == 0
            written = cluster.login(_APP, app, "INSERT INTO budget.accounts (name) "
                                               "VALUES ('Brokerage')")
            assert written.returncode == 0, written.stderr
            assert cluster.superuser("SELECT count(*) FROM pg_trigger "
                                     "WHERE tgname = 'audit_entries'") == "1"
            (safety,) = backups.glob("pre_restore_safety_*.sql.gz")
            kept = gzip.decompress(safety.read_bytes()).decode("utf-8")
            assert "CREATE TABLE budget.release_table" in kept

    def test_a_dump_from_before_the_owner_login_is_handed_to_it(self, tmp_path: Path) -> None:
        """A dump that names the superuser as each object's owner, as one from before the
        cutover does, is restored and then handed over: every object is the owner's, and the
        owner can migrate it."""
        owner, app = _password(), _password()
        dump, backups = tmp_path / "dumps" / _PREDEPLOY_DUMP, tmp_path / "backups"
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            _dump_then_fail_a_release(cluster, owner, dump, before_hand_over=True)

            ran = _restore(cluster, dump, backups)

            assert ran.returncode == 0, ran.stdout + ran.stderr
            assert cluster.superuser(_STATE) == _DUMPED_STATE
            # Restored as the dump names them, the superuser's: three schemas (auth, budget,
            # system), six tables (alembic_version, accounts, entries, audit_log, users,
            # pay_periods) and two functions: 11.
            assert "11 object(s) handed to shekel_owner" in ran.stderr
            assert int(cluster.superuser(NOT_THE_OWNERS)) == 0
            migrated = cluster.login(_OWNER, owner, "ALTER TABLE budget.accounts "
                                                    "ADD COLUMN memo text")
            assert migrated.returncode == 0, migrated.stderr

    def test_a_dump_cut_short_is_refused_before_anything_is_changed(
        self, tmp_path: Path,
    ) -> None:
        """The restore's own decode check refuses a dump cut short: exit 1, naming why, with
        no safety dump taken and the failed release's state untouched."""
        owner, app = _password(), _password()
        dump, backups = tmp_path / "dumps" / _PREDEPLOY_DUMP, tmp_path / "backups"
        backups.mkdir()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            _dump_then_fail_a_release(cluster, owner, dump)
            cut = _cut_short(dump, tmp_path / "cut")

            ran = _restore(cluster, cut, backups)

            assert ran.returncode == 1, ran.stdout + ran.stderr
            assert "does not decode end to end" in ran.stdout
            assert not list(backups.iterdir())
            assert cluster.superuser(_STATE) == _FAILED_STATE

    def test_a_restore_whose_dump_ends_early_changes_nothing(self, tmp_path: Path) -> None:
        """Past the decode check, a dump cut short ends the stream with no COMMIT, so its one
        transaction rolls back, the drop of the app's schemas with it: the failed release's
        state and owners are untouched, and the exit trap says so."""
        owner, app = _password(), _password()
        dump, backups = tmp_path / "dumps" / _PREDEPLOY_DUMP, tmp_path / "backups"
        real_docker = shutil.which("docker")
        assert real_docker, "no docker on PATH"
        bypass = tmp_path / "bin"
        bypass.mkdir()
        docker = bypass / "docker"
        docker.write_text(_DECODE_ANSWERED_YES.format(docker=real_docker), encoding="utf-8")
        docker.chmod(0o755)
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            _dump_then_fail_a_release(cluster, owner, dump)
            cut = _cut_short(dump, tmp_path / "cut")

            ran = _restore(cluster, cut, backups, path_prefix=bypass)

            assert ran.returncode != 0, ran.stdout + ran.stderr
            assert "RESTORE FAILED, AND ITS TRANSACTION ROLLED BACK" in ran.stderr
            assert cluster.superuser(_STATE) == _FAILED_STATE
            assert int(cluster.superuser(NOT_THE_OWNERS)) == 0


@pytest.mark.timeout(120)
class TestTheDeploysSqlRunsAsTheOwner:
    """The deploy's schemas and the web login's grants, run as the owner, need no superuser."""

    def _deploy_sql(self, cluster: _Cluster, owner: str) -> None:
        """Run the deploy's two SQL files as the owner, in the deploy's order.

        Raises:
            AssertionError: when either stops, with psql's error.
        """
        for sql_file in (_SCHEMAS_SQL, _GRANTS_SQL):
            ran = cluster.run_file(_OWNER, owner, sql_file)
            assert ran.returncode == 0, f"{sql_file.name} as the owner: {ran.stderr}"

    def test_on_a_fresh_cluster_the_owner_owns_the_schemas_and_the_app_reaches_new_tables(
        self, tmp_path: Path,
    ) -> None:
        """On the first boot's empty database the owner makes every schema, so owns it, and a
        table it makes afterwards, as a migration does, takes the web login's grants from the
        default privileges the owner set: the app login reads and writes it and cannot drop
        it."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            self._deploy_sql(cluster, owner)

            assert int(cluster.superuser(NOT_THE_OWNERS)) == 0
            migration = cluster.login(_OWNER, owner, (
                "CREATE TABLE budget.goals (id serial PRIMARY KEY, name text NOT NULL)"))
            assert migration.returncode == 0, migration.stderr
            written = cluster.login(_APP, app, (
                "INSERT INTO budget.goals (name) VALUES ('Rent') RETURNING name"))
            assert written.returncode == 0, written.stderr
            assert written.stdout.strip() == "Rent"
            dropped = cluster.login(_APP, app, "DROP TABLE budget.goals")
            assert dropped.returncode != 0
            assert "must be owner of table goals" in dropped.stderr

    def test_on_a_database_the_superuser_built_after_its_hand_over(
        self, tmp_path: Path,
    ) -> None:
        """A database every deploy before step#2166 built as the superuser, once handed to the
        owner, takes the deploy's SQL as the owner, and the web login can write its tables."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(_APP_SHAPED_SCHEMA)
            assert cluster.provision().returncode == 0

            self._deploy_sql(cluster, owner)

            written = cluster.login(_APP, app, (
                "INSERT INTO budget.accounts (name) VALUES ('Savings') RETURNING name"))
            assert written.returncode == 0, written.stderr
            assert written.stdout.strip() == "Savings"

    def test_on_a_restored_database_public_is_a_fresh_ones_again(
        self, tmp_path: Path,
    ) -> None:
        """A backup names ``public`` (``scripts/backup.sh``'s ``--schema=public``, with
        ``--clean``), so its restore drops it and makes it again, as the superuser who runs it,
        with no grant: the dump's own ``DROP SCHEMA IF EXISTS public`` and ``CREATE SCHEMA
        public`` (measured 2026-11-13, finding#3735).  Once handed over, ``public`` has a
        fresh database's owner and grants again, and the deploy's SQL, which creates in it,
        runs as the owner; a second run changes nothing."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            shape = ("SELECT pg_get_userbyid(nspowner), nspacl FROM pg_namespace "
                     "WHERE nspname = 'public'")
            fresh = cluster.superuser(shape)
            cluster.superuser("DROP SCHEMA IF EXISTS public; CREATE SCHEMA public;"
                              + _APP_SHAPED_SCHEMA)
            assert cluster.superuser(shape) == f"{_SUPERUSER}|"

            ran = cluster.provision()

            assert ran.returncode == 0, ran.stderr
            # 8 as the superuser-built database's (two schemas, four tables, two functions),
            # and public: 9.
            assert "9 object(s) handed to shekel_owner" in ran.stderr
            assert cluster.superuser(shape) == fresh
            self._deploy_sql(cluster, owner)
            again = cluster.provision()
            assert again.returncode == 0, again.stderr
            assert "0 object(s) handed to shekel_owner" in again.stderr

    def test_a_database_without_the_web_login_stops_at_its_first_grant(
        self, tmp_path: Path,
    ) -> None:
        """The grants make no login: with ``shekel_app`` gone, the file stops at its first
        statement naming the missing role, as ``scripts/init_db_role.sql`` says."""
        owner, app = _password(), _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=owner, APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(f"DROP ROLE {_APP}")
            assert cluster.run_file(_OWNER, owner, _SCHEMAS_SQL).returncode == 0

            ran = cluster.run_file(_OWNER, owner, _GRANTS_SQL)

            assert ran.returncode != 0
            assert f'role "{_APP}" does not exist' in ran.stderr
