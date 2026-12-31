"""A run whose database goes away partway stops there, and its last line says so (step#7843).

When the computer runs out of memory the kernel kills one process of a run's PostgreSQL, and the
server then closes every connection it holds.  A worker never opens its one admin connection again
(:mod:`tests._worker_database`), so each test after that is an error.  Of the runs lost so on
2026-12-30 one printed 25,358 lines of errors, and another ended in a traceback with no totals,
xdist having started a new worker in place of one that had ended.  None said that the code was not
at fault.

:class:`LostDatabase` is the plugin that ends such a run, registered by ``tests/conftest.py`` in
every process of it.  It asks the connection each time a test fails, so a run stops at the first
test that met the loss, and one whose tests had all passed by then keeps its result.
"""

import os
from collections.abc import Generator
from contextlib import suppress

import psycopg
import pytest

#: Why the run stops, in pytest's own line above its totals.
_WHY = "this run's database has gone away"

#: The run's last line.
_LAST_LINE = (
    "[tests] No result: this run's database went away partway, so failures above may not be the "
    "code's, and the tests that were left did not run. The usual cause is a computer out of "
    'memory: "journalctl -k" then says "Out of memory". Run it again.'
)


def is_lost(connection: psycopg.Connection) -> bool:
    """Return whether the server has closed *connection*.

    It is asked by a statement: a connection nothing has used since does not know.
    """
    with suppress(psycopg.OperationalError):
        connection.execute("SELECT 1")
    return connection.broken


class LostDatabase:
    """The pytest plugin that ends a run whose database has gone away.

    Attributes:
        connection: This process's own to the run's database server.
    """

    def __init__(self, connection: psycopg.Connection) -> None:
        """Watch *connection*, this process's own to the run's database server."""
        self.connection = connection
        self._no_result = False

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(
        self, item: pytest.Item,
    ) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        """Stop this process after a test that failed with the server gone.

        Asked of a failure in its set-up, its body or its tear-down, since the loss may show
        first in any of them.  xdist hands a worker's reason to the first process, which stops
        the others by it.
        """
        report = yield
        if report.failed and is_lost(self.connection):
            item.session.shouldstop = _WHY
        return report

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        """Settle, in the run's first process, whether the run has a result.

        One that ended well has, whatever has become of its database since.  First, so before the
        suite's own hook closes the connection.  The status is set here because a run told to
        stop at a failure (``-x``) ends by that failure, with the status of a failed test.
        """
        if exitstatus == pytest.ExitCode.OK or "PYTEST_XDIST_WORKER" in os.environ:
            return
        if is_lost(self.connection):
            self._no_result = True
            session.exitstatus = pytest.ExitCode.INTERRUPTED

    def pytest_unconfigure(self, config: pytest.Config) -> None:
        """Say so below pytest's own totals: a session often reads a log's last line alone."""
        if self._no_result:
            config.get_terminal_writer().line(_LAST_LINE)
