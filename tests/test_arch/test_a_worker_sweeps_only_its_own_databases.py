"""Architecture test: a worker's start-up sweep drops only the databases named for it.

**task#3639**, **ruling#3660**.  ``bootstrap_worker_database``
(``tests/_worker_database.py``) runs as each worker starts and drops leftovers it can
name as its own.  Every run has a cluster of its own, so any other database of the suite's
on it is a LIVE one: another worker's, or a state the run's workers share
(``tests/_seeded_start_states.py``).  Pytest-xdist starts a replacement for a crashed worker
mid-session, under a new id, so the sweep runs while its siblings are between tests with no
connection open.  A sweep that reached past its own names once dropped the states their
tests start from, and every later test that asked for one failed.

The test runs the bootstrap again in this process under a worker id no real worker uses,
on a cluster laid out with one leftover of that id's own, one sibling whose id begins
with the probe's (as ``gw11`` begins with ``gw1``) and one prepared state, none with a
connection.  It grades both directions: the leftover goes, the other two stay.
"""

import os

import pytest

from tests import _seeded_start_states as seeded_states
from tests import _worker_database as worker_database

#: The worker id the bootstrap is run under: no pytest-xdist id (``gw<N>``) and not the
#: single-process one (``main``), so its names are no real worker's.
_PROBE_WORKER = "sweepprobe"

#: The probe's own database, which the bootstrap creates.
_PROBE_DATABASE = f"{worker_database.TEST_DATABASE_PREFIX}_{_PROBE_WORKER}"

#: A database of the probe's own that a dead session left, named by its process as they once
#: were: the sweep's to drop.
_OWN_LEFTOVER = f"{_PROBE_DATABASE}_4242"

#: A sibling worker whose id the probe's is a prefix of.  An unescaped ``_`` in the sweep's
#: pattern would match it.
_SIBLING_DATABASE = f"{_PROBE_DATABASE}1"

#: A state the run's workers share.  A pattern over every name of the suite's would match it.
_PREPARED_STATE = seeded_states.state_database(_PROBE_WORKER)


@pytest.fixture()
def laid_out_cluster():
    """Create the leftover, the sibling's database and the state; drop every probe name after."""
    for name in (_OWN_LEFTOVER, _SIBLING_DATABASE, _PREPARED_STATE):
        worker_database.clone_worker_database(name)
    yield
    for name in (_OWN_LEFTOVER, _SIBLING_DATABASE, _PREPARED_STATE, _PROBE_DATABASE):
        worker_database.drop_worker_database(name)


@pytest.mark.usefixtures("laid_out_cluster")
def test_the_sweep_drops_its_own_leftover_and_no_one_elses(monkeypatch):
    """The probe's own leftover is dropped; the sibling's database and the state are not.

    ``TEST_DATABASE_URL`` is set to its own value first so that the bootstrap's write of
    it is undone with the worker id when the test ends.
    """
    monkeypatch.setenv("TEST_DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setenv("PYTEST_XDIST_WORKER", _PROBE_WORKER)

    assert worker_database.bootstrap_worker_database() == (
        _PROBE_DATABASE, worker_database.WORKER_ADMIN_URL,
    )

    assert not worker_database.database_exists(_OWN_LEFTOVER), (
        f"the sweep left {_OWN_LEFTOVER}, a database named for its own worker, so a "
        "restarted run on a shared cluster would keep one from a dead session"
    )
    dropped = [name for name in (_SIBLING_DATABASE, _PREPARED_STATE)
               if not worker_database.database_exists(name)]
    assert not dropped, (
        f"worker {_PROBE_WORKER}'s start-up sweep dropped {dropped}, which belong to "
        f"another worker or to the whole run: the sweep reaches past its own names"
    )
