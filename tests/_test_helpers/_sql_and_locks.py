"""SQL and locks: captured statements, and the per-owner advisory write lock."""

import gc
import re

from sqlalchemy import event

_IN_PARENTHESES = re.compile(r"\([^()]*\)")
_TABLE_READ = re.compile(r"\bFROM ([a-z_]+\.[a-z_]+)")


def capture_sql_statements(fn):
    """Run ``fn`` while recording every SQL statement the engine emits.

    The statement-capture idiom the advisory-lock suites grade against: it is
    the only way to assert, at the unit level, that a given path DOES or does
    NOT take a lock.  *It graded the ORDER too, the lock taken before the read
    it protects, through ``advisory_lock_precedes``, which task#3084
    deleted once no test called it.*

    It lived as a private ``_capture_statements`` in
    ``tests/test_services/test_pay_period_topup.py`` until the ledger reconciles
    needed the same assertion; ``tests/`` is outside R0801's reach, so a second
    copy would not have been flagged.

    **It captures PARAMETERS as well as text, and that is load-bearing.**
    SQLAlchemy BINDS the lock key, so every acquisition emits the byte-identical
    string ``SELECT pg_advisory_xact_lock(%(pg_advisory_xact_lock_2)s,
    %(pg_advisory_xact_lock_3)s)`` whatever it is locking.  A test that graded
    statement text alone could not tell a per-user lock from a per-account one,
    a per-scenario one, or a constant -- which is exactly what two independent
    adversarial reviews caught it doing.  See :func:`advisory_lock_keys`.

    **It pauses Python's cycle collector while *fn* runs**
    (ruling#4828), so a count measures what the code asks and not when the
    collector last ran.  The session's identity map holds its rows by weak
    reference, and rows that refer to one another are freed only when the
    collector runs, so whether a reader late in a request finds a row an
    earlier reader loaded and let go, or selects it again, turned on whether
    a collection ran between them.  Measured on PR #65's merge commit
    c171f2eee: ``/savings`` read the pricing tables 11 times or 13, at two
    goals or eight, 11 and 11 with the collector off and 13 and 13 with a
    collection after every statement.  Paused, a row is freed only when its
    last reference goes, at the same point on every run.  The prior state is
    restored on every exit path, so a nested capture leaves the collector
    paused for its outer one.

    What a paused count cannot see is a statement production runs only after
    a collection: a later reader's load of rows an earlier reader let go,
    which then come back without what the earlier reader loaded onto them.
    The ``/savings`` case above is such a statement, and card step#4830
    holds it.

    Args:
        fn: A zero-argument callable to run under capture.

    Returns:
        ``(result, statements)`` -- *fn*'s return value and a list of
        ``(statement, parameters)`` pairs in emission order.
    """
    # Pylint: ``import-outside-toplevel`` -- this helper module is imported
    # before the app's extensions are configured in some collection orders.
    from app.extensions import db  # pylint: disable=import-outside-toplevel

    statements: list[tuple] = []

    def _cap(_conn, _cursor, statement, parameters, *_args, **_kwargs):
        statements.append((statement, parameters))

    event.listen(db.engine, "before_cursor_execute", _cap)
    collecting = gc.isenabled()
    gc.disable()
    try:
        result = fn()
    finally:
        event.remove(db.engine, "before_cursor_execute", _cap)
        if collecting:
            gc.enable()
    return result, statements


def without_parentheses(text):
    """Return *text* with every parenthesised part taken out, however deeply nested.

    What is left of a ``SELECT`` is its own words alone: a row of the plan is selected
    with a look-up of its paycheck's first day in its select list
    (``DueDatedMixin.payday``), whose ``FROM`` and ``WHERE`` come first in the text.
    """
    while (outside := _IN_PARENTHESES.sub("", text)) != text:
        text = outside
    return text


def table_read(text):
    """Return the table the ``SELECT`` *text* reads (``"budget.accounts"``), or ``None``.

    Of several joined, the first.  Where it reads from a subquery alone, that one's
    table.  ``None`` for a statement that reads no table.
    """
    found = _TABLE_READ.search(without_parentheses(text)) or _TABLE_READ.search(text)
    return None if found is None else found.group(1)


def took_advisory_lock(statements):
    """Return whether any captured statement acquired the per-user write lock.

    Args:
        statements: The ``(statement, parameters)`` list from
            :func:`capture_sql_statements`.

    Returns:
        ``True`` when at least one statement called ``pg_advisory_xact_lock``.
    """
    return any("pg_advisory_xact_lock" in text for text, _params in statements)


