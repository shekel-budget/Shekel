"""
Shekel Budget App -- Test Fixtures

Registers the suite's fixtures: a configured test app, a
freshly-cloned per-test database, an authenticated client, and the
data fixtures built on them.  Each is defined in a module beside this
one and registered here by loading that module (task#3565): the app
and the per-test database in ``tests/_app_fixtures.py``, the seeded
owner and its calendars in ``tests/_seed_owner_fixtures.py``, the
other users in ``tests/_other_user_fixtures.py``, the rich datasets in
``tests/_dataset_fixtures.py``, and the cross-page lock's in
``tests/_cross_page_fixtures.py``.  Under them sit the per-worker
database (``tests/_worker_database.py``), the prepared states one can
start from (``tests/_seeded_start_states.py``), the choice between them
(``tests/_own_database.py``) and the profile harness
(``tests/_fixture_profile.py``).  The suite's hooks stay here, but for
the one that makes a test's database, which is with its fixture.

Strategy: each test gets a brand-new database, a copy of
``shekel_test_template`` or of a prepared state built from it, via
``CREATE DATABASE ... TEMPLATE ...`` (Phase 3b of
``docs/audits/test_improvements/test-performance-implementation-plan.md``),
replacing the prior per-test TRUNCATE+reseed cycle.  The per-test
isolation contract (empty ``system.audit_log``, no rows in
``budget.*`` / ``auth.*`` / ``salary.*``, full ref-data seed,
in-process ``ref_cache`` matching the seeded IDs) is bit-for-bit
identical between the two mechanisms -- only the underlying
delivery changes.

The clone uses ``STRATEGY WAL_LOG``.  Phase 3b's original
``STRATEGY FILE_COPY`` was chosen for the reflink path on the dev
box's btrfs PGDATA and is 20x SLOWER on any cluster that has not
switched durability off -- which CI's postgres service container had
not, until 2026-08-18 (since ``bank_import:X-gy`` CI runs the
wrapper's non-durable cluster).  ``clone_worker_database``
(``tests/_worker_database.py``) carries the measurements
and the failures that decision produced; do not restore
``FILE_COPY`` without re-measuring against a durable cluster.
"""

import base64
import os
from typing import IO

import pytest

from scripts.desktop_cores import leave_cores_free
from tests._fixture_profile import _FIXTURE_PROFILE_ENABLED, _profile_print_summary
from tests._lost_database import LostDatabase, is_lost
from tests._machine_room import size_of, take_room
from tests._machine_slots import slots_folder, take_slot
from tests._shard import SHARD_ENV, apply_shard, parse_shard
from tests._worker_count import workers_for
from tests._worker_database import (
    ADMIN_CONNECTION,
    WORKER_DB_NAME,
    drop_worker_database,
    server_processes,
)

# The environment is set here, before any ``app`` module is imported.  Importing
# ``app`` loads the checkout's ``.env`` (``app/config.py``), which fills whatever
# the environment lacks, so a SECRET_KEY set after it would find the developer's
# own key there and keep it.  The configuration itself reads the environment when
# an app is built, by a fixture, and takes from it:
#
# * ``TEST_DATABASE_URL`` -- ``bootstrap_worker_database``, which runs when
#   ``tests._worker_database`` is imported above, sets it to the per-session DSN.
# * ``SECRET_KEY``, which has no fallback (audit finding F-016).
# * ``TOTP_ENCRYPTION_KEY``, the suite's one two-factor key (ruling#3890).
#
# ``HIBP_CHECK_ENABLED``, which turns the breached-password check off, is set
# here too: the app reads it at each call, and a session's first owner may be
# built before any one test's fixtures run.
#
# So the modules imported above import nothing from ``app``, and every
# fixture module (:data:`_FIXTURE_MODULES`), which may, is loaded by
# :func:`pytest_configure`.

# IMPORTANT: SECRET_KEY must be set in the environment BEFORE the
# ``app`` package is imported, which loads ``.env``.  The
# configuration has no fallback default (audit finding F-016), so without
# this setdefault Flask sessions in the test suite would fail to
# sign or verify.  ``setdefault`` so that a developer running pytest
# with their own real key in the environment is not overridden.
# The value is intentionally distinct from any placeholder rejected
# in production and is at least 32 characters.
os.environ.setdefault(
    "SECRET_KEY",
    "test-suite-fixed-key-not-used-in-production-do-not-deploy",
)

