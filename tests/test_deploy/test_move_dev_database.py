"""Dev's databases move to another PostgreSQL major at a release, one by one
(``tools/release/move_dev_database.sh``; ruling#5621, step#5603's Decisions of 2026-12-23).

The move of the cluster is the deploy's own (``deploy/_shekel_deploy_major.sh``), whose steps
``test_shekel_deploy_behaviour/test_the_major_move`` fails one by one.  What is graded here is what
dev adds.  Its run, whole, against the same stub ``docker``: every database crosses, and whatever
stops it leaves the old server running, holding all of them, and taking writes.  And its SQL, which
a stub cannot grade, against real clusters: who it refuses for, what a client can write once it has
begun, and that a database is made again as it was.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import shutil
import signal
import subprocess
import textwrap
import time

import pytest

from tests._empty import EMPTY_LIST
from tests._repo_root import REPO_ROOT
from tests._shell import every_function_text
from tests.test_deploy._stub_database import (
    DATABASE,
    FAKE_DATABASE,
    ROOM,
    ROWS,
    STARTS,
    VOLUME,
    make_clusters,
    write_fake_database,
)

from .test_provision_roles import (
    _APP, _APP_SHAPED_SCHEMA, _DATABASE, _OWNER, _SUPERUSER, _Cluster, _docker, _password,
    _started,
)

#: The tool, by its path in a checkout, and the files of the checkout it reads.
_TOOL = pathlib.Path("tools") / "release" / "move_dev_database.sh"
_FILES = (_TOOL, pathlib.Path("deploy") / "_shekel_deploy_major.sh",
          pathlib.Path("scripts") / "_container_lib.sh")

#: The new major's container and volume.
_NEXT = f"{DATABASE}-next"

#: A lane's copy beside the dev copy, and what it holds.
_LANE = "shekel_lane"
_LANE_ROWS = "table public.alembic_version 1 rows 0002\ntable budget.transactions 9 rows eeee\n"

#: How long the tool may take, on the stub or in one read of a real cluster.
_TIMEOUT_S = 30


class _Dev:
    """A checkout that dev's database was brought up from, on a machine whose ``docker`` is the
    deploy tests' stub: 18 runs, holding ``shekel`` and :data:`_LANE`, and the file pins 19."""

    def __init__(self, root: pathlib.Path) -> None:
        """Lay it out under *root*."""
        self.root = root
        self.checkout = root / "checkout"
        for relative in _FILES:
            copy = self.checkout / relative
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / relative, copy)
        self.bin_dir = root / "bin"
        self.bin_dir.mkdir()
        self.log = root / "docker.log"
        self.log.write_text("", encoding="utf-8")
        write_fake_database(self.bin_dir)
        self._write_docker()
        make_clusters(root, major="18", stamped="0001")
        (self.cluster("18") / f"contents.{_LANE}").write_text(_LANE_ROWS, encoding="utf-8")

    def _write_docker(self) -> None:
        """The stub ``docker``: dev's compose file as compose prints it, a dump and a load that
        carry one database by its name, and the deploy's stub for the rest."""
        named = json.dumps({"services": {"db": {
            "container_name": DATABASE,
            "environment": {"POSTGRES_USER": "shekel_user", "POSTGRES_DB": "shekel"}}}})
        stub = self.bin_dir / "docker"
        stub.write_text(textwrap.dedent(f"""\
            #!/usr/bin/env bash
            here="${{BASH_SOURCE[0]%/*}}"
            . "$here/answers.sh"
            if [ "$1 $2 $3" = "compose --file docker-compose.dev.yml" ]; then
                shift 3
                set -- compose "$@"
            fi
            printf '%s\\n' "$*" >>"$FAKE_LOG"
            # The question of who is at work is told by its SQL, on stdin, which is
            # put back for the deploy's stub when it is another.
            if [[ "$*" == "exec -i "*" psql "* ]]; then
                asked=$(cat)
                if [[ "$asked" == *"state <> 'idle'"* ]]; then
                    printf '%s' "$FAKE_BUSY"
                    exit 0
                fi
                exec < <(printf '%s\\n' "$asked")
            fi
            . "$here/{FAKE_DATABASE}"
            case "$*" in
            "compose config --format json") printf '%s\\n' {shlex.quote(named)} ;;
            "compose config --images db") echo postgres:19-alpine ;;
            "compose pull "*) ;;
            "compose up "*) database_up ;;
            inspect*working_dir*) printf '%s\\n' "$FAKE_MADE_FROM" ;;
            exec*" pg_dump "*)
                # A dump taken while rows can still be written would miss them.
                grep -q '^default_transaction_read_only on' "$cluster/auto.conf" || exit 1
                while [ "$1" != -d ]; do shift; done
                printf '%s\\n' "$2"
                cat "$(rows_of "$2")"
                ;;
            exec*" pg_restore "*)
                # It makes the database, and a load that went on past an error
                # could lack an index, which no comparison of rows would show.
                [[ " $* " == *" -d postgres --create "*" --exit-on-error "* ]] || exit 1
                read -r loaded
                sed "s/$FAKE_LOADS_WRONG/ffff/" >"$(rows_of "$loaded")"
                [ -z "$FAKE_LOAD_STALLS" ] || exec sleep 60
                ;;
            logs* | volume* | rm*) ;;
            *) printf 'stub docker: no answer for: %s\\n' "$*" >&2; exit 99 ;;
            esac
            """), encoding="utf-8")
        stub.chmod(0o755)

    def cluster(self, major: str) -> pathlib.Path:
        """The folder of the volume's cluster of *major*."""
        return self.root / "volumes" / VOLUME / major / "docker"

    @property
    def clusters(self) -> list[str]:
        """Every entry of the database's volume, sorted: each a cluster's folder."""
        return sorted(path.name for path in (self.root / "volumes" / VOLUME).iterdir())

    @property
    def server(self) -> list[str]:
        """The database container's major, and whether it runs."""
        return (self.root / "databases" / DATABASE).read_text(encoding="utf-8").split()[:2]

    @property
    def calls(self) -> list[str]:
        """Every call of the stub, in order."""
        return self.log.read_text(encoding="utf-8").splitlines()

    @property
    def dumps(self) -> list[pathlib.Path]:
        """Each file under ``~/shekel-backups``."""
        return sorted((self.root / "home").glob("shekel-backups/*/*"))

    def held(self, major: str) -> dict[str, str]:
        """What the volume's cluster of *major* holds, by database."""
        return {path.name.partition(".")[2] or "shekel": path.read_text(encoding="utf-8")
                for path in self.cluster(major).glob("contents*")}

    def start(self, *args: str, **answers: str) -> subprocess.Popen:
        """Start the tool in a process group of its own, the stub giving *answers*."""
        given = {
            "FAKE_LOG": str(self.log), "FAKE_SERVER_MAJOR": "18", "FAKE_PINNED_MAJOR": "19",
            "FAKE_PINNED_ENV": f"PG_MAJOR={answers.get('FAKE_PINNED_MAJOR', '19')}",
            "FAKE_READY_RC": "0", "FAKE_ROLES": "role shekel_app\n", "FAKE_FAILS": "",
            "FAKE_FAILS_ON": "1", "FAKE_ALWAYS_FAILS": "", "FAKE_BUSY": "", "FAKE_LOAD_STALLS": "",
            "FAKE_LOADS_WRONG": "nothing", "FAKE_MADE_FROM": str(self.checkout),
            "FAKE_ROOM": ROOM, **answers}
        (self.bin_dir / "answers.sh").write_text(
            "".join(f"export {key}={shlex.quote(value)}\n" for key, value in given.items()),
            encoding="utf-8")
        (self.root / "home").mkdir(exist_ok=True)
        return subprocess.Popen(
            [str(self.checkout / _TOOL), *args], text=True, start_new_session=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={
                "PATH": f"{self.bin_dir}:{os.environ['PATH']}", "HOME": str(self.root / "home"),
                "DB_START_TIMEOUT_S": "1"})

    def run(self, *args: str, **answers: str) -> subprocess.CompletedProcess:
        """Run the tool to its end."""
        with self.start(*args, **answers) as run:
            out, err = run.communicate(timeout=_TIMEOUT_S)
        return subprocess.CompletedProcess(run.args, run.returncode, out, err)

    def is_as_it_was(self, said: str) -> None:
        """18 runs on its own files alone, holding both databases, and takes writes."""
        assert self.clusters == ["18"], said
        assert self.held("18") == {
            "shekel": f"table public.alembic_version 1 rows 0001\n{ROWS}", _LANE: _LANE_ROWS}, said
        assert self.server == ["18", "running"], said
        settings = self.cluster("18") / "auto.conf"
        assert not settings.exists() or settings.read_text(encoding="utf-8") == "", said
        assert not (self.root / "databases" / _NEXT).exists(), said
        assert not (self.root / "volumes" / _NEXT).exists(), said


