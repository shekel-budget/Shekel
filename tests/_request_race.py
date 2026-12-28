"""
Shekel Budget App -- two real requests raced on the owner's write lock

The harness every test that races two of one owner's REQUESTS stages them on:
:func:`race_two_requests`, and the clients it races, :func:`signed_in_clients`.
:func:`run_at_once` lets two acts go at the same moment and holds neither, for
a test that grades what is left once both have run and not which one waited.
Since plan step ``balance:X-bn`` (rulings
**R-CC106**, **R-CC114**) the serialisation a door relies on is the
REQUEST's: every command transaction a signed-in request opens takes its
owner's write lock before it reads any of the owner's data
(:mod:`app.db_transaction`), so the second of two clicks waits there, before
its door has read anything, and then reads the first click's committed work.
Two threads calling a service directly race with no lock at all, which
production never does, so a race is two requests.

**Every race asserts the second request waited on the owner's key**
(:attr:`RaceAnswer.waited`), and that is each race's control: with the
owner's lock removed the second request does not wait there, and the race
fails whatever its outcome assertions would have read.

Built at plan step ``credit_card:CC-5-4a-4`` inside
``tests/test_services/test_cc5_4a4_row_lock_races/test_door_pairs.py``, and
moved here unchanged (the clients from that package's ``_helpers``) when
step#2331 raced a second pair of doors (two removes of a card's terms
versions), so both race on one harness.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sqlalchemy import event, text
from sqlalchemy.orm import Session
from werkzeug.test import TestResponse

from app.extensions import db
from tests._test_helpers import owner_lock_key
from tests._seed_owner_fixtures import log_in_seed_user


#: How long a race waits for a request to reach its commit, or the second
#: request to block, before calling the harness broken.  The cluster's own
#: ``lock_timeout`` is 10 s.  The raw-statement races of
#: ``tests/test_services/test_cc5_4a4_row_lock_races`` wait by it too.
RACE_WAIT_SECONDS = 8.0


def signed_in_clients(app, count=2):
    """*count* clients, each signed in as the seed user.

    Each signs in through the shared sign-in (:func:`log_in_seed_user`), which
    checks the sign-in landed on the owner's page, so a race cannot quietly run
    one client signed out or held at the code form.

    Returns:
        The signed-in clients, in order.
    """
    return [log_in_seed_user(app.test_client()) for _ in range(count)]


#: Whether a backend in THIS database waits, ungranted, for one owner's write
#: lock.  Scoped to the owner's key and to ``current_database()``: a poll of
#: every ungranted lock on the cluster reads a wait on any other lock -- a row
#: lock, another test's key -- as this one, which is how a broken build once
#: passed a race (plan step credit_card:CC-5-4a-4's third checkpoint).
_WAITING_ON_THE_OWNER = text(
    "SELECT EXISTS (SELECT 1 FROM pg_locks "
    "WHERE locktype = 'advisory' AND NOT granted "
    "AND database = (SELECT oid FROM pg_database "
    "WHERE datname = current_database()) "
    "AND classid = CAST(:namespace AS oid) AND objid = CAST(:owner AS oid) "
    "AND objsubid = 2)"
)


@dataclass
class RaceAnswer:
    """What one request came to: its response, and whether it waited on the owner's key.

    ``response`` is ``None`` for a side that is no request (a script's reset).
    """

    response: TestResponse | None = None
    waited: bool = False


def run_at_once(app, first, second):
    """Run *first* and *second* on a thread each, let go at the same moment.

    Each has an app context of its own, so a session and a connection of its
    own, as a production request has.

    Args:
        app: The application.
        first: What one thread runs, with no arguments.
        second: What the other runs.

    Returns:
        ``(what first returned, what second returned)``.  What either raised
        is raised here, on the test's own thread, once both have ended.
    """
    start = threading.Barrier(2, timeout=RACE_WAIT_SECONDS)

    def run(act):
        """*act*, once the other thread is ready too."""
        with app.app_context():
            start.wait()
            return act()

    with ThreadPoolExecutor(max_workers=2) as threads:
        one, two = threads.submit(run, first), threads.submit(run, second)
    return one.result(), two.result()


def _seen_waiting(pending, owner_id):
    """Whether *pending*, a request on its thread, is seen waiting on *owner_id*'s write lock.

    Asked of the database until it is seen, the request ends or
    :data:`RACE_WAIT_SECONDS` have passed.
    """
    namespace, owner_key = owner_lock_key(owner_id)
    deadline = time.monotonic() + RACE_WAIT_SECONDS
    while time.monotonic() < deadline and not pending.done():
        if db.session.execute(
            _WAITING_ON_THE_OWNER, {"namespace": namespace, "owner": owner_key},
        ).scalar_one():
            return True
        time.sleep(0.02)
    return False


def race_two_requests(owner_id, first, second):
    """Race two REQUESTS: *first* held at its commit, *second* started, then both released.

    *first* and *second* are no-argument callables that each issue one
    request and return its response.  Each runs on a thread of its own with
    no app context pushed, so the request pushes its own, with its own
    session, as production gives it.  The first is held at its FIRST commit
    by a ``before_commit`` hook on its thread alone; the second starts once
    it is held, and the test polls for the second waiting on *owner_id*'s
    write lock (:data:`_WAITING_ON_THE_OWNER`).  Then the first commits and
    the second runs to its answer.

    Args:
        owner_id: The owner whose write lock both requests take.
        first: The request that commits first.
        second: The request that arrives while the first is held.

    Returns:
        ``(first_answer, second_answer)``; ``second_answer.waited`` is whether
        the second was seen waiting on the owner's key.

    Raises:
        AssertionError: When the first request never reached a commit -- the
            harness measured nothing.  What either request raised is raised
            here, on the test's own thread, with its traceback.
    """
    held, release = threading.Event(), threading.Event()
    box = {"first": None, "held": False}

    def hold_the_first_commit(_session):
        if threading.get_ident() == box["first"] and not box["held"]:
            box["held"] = True
            held.set()
            release.wait(RACE_WAIT_SECONDS)

    def run_first():
        """*first*, its thread named so that its commit is the one held."""
        box["first"] = threading.get_ident()
        try:
            return first()
        finally:
            held.set()

    event.listen(Session, "before_commit", hold_the_first_commit)
    try:
        with ThreadPoolExecutor(max_workers=2) as threads:
            try:
                one = threads.submit(run_first)
                held.wait(RACE_WAIT_SECONDS)
                assert box["held"], (
                    "the first request never reached its commit -- nothing was "
                    f"held, so nothing raced: {one.result(RACE_WAIT_SECONDS)!r}"
                )
                two = threads.submit(second)
                waited = _seen_waiting(two, owner_id)
                db.session.rollback()
            finally:
                # Before the pool's exit joins the threads, on every path out.
                release.set()
        answers = RaceAnswer(one.result()), RaceAnswer(two.result(), waited)
    finally:
        event.remove(Session, "before_commit", hold_the_first_commit)
    db.session.expire_all()
    return answers
