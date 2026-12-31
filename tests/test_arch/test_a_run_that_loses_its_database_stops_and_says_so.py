"""Architecture test: a run whose database goes away partway stops, and says so last (step#7843).

:mod:`tests._lost_database` is the plugin, and ``tests/conftest.py`` registers it.  Each case of
the first class is a real pytest run in a process of its own, over tests written for it.  They
hold real connections to this run's server, under a name of their own, and one test has the
server close every connection of that name, as it closes all of them when the kernel kills one
of its processes.
"""

import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from tests import _worker_database as worker_database
from tests import conftest
from tests._lost_database import LostDatabase, is_lost
from tests._repo_root import REPO_ROOT

#: The nested run's ``conftest.py``: a connection of its own in each process, watched.
_CONFTEST = '''\
import os

import psycopg

from tests._lost_database import LostDatabase

CONNECTION = psycopg.connect(os.environ["PROBE"], autocommit=True)


def pytest_configure(config):
    config.pluginmanager.register(LostDatabase(CONNECTION))
'''

#: What has the server close every connection of the nested run.
_LOSE_IT = '''\
import os

import psycopg
import pytest

from conftest import CONNECTION


def lose_it():
    with psycopg.connect(os.environ["PROBE"], application_name="the one that ends them") as own:
        own.execute(
            "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity"
            " WHERE application_name = %s",
            (CONNECTION.info.get_parameters()["application_name"],),
        )
'''

#: 200 tests that each use the connection as they end, the fourth of which loses it.
_LOST_PARTWAY = _LOSE_IT + '''

@pytest.fixture(autouse=True)
def its_database():
    yield
    CONNECTION.execute("SELECT 1")


@pytest.mark.parametrize("number", range(200))
def test_it(number):
    if number == 3:
        lose_it()
'''

#: 200 tests that each fail as they begin, since it went before the first of them.
_LOST_BEFORE_THE_FIRST = _LOSE_IT + '''

@pytest.fixture(scope="session", autouse=True)
def what_they_share():
    lose_it()
    raise RuntimeError("no server")


@pytest.mark.parametrize("number", range(200))
def test_it(number):
    pass
'''

#: Two tests that pass, the last of which loses it with nothing left to need it.
_LOST_AT_THE_END = _LOSE_IT + '''

def test_it():
    pass


def test_the_last():
    lose_it()
'''

#: One test that fails for a reason of its own.
_NOT_LOST = '''\
def test_it():
    assert False
'''


@pytest.fixture(name="gone")
def _gone() -> Iterator[psycopg.Connection]:
    """A connection to this run's server that the server has closed, and nothing has used since."""
    with psycopg.connect(worker_database.WORKER_ADMIN_URL, autocommit=True) as connection:
        ended = worker_database.ADMIN_CONNECTION.execute(
            "SELECT pg_terminate_backend(%s, 5000)", (connection.info.backend_pid,),
        )
        assert ended.fetchone() == (True,)
        yield connection


class TestARunThatLosesIt:
    """A nested run, read by its exit code and what it printed."""

    @staticmethod
    def _run(folder: Path, tests: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        """Run *tests* in *folder* and return the run that ended.

        It sees no ``PYTEST_*`` variable of this run's: ``pytest-xdist``'s name this worker.
        """
        (folder / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
        (folder / "test_probe.py").write_text(tests, encoding="utf-8")
        environment = {
            name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")
        }
        probe = make_conninfo(
            worker_database.WORKER_ADMIN_URL,
            application_name=f"{worker_database.WORKER_DB_NAME} probe",
        )
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-c", "/dev/null", "--rootdir=.", *arguments, "."],
            cwd=folder,
            env=environment | {"PROBE": probe, "PYTHONPATH": str(REPO_ROOT)},
            capture_output=True, text=True, check=False,
        )

    @pytest.mark.parametrize(("arguments", "processes"), [
        ((), 1), (("-x",), 1), (("-n", "2"), 2),
    ], ids=["one-process", "told-to-stop-at-a-failure", "two-workers"])
    @pytest.mark.parametrize(
        "tests", [_LOST_PARTWAY, _LOST_BEFORE_THE_FIRST], ids=["partway", "before-the-first"],
    )
    def test_it_stops_and_its_last_line_says_so(
        self, tmp_path: Path, tests: str, arguments: tuple[str, ...], processes: int,
    ) -> None:
        """Each process ends at the first test that met the loss, so one error each at the most."""
        ran = self._run(tmp_path, tests, *arguments)

        *_, totals, last = ran.stdout.splitlines()
        assert ran.returncode == pytest.ExitCode.INTERRUPTED, ran.stdout + ran.stderr
        assert last.startswith("[tests] No result: this run's database went away partway")
        passed, errors = re.search(r" (?:(\d+) passed, )?(\d+) errors? in ", totals).groups()
        assert 1 <= int(errors) <= processes
        assert int(passed or 0) + int(errors) < 200
        assert "replacing crashed worker" not in ran.stdout

    @pytest.mark.parametrize(("tests", "status"), [
        (_LOST_AT_THE_END, pytest.ExitCode.OK), (_NOT_LOST, pytest.ExitCode.TESTS_FAILED),
    ], ids=["every-test-had-passed", "a-test-failed-by-itself"])
    @pytest.mark.parametrize("arguments", [(), ("-n", "2")], ids=["one-process", "two-workers"])
    def test_a_run_that_has_a_result_is_left_as_it_is(
        self, tmp_path: Path, tests: str, status: pytest.ExitCode, arguments: tuple[str, ...],
    ) -> None:
        """One that passed whole before the loss, and one that failed with its database there."""
        ran = self._run(tmp_path, tests, *arguments)

        assert ran.returncode == status, ran.stdout + ran.stderr
        assert "No result" not in ran.stdout


class TestTheSuiteHasIt:
    """This suite's processes watch the connection they clone and drop by."""

    def test_the_plugin_watches_the_admin_connection(self, pytestconfig: pytest.Config) -> None:
        """This process's own pytest holds it."""
        plugin = pytestconfig.pluginmanager.get_plugin("lost-database")

        assert isinstance(plugin, LostDatabase)
        assert plugin.connection is worker_database.ADMIN_CONNECTION

    def test_a_connection_nothing_has_used_is_asked(self, gone: psycopg.Connection) -> None:
        """It does not know that the server closed it until a statement is sent."""
        assert not gone.broken

        assert is_lost(gone)
        assert not is_lost(worker_database.ADMIN_CONNECTION)

    def test_a_session_whose_server_has_gone_ends_quietly(
        self, monkeypatch, gone: psycopg.Connection,
    ) -> None:
        """The suite's own end asks it for no drop, which would raise before the totals."""
        dropped = []
        monkeypatch.setattr(conftest, "ADMIN_CONNECTION", gone)
        monkeypatch.setattr(conftest, "drop_worker_database", dropped.append)

        conftest.pytest_sessionfinish()

        assert not dropped
        assert gone.closed

    def test_a_session_whose_server_stands_drops_its_database(self, monkeypatch) -> None:
        """The worker's one name, and then the connection is closed."""
        dropped = []
        with psycopg.connect(worker_database.WORKER_ADMIN_URL, autocommit=True) as connection:
            monkeypatch.setattr(conftest, "ADMIN_CONNECTION", connection)
            monkeypatch.setattr(conftest, "drop_worker_database", dropped.append)

            conftest.pytest_sessionfinish()

            assert dropped == [worker_database.WORKER_DB_NAME]
            assert connection.closed