@pytest.fixture(name="dev")
def _dev(tmp_path) -> _Dev:
    """A machine whose dev databases run on 18 under a file that pins 19."""
    return _Dev(tmp_path)


def _said(dev: _Dev, result: subprocess.CompletedProcess) -> str:
    """The run, rendered for a failure."""
    return "\n".join([f"exit={result.returncode}", result.stdout, result.stderr, *dev.calls])


class TestEveryDatabaseMoves:
    """The file pins 19 and the server runs 18."""

    def test_each_is_dumped_alone_and_held_by_19(self, dev):
        """19 alone is in the volume, holding both, taking writes and clients; the dumps are kept
        in a folder no other account can enter."""
        result = dev.run()
        said = _said(dev, result)
        assert result.returncode == 0, said
        assert dev.clusters == ["19"] and dev.server == ["19", "running"], said
        assert dev.held("19") == {
            "shekel": f"table public.alembic_version 1 rows 0001\n{ROWS}", _LANE: _LANE_ROWS}, said
        assert (dev.cluster("19") / "auto.conf").read_text(encoding="utf-8") == "", said
        assert (dev.root / STARTS).read_text(encoding="utf-8").splitlines() == [
            f"{_NEXT} 19 open", f"{_NEXT} 19 closed", f"{DATABASE} 19 open"], said
        assert [dump.name for dump in dev.dumps] == ["shekel.dump", f"{_LANE}.dump"], said
        assert dev.dumps[0].parent.stat().st_mode & 0o777 == 0o700, said
        assert f"{DATABASE} runs PostgreSQL 19, holding: shekel {_LANE}" in result.stdout, said
        assert str(dev.dumps[0].parent) in result.stdout, said

    def test_equal_majors_change_nothing(self, dev):
        """As at almost every release: it says so, dumps nothing and starts nothing."""
        result = dev.run(FAKE_PINNED_MAJOR="18")
        said = _said(dev, result)
        assert result.returncode == 0, said
        assert "nothing to move" in result.stdout, said
        assert dev.dumps == EMPTY_LIST and not (dev.root / STARTS).exists(), said
        dev.is_as_it_was(said)

    def test_equal_majors_delete_what_a_cut_off_move_left(self, dev):
        """The copy, a half of it in the volume, and another major's files, and nothing else."""
        for left in (f"{_NEXT}/19", f"{VOLUME}/incoming", f"{VOLUME}/19"):
            (dev.root / "volumes" / left / "docker").mkdir(parents=True)
        result = dev.run(FAKE_PINNED_MAJOR="18")
        said = _said(dev, result)
        assert result.returncode == 0 and "nothing to move" in result.stdout, said
        assert dev.dumps == EMPTY_LIST and not (dev.root / STARTS).exists(), said
        dev.is_as_it_was(said)