# The suite's ONE two-factor encryption key (ruling#3890), written here,
# before any app is built.  ``app.services.mfa_service`` reads the
# environment at each call, so every build, test, worker and run holds this one
# key, and a prepared owner, whose secret is encrypted once when a
# worker builds the state, decrypts in every test that copies it.  Written
# outright rather than ``setdefault``, so a key in the developer's shell or
# ``.env`` is never the run's.  A test needing another key, or none, sets or
# deletes it with ``monkeypatch``, which puts this one back after it.  A
# Fernet key is 32 bytes in url-safe base64, built here from readable bytes so
# the source holds no string the secret scan reads as a credential.
os.environ["TOTP_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(
    b"shekel-test-suite-two-factor-key",
).decode()

# The online breached-password check (audit finding F-086, on by default in
# production) is off for the whole run.  ``hash_password`` runs in every
# owner's set-up, and asking the service each time would take the suite onto
# the network, slow it by an order of magnitude, and turn an outage of that
# service into test failures.  ``app.services.auth_service`` reads the variable
# at each call, so a test of the check itself turns it on with ``monkeypatch``
# after replacing ``requests.get``.
os.environ["HIBP_CHECK_ENABLED"] = "false"

#: The computer's slots, which every run on it shares (:mod:`tests._machine_slots`).
_SLOTS = slots_folder()

#: Where a process keeps the slot it holds while it starts and collects.
_START_SLOT = pytest.StashKey[IO[bytes]]()

#: Where a run's first process keeps its place among the runs that are open.
_ROOM = pytest.StashKey[IO[bytes]]()

#: Every module that defines the suite's fixtures.  Each imports ``app``.
_FIXTURE_MODULES = (
    "tests._app_fixtures",
    "tests._seed_owner_fixtures",
    "tests._cross_page_fixtures",
    "tests._other_user_fixtures",
    "tests._dataset_fixtures",
)


def runs_tests(config):
    """Whether this process runs tests itself, and does not hand them to workers.

    A worker carries ``PYTEST_XDIST_WORKER``; the process that started it carries nothing in
    its environment, and is told by its ``--dist``, which pytest-xdist has settled before
    :func:`pytest_configure`.
    """
    return "PYTEST_XDIST_WORKER" in os.environ or config.getoption("dist", "no") == "no"


def pytest_configure(config):
    """Take a slot to start in, then load the suite's fixtures, once their environment is set.

    First the process that starts the run leaves two cores to the computer's owner
    (:mod:`scripts.desktop_cores`), for itself, its workers and the database server, which its
    admin connection names.  Every process watches its own such connection, to stop once the
    server has gone (:mod:`tests._lost_database`).

    The slot is held through the collection (:func:`pytest_collection_finish`): importing the
    app and collecting keep a processor as busy as a test does.

    pytest calls this after it has read this file to its end, so the variables above are set and
    this worker's database stands before the first module here imports ``app``.  Each module is
    registered as a plugin, as ``pytest_plugins`` would: pytest finds every fixture in it, and
    one added there needs no second mention here.  ``pytest_plugins`` itself is for the
    ``conftest.py`` at the top of the repository alone: any other holding it stops the run if
    pytest reads it once the run has started.
    """
    if "PYTEST_XDIST_WORKER" not in os.environ:
        leave_cores_free([os.getpid()])
        leave_cores_free(server_processes())
    config.pluginmanager.register(LostDatabase(ADMIN_CONNECTION), "lost-database")
    if runs_tests(config):
        config.stash[_START_SLOT] = take_slot(_SLOTS)
    for name in _FIXTURE_MODULES:
        config.pluginmanager.import_plugin(name)


def pytest_collection_finish(session):
    """Give back the slot this process started in, if it runs tests."""
    if _START_SLOT in session.config.stash:
        session.config.stash[_START_SLOT].close()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol():
    """Hold one of the computer's slots for one test, its set-up and tear-down included.

    First of the wrappers, so outside pytest-timeout's own: the time a test waits for its slot
    is no part of the time it is given.
    """
    with take_slot(_SLOTS):
        return (yield)


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_auto_num_workers(config):
    """Answer ``-n auto``, ``pytest.ini``'s own, by the tests this run names.

    ``-n logical``, CI's, asks the same hook: ``None`` leaves that one to pytest-xdist, which
    counts the machine's processors.  Optional, so a run without pytest-xdist
    (``-p no:xdist``) still knows this file.
    """
    if config.option.numprocesses != "auto":
        return None
    return workers_for(config.args, config.invocation_params.dir)