def advisory_lock_keys(statements):
    """Return the ``(namespace, key)`` pairs the captured run actually locked.

    The half :func:`took_advisory_lock` cannot see.  The two-argument
    ``pg_advisory_xact_lock(namespace, key)`` form binds BOTH arguments, so the
    emitted SQL is identical for every key and only the parameters distinguish
    "this locked user 7" from "this locked account 7" or "this locked a
    constant".  Every assertion about WHAT is locked has to come through here.

    The bind names carry SQLAlchemy's positional suffixes
    (``pg_advisory_xact_lock_2`` / ``_3``), so the two values are ordered by
    that trailing integer rather than by dict iteration order.

    Args:
        statements: The ``(statement, parameters)`` list from
            :func:`capture_sql_statements`.

    Returns:
        A list of ``(namespace, key)`` tuples, one per acquisition, in
        emission order (duplicates kept -- a re-entrant double-take is two
        entries, which is itself worth asserting).
    """
    def _suffix(name):
        tail = str(name).rsplit("_", 1)[-1]
        return int(tail) if tail.isdigit() else 0

    keys = []
    for text, params in statements:
        if "pg_advisory_xact_lock" not in text:
            continue
        if isinstance(params, dict):
            values = [params[name] for name in sorted(params, key=_suffix)]
        else:
            values = list(params or ())
        keys.append(tuple(values))
    return keys


#: How long an acquisition the test EXPECTS to be blocked waits before
#: PostgreSQL cancels it -- long enough that the free-key controls never trip
#: it on a loaded host, short enough that a genuinely blocked statement fails
#: the test in under a second.
OWNER_LOCK_BLOCK_TIMEOUT_MS = 750


def owner_lock_key(owner_id):
    """Return the ``(namespace, key)`` pair the owner's write lock is taken on.

    Args:
        owner_id: The owning user's id.

    Returns:
        The pair :func:`advisory_lock_keys` reports for that owner.
    """
    # Deferred like the imports above: this module can be imported before the
    # app's extensions are configured.
    # pylint: disable-next=import-outside-toplevel
    from app.services.user_write_lock import _USER_WRITE_LOCK_NAMESPACE
    return (_USER_WRITE_LOCK_NAMESPACE, owner_id)


class HeldOwnerKey:
    """A second connection holding one owner's write lock until the block ends.

    The pattern every test that proves the lock SERIALISES uses: a transaction
    on its own connection takes the owner's key, the code under test runs and
    must wait, and leaving the block rolls the holder back -- releasing the
    key -- even when an assertion inside it failed.  ``connection`` is open
    for the block, so a test can also write through the holder (committed by
    nothing; rolled back with it).
    """

    def __init__(self, owner_id):
        """Remember whose key to hold.

        Args:
            owner_id: The owner whose write lock the connection takes.
        """
        self.owner_id = owner_id
        self.connection = None

    def __enter__(self):
        """Open the connection and take the key inside its transaction."""
        # pylint: disable-next=import-outside-toplevel
        from sqlalchemy import text
        # pylint: disable-next=import-outside-toplevel
        from app.extensions import db
        namespace, key = owner_lock_key(self.owner_id)
        self.connection = db.engine.connect()
        self.connection.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :owner)"),
            {"ns": namespace, "owner": key},
        )
        return self

    def __exit__(self, *exc_info):
        """Release the key by ending the holder's transaction, then close."""
        self.connection.rollback()
        self.connection.close()


def bound_lock_waits():
    """Bound this session's transaction's lock waits to :data:`OWNER_LOCK_BLOCK_TIMEOUT_MS`.

    Issued on the test's own session.  Under the test client a COMMAND
    request runs in the transaction already open on that session (the app
    context is shared, and :mod:`app.db_transaction` gives only a QUERY its
    own transaction), so the request's acquisition inherits the bound.  It
    only SHORTENS a wait: pair it with :func:`assert_timed_out_on_owner_key`,
    because a timeout on any other lock reads the same.
    """
    # pylint: disable-next=import-outside-toplevel
    from sqlalchemy import text
    # pylint: disable-next=import-outside-toplevel
    from app.extensions import db
    db.session.execute(
        text(f"SET LOCAL lock_timeout = '{OWNER_LOCK_BLOCK_TIMEOUT_MS}ms'"),
    )


def assert_timed_out_on_owner_key(error, owner_id):
    """Assert *error* is a lock timeout on *owner_id*'s write lock, not another.

    A timeout on any other lock -- a row the test holds, or the holder's own
    acquisition -- reads the same in its message, so the statement that timed
    out and its bound key are what is graded.

    Args:
        error: The :class:`~sqlalchemy.exc.OperationalError` raised.
        owner_id: The owner whose key was held.
    """
    assert "lock timeout" in str(error).lower(), error
    assert advisory_lock_keys([(error.statement, error.params)]) == [
        owner_lock_key(owner_id),
    ], error.statement