class TestItRefusesBeforeItChangesAnything:
    """Each refusal exits 1 with no dump taken and no server started or set."""

    @pytest.mark.parametrize(("args", "answers", "why"), [
        ((), {"FAKE_BUSY": f"  {_LANE}: active, by shekel_user\n"}, f"  {_LANE}: active, by"),
        ((), {"FAKE_MADE_FROM": "/elsewhere"}, "was brought up from /elsewhere"),
        ((), {"FAKE_FAILS": "working_dir"}, f"no container {DATABASE} to move"),
        ((), {"FAKE_FAILS": "compose config --format"}, "could not read db from"),
        ((), {"FAKE_FAILS": "compose pull"}, "could not fetch the image"),
        ((), {"FAKE_FAILS": "SHOW server_version_num"}, "could not tell the PostgreSQL major"),
        ((), {"FAKE_ROOM": "98000\n293999"}, "has 287 MB free"),
        (("--dry-run",), {}, "takes no argument"),
    ], ids=["a-peer-at-work", "another-checkouts", "no-container", "no-compose-file", "no-image",
            "no-major", "no-room", "an-argument"])
    def test_and_says_why(self, dev, args, answers, why):
        """The reason is on stderr."""
        result = dev.run(*args, **answers)
        said = _said(dev, result)
        assert result.returncode == 1, said
        assert why in result.stderr, said
        assert dev.dumps == EMPTY_LIST and not (dev.root / STARTS).exists(), said
        dev.is_as_it_was(said)