@pytest.hookimpl(tryfirst=True, optionalhook=True)
def pytest_xdist_setupnodes(config):
    """Take this run's place among those open on the computer, before its first worker starts.

    A run's memory is its workers', so it may start them only where there is room
    (:mod:`tests._machine_room`).  pytest-xdist calls this once a run, in the process that hands
    tests out, and never for a run that has no workers or only collects.  The place is held to
    that process's end.  First, so that a run that waits says so before xdist's own hook says its
    workers are created.
    """
    config.stash[_ROOM] = take_room(size_of(config.args, config.invocation_params.dir), _SLOTS)


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report():
    """Fail a collector whose tests or classes carry ``@pytest.mark.xdist_group``.

    The suite has no groups and runs under xdist's default scheduling
    (step#2954), so the marker would keep nothing together: a test that relied
    on it would fail only when the scheduler split it from its partner, which
    is the failure pytest 9.2.0 caused (ruling#3768).  It is a tripwire,
    not a guarantee: nothing structural stops a new test sharing state, so the
    message says where each kind of state belongs instead.

    **A collection error, not a usage error** (ruling#3814).  A failed
    collection report is how pytest itself refuses a bad test definition, and
    xdist forwards one from a worker by design, so the choice stands on an xdist
    that carries a usage error back too (3.9.0, below).  This wrapper's error
    prints under ``-n 0`` and ``-n 2`` and in shards 0/6 and 3/6, since
    collection comes before the shard narrows anything: measured
    2026-11-13 on pytest-xdist 3.8.0 and 2026-12-21 on 3.9.0.  Under xdist the
    other files' tests still run and the run ends red (exit 1), as for any file
    that fails to collect; without it the run stops (exit 2).  A
    ``pytest.UsageError`` raised from ``pytest_collection_modifyitems`` stops
    the run before any test, and on xdist 3.8.0 it said nothing, measured on
    throwaway test files 2026-11-13 and again 2026-12-21: pytest calls
    ``pytest_collection_finish`` in a ``finally``, so the worker reported its
    whole collection, then died on the error, and the controller crashed on
    xdist's own assertion naming one test (exit 3).  3.9.0 carries a worker's
    usage error to the controller, which prints it and exits 4 (xdist's #109,
    measured 2026-12-21).

    Each node is read through ``get_closest_marker``, which finds a mark set on
    it, its class, its module or one of its parameters.  pytest reads a class's
    own marks only when it collects that class, so a class marked by its own
    decorator fails its own report, naming its tests; inside a file whose other
    tests are refused it shows on the run after those are fixed, since pytest
    collects nothing under a collector that failed.

    Yields:
        To pytest's own report of the collector, which comes back as the result.

    Returns:
        pytest.CollectReport: That report, or a failed one naming each test or
        class it collected that carries the marker.
    """
    report = yield
    grouped = [node.nodeid for node in report.result if node.get_closest_marker("xdist_group")]
    if not grouped:
        return report
    return pytest.CollectReport(
        report.nodeid,
        "failed",
        "The suite has no xdist_group (step#2954), so the marker on these "
        "tests would keep nothing on one worker:\n  "
        + "\n  ".join(grouped)
        + "\nA test must hold no state another test reads: its rows in its "
        "own clone of the database, and its process-wide state in a "
        "session-scoped fixture (docs/testing-standards.md, Cluster-state "
        "and process-wide state).",
        [],
        report.sections,
    )


def pytest_collection_modifyitems(config, items):
    """Narrow the collection to one CI shard when ``SHEKEL_TEST_SHARD`` is set.

    CI splits the suite across parallel jobs (plan step ``bank_import:X-gy``);
    each exports ``SHEKEL_TEST_SHARD=<index>/<total>`` and runs only its share.
    Unset -- every local run -- this deselects nothing.  How the split is a
    partition by construction is :mod:`tests._shard`.
    """
    apply_shard(config, items, os.environ.get(SHARD_ENV))