class TestWhateverStopsItBrings18Back:
    """Dev's own steps, failed in turn, and a stop from outside."""

    @pytest.mark.parametrize("answers", [
        {"FAKE_FAILS": f"exec -i {DATABASE} psql", "FAKE_FAILS_ON": "2"},
        {"FAKE_FAILS": f"exec -i {DATABASE} psql", "FAKE_FAILS_ON": "3"},
        {"FAKE_FAILS": f"exec -i {DATABASE} psql", "FAKE_FAILS_ON": "4"},
        {"FAKE_FAILS": f"exec -i {DATABASE} psql", "FAKE_FAILS_ON": "5"},
        {"FAKE_FAILS": f"pg_dump -U shekel_user -d {_LANE}"},
        {"FAKE_FAILS": "pg_restore", "FAKE_FAILS_ON": "2"},
        {"FAKE_LOADS_WRONG": "eeee"},
        {"FAKE_FAILS": f"exec -i {_NEXT} psql -U shekel_user -d {_LANE}"},
        {"FAKE_FAILS": "cp -a"},
    ], ids=["read-only", "whether-it-is", "ending-connections", "listing", "a-dump", "a-load",
            "a-row-differs-in-a-lanes", "analyze", "after-18-stopped"])
    def test_holding_everything_and_taking_writes(self, dev, answers):
        """And a second run then moves it."""
        result = dev.run(**answers)
        said = _said(dev, result)
        assert result.returncode == 1, said
        dev.is_as_it_was(said)
        assert "PostgreSQL 18 is back, and nothing is lost." in result.stdout, said
        dev.log.write_text("", encoding="utf-8")
        again = dev.run()
        assert again.returncode == 0 and dev.clusters == ["19"], _said(dev, again)

    def test_a_signal_while_a_dump_loads(self, dev):
        """Sent to every program of the run, as a session's stop is."""
        with dev.start(FAKE_LOAD_STALLS="1") as run:
            until = time.monotonic() + _TIMEOUT_S
            while not [call for call in dev.calls if " pg_restore " in call]:
                assert time.monotonic() < until and run.poll() is None, dev.calls
                time.sleep(0.05)
            os.killpg(run.pid, signal.SIGTERM)
            out, err = run.communicate(timeout=_TIMEOUT_S)
        said = _said(dev, subprocess.CompletedProcess(run.args, run.returncode, out, err))
        assert run.returncode == 143, said
        dev.is_as_it_was(said)

    def test_18_that_does_not_come_back_is_said(self, dev):
        """Its files are whole, and the command printed starts it and lets it take writes."""
        result = dev.run(FAKE_FAILS="cp -a", FAKE_ALWAYS_FAILS=f"restart -t 60 {DATABASE}")
        said = _said(dev, result)
        assert result.returncode == 1 and dev.clusters == ["18"], said
        assert "PostgreSQL 18 is NOT back" in result.stdout, said
        after = result.stdout.split("is NOT back", 1)[1]
        assert f"docker start {DATABASE} && " in after, said
        assert "ALTER SYSTEM RESET default_transaction_read_only" in after, said

    def test_19_that_does_not_start_in_its_place_is_said(self, dev):
        """The databases are moved by then, so 18 is not brought back, and the command is given."""
        result = dev.run(FAKE_FAILS="compose up")
        said = _said(dev, result)
        assert result.returncode == 1 and dev.clusters == ["19"], said
        assert "docker compose -f docker-compose.dev.yml up -d db" in result.stdout, said
        assert "is back" not in result.stdout, said


#: The tool's functions, and the globals its run reads from the compose file, on a real cluster.
_FUNCTIONS = f"""
source "{REPO_ROOT}/scripts/_container_lib.sh"
source "{REPO_ROOT}/deploy/_shekel_deploy_major.sh"
{every_function_text(REPO_ROOT / _TOOL)}
log() {{ :; }}
DB_CONTAINER="$1" NEXT_DATABASE="${{2:-}}" DB_USER={_SUPERUSER} DB_NAME={_DATABASE}
RUNNING_PG_MAJOR=18 DATABASES=()
"""


def _tool(program: str, *containers: str, **env: str) -> subprocess.CompletedProcess:
    """Run *program* after the tool's functions, on the clusters in *containers*."""
    return subprocess.run(
        ["bash", "-c", f"set -euo pipefail\n{_FUNCTIONS}\n{program}", "_", *containers],
        capture_output=True, text=True, timeout=_TIMEOUT_S, check=False,
        env={**os.environ, **env})


def _session(cluster: _Cluster) -> subprocess.Popen:
    """A client's open connection: a ``psql`` that runs each line written to it."""
    return subprocess.Popen(
        ["docker", "exec", "-i", cluster.container, "psql", "-U", _SUPERUSER, "-d", _DATABASE,
         "--no-psqlrc", "-tAq"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)


def _run_in(session: subprocess.Popen, sql: str) -> str:
    """Run *sql* in *session*, and return the one line it prints."""
    session.stdin.write(f"{sql}\n")
    session.stdin.flush()
    return session.stdout.readline().strip()


def _sorted(grants: str) -> str:
    """SQL for the *grants* column in one order: a dump's load writes them in another."""
    return f"ARRAY(SELECT g::text FROM unnest({grants}) AS g ORDER BY 1)"


@pytest.mark.docker
class TestItsSqlOnRealServers:
    """Each on clusters of its own, of the major ``docker-compose.yml`` pins."""

    def test_only_work_over_a_second_old_refuses_it(self, tmp_path):
        """An idle connection does not, nor a transaction just begun; one left open does.

        The young one is begun again for each of five tries, and one let through is enough: a
        busy machine can take over the second to ask."""
        logins = {"OWNER_ROLE_PASSWORD": _password(), "APP_ROLE_PASSWORD": _password()}
        with _started(tmp_path, **logins) as cluster, _session(cluster) as session:
            assert _run_in(session, "SELECT 'idle';") == "idle"
            time.sleep(1.2)
            idle = _tool("refuse_while_in_use", cluster.container)
            assert (idle.returncode, idle.stderr) == (0, "")
            young = []
            while len(young) < 5 and 0 not in young:
                assert _run_in(session, "BEGIN; SELECT 'young';") == "young"
                young.append(_tool("refuse_while_in_use", cluster.container).returncode)
                assert _run_in(session, "ROLLBACK; SELECT 'ended';") == "ended"
            assert young[-1] == 0, young
            assert _run_in(session, "BEGIN; SELECT 'open';") == "open"
            time.sleep(1.2)
            refused = _tool("refuse_while_in_use", cluster.container)
            session.stdin.close()
        assert refused.returncode == 1, refused.stderr
        assert f"  {_DATABASE}: idle in transaction, by {_SUPERUSER} from psql" in refused.stderr

    def test_nothing_is_written_between_the_two(self, tmp_path):
        """A connection open before is ended, a new one's write is refused, the web login's and
        the superuser's, and once writes are allowed again both are taken."""
        app = _password()
        with _started(tmp_path, OWNER_ROLE_PASSWORD=_password(), APP_ROLE_PASSWORD=app) as cluster:
            cluster.superuser(_APP_SHAPED_SCHEMA)
            write = "INSERT INTO budget.accounts (name) VALUES ('x')"
            with _session(cluster) as session:
                assert _run_in(session, "SELECT 'before';") == "before"
                stopped = _tool("stop_writes", cluster.container)
                assert stopped.returncode == 0, stopped.stderr
                assert "terminating connection" in _run_in(session, f"{write};")
                session.stdin.close()
            refused = [cluster.login(_APP, app, write),
                       cluster.login(_APP, app, "CREATE TEMP TABLE t AS SELECT 1")]
            assert [run.returncode for run in refused] == [1, 1]
            assert "read-only transaction" in refused[0].stderr
            with pytest.raises(AssertionError, match="read-only transaction"):
                cluster.superuser("CREATE DATABASE made_meanwhile")
            allowed = _tool("allow_writes; sleep 0.5", cluster.container)
            assert allowed.returncode == 0, allowed.stderr
            taken = cluster.login(_APP, app, write)
            assert taken.returncode == 0, taken.stderr
            assert cluster.superuser("SELECT count(*) FROM budget.accounts") == "1"

    def test_the_old_server_s_way_back_works_as_typed(self, tmp_path):
        """The command printed for a server that is not back, as the tool spells it: it lets a
        read-only one take writes, and waits for a stopped one, whose ``docker start`` returns
        before it answers.

        A test's cluster is in memory, so a stopped one is made again as it starts: seconds
        each time, with a server on its socket alone, which a wait there would take for it."""
        spelled = re.findall(r"^START_OLD=.*$", (REPO_ROOT / _TOOL).read_text(encoding="utf-8"),
                             flags=re.M)
        assert len(spelled) == 1, spelled
        typed = f'{spelled[0]}\nbash -c "$START_OLD"'
        logins = {"OWNER_ROLE_PASSWORD": _password(), "APP_ROLE_PASSWORD": _password()}
        with _started(tmp_path, **logins) as cluster:
            stopped = _tool("stop_writes", cluster.container)
            assert stopped.returncode == 0, stopped.stderr
            allowed = _tool(f"{typed}; sleep 0.5", cluster.container)
            assert allowed.returncode == 0, allowed.stderr
            assert cluster.superuser("SHOW default_transaction_read_only") == "off"
            assert _docker("stop", cluster.container).returncode == 0
            back = _tool(typed, cluster.container)
            assert back.returncode == 0, back.stderr
            assert cluster.superuser("SELECT 1") == "1"

    def test_the_room_a_real_disk_has_is_read(self, tmp_path):
        """A new cluster's files are 30 to 300 MB, and the disk has three times that: only a move
        that asked for a million times them is refused, by both figures."""
        ask = 'compare_pg_majors "$IMAGE" "$1" "$DB_USER"; refuse_without_room'
        logins = {"OWNER_ROLE_PASSWORD": _password(), "APP_ROLE_PASSWORD": _password()}
        with _started(tmp_path, **logins) as cluster:
            image = _docker("inspect", "-f", "{{.Image}}", cluster.container).stdout.strip()
            enough = _tool(ask, cluster.container, IMAGE=image)
            refused = _tool(f"ROOM_FOR_MOVE=1000000; {ask}", cluster.container, IMAGE=image)
        assert (enough.returncode, enough.stderr) == (0, "")
        assert refused.returncode == 1, refused.stdout
        told = re.search(
            r"has (\d+) MB free, and moving it to\s+PostgreSQL \d+ asks for (\d+) MB",
            refused.stderr)
        assert told and int(told[1]) > 0, refused.stderr
        assert 30 <= int(told[2]) / 1000000 <= 300, refused.stderr

    def test_only_what_a_cut_off_move_left_is_deleted(self, tmp_path):
        """Other majors' files and the copy beside a running server's, which goes on answering."""
        logins = {"OWNER_ROLE_PASSWORD": _password(), "APP_ROLE_PASSWORD": _password()}
        with _started(tmp_path, **logins) as cluster:
            running = cluster.superuser(
                "SELECT current_setting('server_version_num')::int / 10000")
            left = f"{cluster.container}-next"
            made = _docker("exec", cluster.container, "mkdir", "-p", *(
                f"/var/lib/postgresql/{name}/docker" for name in ("9", "17", "incoming", "kept")))
            assert made.returncode == 0, made.stderr
            assert _docker("volume", "create", left).returncode == 0
            try:
                done = _tool(f"RUNNING_PG_MAJOR={running}; finish_cut_off_move; "
                             "! cut_off_move_left", cluster.container, left)
            finally:
                _docker("volume", "rm", "--force", left)
            assert (done.returncode, done.stderr) == (0, "")
            listed = _docker("exec", cluster.container, "ls", "/var/lib/postgresql").stdout.split()
            assert listed == [running, "kept"]
            assert cluster.superuser("SELECT 1") == "1"

    def test_a_database_is_made_again_as_it_was(self, tmp_path):
        """Its owner, encoding, grants, settings and connection limit, each table's owner, and
        what the move compares, of the first database and of a lane's left to the superuser."""
        logins = {"OWNER_ROLE_PASSWORD": _password(), "APP_ROLE_PASSWORD": _password()}
        (tmp_path / "old").mkdir()
        (tmp_path / "new").mkdir()
        told = f"""
            SELECT datname, pg_get_userbyid(datdba), pg_encoding_to_char(encoding), datcollate,
                   datconnlimit, {_sorted('datacl')} FROM pg_database ORDER BY 1;
            SELECT d.datname, s.setconfig FROM pg_db_role_setting s
            JOIN pg_database d ON d.oid = s.setdatabase ORDER BY 1;
            SELECT relname, relowner::regrole, {_sorted('relacl')} FROM pg_class
            WHERE relnamespace = 'budget'::regnamespace ORDER BY 1;
            \\c {_LANE}
            SELECT relname, relowner::regrole, {_sorted('relacl')} FROM pg_class
            WHERE relnamespace = 'budget'::regnamespace ORDER BY 1;
        """
        with _started(tmp_path / "old", **logins) as old, \
                _started(tmp_path / "new", **logins) as new:
            old.superuser(_APP_SHAPED_SCHEMA + "INSERT INTO budget.accounts (name) VALUES ('A');")
            handed = old.provision()
            assert handed.returncode == 0, handed.stderr
            old.superuser(f"""
                CREATE DATABASE {_LANE} ENCODING 'SQL_ASCII' LOCALE 'C' TEMPLATE template0;
            """)
            old.superuser(f"""
                ALTER DATABASE {_LANE} SET TimeZone TO 'America/New_York';
                ALTER DATABASE {_LANE} CONNECTION LIMIT 7;
                REVOKE CONNECT ON DATABASE {_LANE} FROM PUBLIC;
                GRANT CONNECT ON DATABASE {_LANE} TO {_APP};
                \\c {_LANE}
                {_APP_SHAPED_SCHEMA}
                INSERT INTO budget.accounts (name) VALUES ('B'), ('C');
            """)
            moved = _tool("dump_databases; load_databases; "
                          'cluster_contents "$1" >"$HOME/old.txt"; '
                          'cluster_contents "$2" >"$HOME/new.txt"',
                          old.container, new.container, HOME=str(tmp_path))
            assert moved.returncode == 0, moved.stderr
            was, now = old.superuser(told), new.superuser(told)
        assert now == was
        assert f"{_LANE}|{_SUPERUSER}|SQL_ASCII|C|7|" in was
        assert f"accounts|{_OWNER}|" in was and f"accounts|{_SUPERUSER}|" in was
        held = (tmp_path / "new.txt").read_text(encoding="utf-8")
        assert held == (tmp_path / "old.txt").read_text(encoding="utf-8")
        assert f"{_LANE}: table budget.accounts 2 rows" in held