def pytest_report_header():
    """Head the report with the shard when this run is ONE SHARD of the suite.

    Under xdist a shard's deselected items never reach the summary line --
    measured 2026-09-22, a shard of 2,589 read ``2589 passed`` and nothing
    else -- so the report of a run that covered a sixth of the suite reads
    like a whole-suite pass.  A variable left exported in a local shell would
    produce exactly that, green.
    """
    spec = os.environ.get(SHARD_ENV)
    if spec is None:
        return None
    index, total = parse_shard(spec)
    return (
        f"{SHARD_ENV}={spec}: this run is shard {index} of {total} "
        f"(0-based) and runs ONLY that share of the suite"
    )


def pytest_sessionfinish():
    """Drop the per-pytest-worker database if one stands, AND emit the profile summary.

    Pytest invokes this hook at the end of every session -- including
    failed sessions.  The ``own_database`` fixture drops each test's database as
    the test ends and ``setup_database`` drops the bootstrap's, so on
    an ordinary session the name is already free and this drop finds
    nothing; it is there for a session that ended with a database
    standing under the name (a fixture that never reached its
    teardown), and for the process that hands tests to workers, whose
    bootstrap's nothing else drops.  A server that has gone holds nothing to
    drop, and a drop that raised here would leave the run without its totals
    and have xdist start a worker in place of each that ended so
    (:mod:`tests._lost_database`).

    Why the worker's admin connection (not SQLAlchemy):
        Flask-SQLAlchemy 3.x scopes ``db.session`` and ``db.engine``
        to the current app context, and the
        ``pytest_sessionfinish`` hook runs AFTER the session-scoped
        ``app`` fixture has torn down -- there is no active app
        context to bind to.  Wrapping the cleanup in a fresh app
        context would require either keeping the session-scoped app
        alive via module-level state or building a new app, both
        of which add complexity for the same end state.  The per-
        test ``own_database`` fixture already calls ``db.session.remove`` and
        ``db.engine.dispose`` inside its app context after every
        test, so by the time this hook runs there are no live
        SQLAlchemy connections to release -- and the
        ``WITH (FORCE)`` clause severs any backend that did
        escape, at the protocol level.  See
        ``docs/audits/test_improvements/per-worker-database-plan.md``
        Phase 3 for the broader context.  The connection is the one
        every clone and drop of the session went over
        (``tests/_worker_database.py``, ruling#3900), and it is
        closed here, after its last statement.

    Survives SIGKILL imperfectly: a process killed before this hook
    runs leaves an orphan DB.  Where a NEXT session reaches the same
    cluster, its bootstrap drops it via the
    ``shekel_test_{worker_id}_*`` cleanup pass (see
    :func:`bootstrap_worker_database`), so the orphan is at worst a
    temporary disk-space cost between runs.  Under ``./scripts/test.sh``
    since ``balance:X-br-4`` there IS no next session on this cluster --
    it is removed with the container -- and since ``bank_import:X-gy`` CI
    runs every pytest invocation through that wrapper too, so no caller in
    this repository reuses a cluster across sessions any more.

    Profile aggregation:
        When ``SHEKEL_TEST_FIXTURE_PROFILE`` is set, the harness
        printed by :func:`_profile_print_summary` reads every per-
        worker CSV under ``tests/.fixture-profile/`` and writes a
        single summary table to stdout.  Only the xdist controller
        (or, in single-process runs, the test process itself)
        prints; workers are write-only.  The aggregator runs AFTER
        the DB drop so a flaky summary path cannot leave per-
        session databases behind.

    It takes neither of the hook's arguments, since pluggy passes a hook
    only the ones it names: the DB is dropped whatever the exit status,
    because it is throwaway.
    """
    # The prepared states are not dropped, here or anywhere: other workers
    # may still start tests from them, and they go with the run's cluster
    # (``tests/_seeded_start_states.py``).
    try:
        if not is_lost(ADMIN_CONNECTION):
            drop_worker_database(WORKER_DB_NAME)
    finally:
        ADMIN_CONNECTION.close()

    # Only the xdist controller / single-process run aggregates and
    # prints.  Workers (PYTEST_XDIST_WORKER set) are write-only: they
    # already appended their per-test rows to their own CSV during
    # the run, and the controller's pytest_sessionfinish fires after
    # every worker has exited, so by the time we read here every
    # row is on disk.
    if _FIXTURE_PROFILE_ENABLED and not os.environ.get("PYTEST_XDIST_WORKER"):
        _profile_print_summary()
