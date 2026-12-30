"""Shared definitions for the band rule: a payment record exists only under a paid item.

**A payment record sits only under a settled transfer or a settled row**
(step#6229's first Decision, ruling#2030: undoing a payment
removes it, so nothing un-paid holds one).  Three pieces hold it:

* ``ck_transaction_entries_row_payment_is_dated``, a CHECK on the record
  itself: a bill's payment states a day.  A purchase may have none, and so may a
  transfer's side, whose day is worked out as it is read (step#7250);
* the transfer arms below, :data:`PAIR_ARM` and :data:`FIGURE_ARM`;
* the row arm, :data:`ROW_ARM`.

**The transfer arms: a transfer holds its two side records exactly while it is
settled** (plan step ``balance:X-bi-6-4d-2``, design D8; the drift the
balance arc's specification says is "made unrepresentable here").  A
transfer's status is ONE column on ``budget.transfers``, and each side's
payment record hangs off it (``transaction_entries.expense_transfer_id`` /
``income_transfer_id``).  The transfer writer moves
both together (``transfer_service._status.apply_status_to_all_three``), so
every state a door writes is one of three:

* **settled, both sides recorded** -- each side holds one record;
* **settled, neither side recorded** -- a ``$0.00`` close (rulings
  **R-BAL82**, **R-BAL90**, **R-BAL141**: a close of nothing stores no record,
  no day and no link);
* **not settled** -- neither side recorded, and no settled figure.

Two states no door writes are what this rule refuses: a record under a
transfer that is not settled (ruling **R-BAL79**'s "counted once" case, and
ruling **R-BAL140**'s reverse), and a settled transfer with a record on one side
only (ruling **R-BAL147**, which had the readers refuse it).  :data:`BAND_ARM`,
which :data:`PAIR_ARM` took the place of (``c5e08d3f6a41``), refused an UN-dated
record under a settled transfer too.  Until this rule the readers carried branches for
both, and the transfer service carried their repairs (``drifted_sides_only``
with ledger row **BAL-578**, the restore's status repair); the repairs went
with this rule, and the readers' branches with plan step ``X-bi-6-5``'s
third leaf.  The rule grades a transaction only at COMMIT, and one act
stages each state before it commits: the transfer writer
(``transfer_service._status.apply_status_to_all_three``) writes both
records, then the status, so a settle holds records under a transfer
not yet settled, and an undo takes the records off under one still settled,
for the span between.  No reader those branches sat in runs in that span --
it reads each record's books and, for a close at zero, reverses what the
records posted, and walks no plan, no loan settled half and no loan.

**A transfer that is not settled needs no arm of its own**: a record under one the pair
arm refuses, and a figure above zero with no records is refused by the figure
arm, as ``0.00`` is.  The two count dated and un-dated records apart because the band
arm did, whose text is what older revisions installed, over data that held un-dated ones
(a revert kept a transfer's records un-dated until step#6229).

**The figure arm** (:data:`FIGURE_ARM`; plan step ``balance:X-bi-6-4d-2``'s
4d-4 half, rulings **R-BAL365**, **R-BAL366**) ties the transfer's ONE settled
figure (``budget.transfers.settled_figure``) to the same records: a figure
above zero is recorded on BOTH sides, and a transfer recording neither side
stores no figure or -- a ``$0.00`` close -- ``0.00``.  A settled transfer
always states its figure, and a transfer that is not settled never holds
``0.00`` (ruling R-BAL365: "a revert of a $0.00 close clears it").  A side
record holds no figure of its own (``transaction_entries``'
``ck_transaction_entries_side_record_states_no_figure``), so this is the
rule that says WHICH transfers' records may exist at all.

**The row arm** (:data:`ROW_ARM`, step#6229) is the same rule for a bill, a
paycheck or an envelope: a row that is not settled holds no payment record.  It
is ONE WAY.  A settled row may hold none: an envelope closed from its purchases
and a ``$0.00`` close are both paid with no payment record.  Purchases are not
its subject, and a row that is not settled holds them freely.  Either side can
move without the other, so it is attached to both: a payment arriving under a
row, and a row's status changing.  A payment's delete cannot break it.

**The row arm reads the row's status under a lock** (:data:`ROW_WRITE_LOCK`,
the reasoning and the strength :mod:`migrations._deleted_row_infrastructure` measured
for ruling **R-CC96**).  Each check reads committed data only, so a payment and
an undo committing together would each miss the other and leave the state this
refuses.  A payment INSERTED already waits, on that module's own lock at the
insert; a purchase turned into its row's payment by an ``UPDATE`` takes no lock
there, and this one is what makes it wait.  No door of the app does that, and
each holds its owner's write lock besides (plan step ``balance:X-bn``): it is
the raw writer's guarantee.  The lock and the status are read in ONE statement
over the row alone: a join to ``ref.statuses`` under the lock answers no row at
all when the wait ends on a changed status.

**A deferred constraint trigger, because the rule is about two tables at
COMMIT.**  A settle writes the transfer's status, its figure and both
records in one unit of work, in an order the unit of work chooses; between
those statements the state is exactly what the rule forbids.  So the check
is asked of each transfer a statement touched, once the transaction
commits, against what is stored then.  **Every attachment but one carries a
``WHEN`` clause**: a deferred trigger without one queues an event on every
row it watches, and pending events block an ``ALTER TABLE`` later in the
same transaction (the lesson ``opening_infrastructure._movement`` records,
which broke CI twice).  An entry that links no transfer and a transfer whose
status and figure did not move queue nothing.  **The exception is a
transfer's INSERT** (the figure arm's): "settled" is a fact of a
``ref.statuses`` row, which a ``WHEN`` clause cannot read, so a transfer
inserted settled with no figure is graded only by an attachment that fires
on every insert (rulings **R-BAL339**: a refusal is the database's, and
**R-BAL357**: a database refusal is a backstop behind the create's own).
One event per inserted transfer, graded at commit; a later revision that
inserts transfers and then alters ``budget.transfers`` gets no commit between
the two, because the deploy runs the whole chain in ONE transaction
(``scripts/init_database.py``, ruling **R-BAL105**) through
``app.migration_runner.upgrade_to_head``, which commits nothing (ruling
**R-BAL114**).  It must drain the event before the ``ALTER`` instead, with
``SET CONSTRAINTS budget.ck_side_record_figure_on_insert IMMEDIATE``: the
drain :mod:`app.opening_infrastructure` states as ``SET CONSTRAINTS ALL
IMMEDIATE``, and the one ``test_dc02_detects_self_transfer``
(``tests/test_scripts/test_integrity_check/test_the_consistency_checks.py``)
runs.

**The arms are a LITERAL per revision** (:data:`BAND_ARM`, :data:`PAIR_ARM`,
:data:`FIGURE_ARM`, :data:`ALL_ARMS`), the precedent ``opening_infrastructure``
and ``deleted_row_infrastructure`` set: a migration imports the LIVE module,
and a chain replay of an old revision must install what that revision
declared, not what a later step added.  A revision passes the tuple it
censused; the two scripts that materialise a HEAD database pass
:data:`ALL_ARMS`.  The check function is COMPOSED from the arms
(:func:`_check_function_sql`), so a replay of ``e616adf7fe22``'s
``(BAND_ARM,)`` installs the band's text byte for byte.

**Three callers must produce identical infrastructure**, the contract
:mod:`app.append_only_infrastructure` states: the Alembic revisions that
install it (``e616adf7fe22`` the band, ``b7d2e4f19a63`` the figure arm,
``a3e58c0d7b16`` the row arm, ``c5e08d3f6a41`` the pair arm for the band),
``scripts/init_database.py`` and ``scripts/build_test_template.py``.  The
test image's check counts :data:`SIDE_BAND_TRIGGERS` on the baked template,
so a template missing an attachment is rebuilt rather than trusted.

**Caller contract: both tables and the side links must already exist.**
"""

from __future__ import annotations

from typing import Callable

from migrations._deleted_row_infrastructure import ROW_WRITE_LOCK

#: The first arm: a side's record is dated exactly while its transfer is
#: settled.  A later revision that changes the rule adds an arm rather than
#: editing this one's text, so a replay of ``e616adf7fe22`` installs what it
#: declared.
BAND_ARM = "band"

#: The arm that takes the first one's place (``c5e08d3f6a41``, step#7250): a settled
#: transfer holds a record on each side or on neither, and one that is not settled holds
#: none, whether or not a record states a day.  It answers the same events, so it has the
#: band's attachments; the one that watches a side's day has nothing to find in it.
PAIR_ARM = "pair"

#: What says how many records a transfer holds: every arm set names exactly one.
_COUNTS = (BAND_ARM, PAIR_ARM)

#: The second arm (``b7d2e4f19a63``): the transfer's settled figure agrees
#: with its records and its status.  It reads the record counts the band arm, or the
#: pair arm, takes, so it extends whichever stands and means nothing without one.
FIGURE_ARM = "figure"

#: The third arm (``a3e58c0d7b16``, step#6229): a row that is not settled
#: holds no payment record.  Its own function and attachments, so it changes
#: neither of the transfer arms' text.
ROW_ARM = "row"

#: The tuple a HEAD database is made of: every arm but the one another took the place of.
ALL_ARMS: tuple[str, ...] = (PAIR_ARM, FIGURE_ARM, ROW_ARM)

#: The check, asked of one transfer.
_CHECK_FUNCTION = "budget.refuse_a_side_record_off_its_band_for"

#: The trigger function each transfer arm's attachment runs.
_TRIGGER_FUNCTION = "budget.refuse_a_side_record_off_its_band"

#: The trigger function the row arm's two attachments run.
_ROW_FUNCTION = "budget.refuse_a_payment_under_an_unpaid_row"

#: ``(trigger name, schema-qualified table)`` for every attachment, the band's
#: (and the pair arm's) first.  Exported so the image check can count them and a lift can
#: name them.
SIDE_BAND_TRIGGERS: tuple[tuple[str, str], ...] = (
    ("ck_side_record_band_on_insert", "budget.transaction_entries"),
    ("ck_side_record_band_on_update", "budget.transaction_entries"),
    ("ck_side_record_band_on_delete", "budget.transaction_entries"),
    ("ck_side_record_band_on_status", "budget.transfers"),
    ("ck_side_record_figure_on_insert", "budget.transfers"),
    ("ck_side_record_figure_on_change", "budget.transfers"),
    ("ck_row_payment_needs_paid_on_arrival", "budget.transaction_entries"),
    ("ck_row_payment_needs_paid_on_status", "budget.transactions"),
)

#: The rule's opening, over one transfer as it stands at COMMIT.  A transfer
#: that no longer exists has no records to grade (its side keys are NO
#: ACTION, so its records went first).  At most one record per side
#: (``uq_transaction_entries_one_*_side_record``), so two dated records are
#: one per side.
_CHECK_HEAD_SQL = f"""
CREATE OR REPLACE FUNCTION {_CHECK_FUNCTION}(p_transfer_id integer)
RETURNS void AS $$
DECLARE
    v_settled boolean;
    v_dated integer;
    v_undated integer;
"""

#: The figure arm's one variable, declared only when the arm is installed.
_FIGURE_DECLARATION_SQL = "    v_figure numeric(12, 2);\n"

#: The transfer's status and its records, counted: what the band arm and the pair arm
#: each judge.
_COUNT_BODY_SQL = """BEGIN
    IF p_transfer_id IS NULL THEN
        RETURN;
    END IF;
    SELECT s.is_settled INTO v_settled
    FROM budget.transfers x
    JOIN ref.statuses s ON s.id = x.status_id
    WHERE x.id = p_transfer_id;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    SELECT count(*) FILTER (WHERE e.settled_on IS NOT NULL),
           count(*) FILTER (WHERE e.settled_on IS NULL)
      INTO v_dated, v_undated
    FROM budget.transaction_entries e
    WHERE e.expense_transfer_id = p_transfer_id
       OR e.income_transfer_id = p_transfer_id;
"""

#: The band arm's clauses: with the count before them, byte for byte what
#: ``e616adf7fe22`` installed.
_BAND_BODY_SQL = f"""    IF v_settled AND (v_undated > 0 OR v_dated NOT IN (0, 2)) THEN
        RAISE EXCEPTION
            'transfer % is settled but its sides hold % dated and % '
            'un-dated payment record(s): a settled transfer records each '
            'side on its day, or neither side when it closed at zero (rule '
            '{_TRIGGER_FUNCTION})',
            p_transfer_id, v_dated, v_undated;
    END IF;
    IF NOT v_settled AND v_dated > 0 THEN
        RAISE EXCEPTION
            'transfer % is not settled but % of its payment records are '
            'dated: a record is dated only while its transfer is settled '
            '(rule {_TRIGGER_FUNCTION})',
            p_transfer_id, v_dated;
    END IF;
"""

#: The pair arm's clauses, over the same count.
_PAIR_BODY_SQL = f"""    IF v_settled AND v_dated + v_undated NOT IN (0, 2) THEN
        RAISE EXCEPTION
            'transfer % is settled but holds % payment record(s): a settled '
            'transfer records each side, or neither when it closed at zero (rule '
            '{_TRIGGER_FUNCTION})',
            p_transfer_id, v_dated + v_undated;
    END IF;
    IF NOT v_settled AND v_dated + v_undated > 0 THEN
        RAISE EXCEPTION
            'transfer % is not settled but holds % payment record(s): undoing a '
            'payment removes them, and only a settled transfer records one (rule '
            '{_TRIGGER_FUNCTION})',
            p_transfer_id, v_dated + v_undated;
    END IF;
"""

#: The figure arm's clauses, after the band's or the pair's: a state both arms refuse is
#: worded by the first.  The record count is the band's (``v_dated +
#: v_undated``): two records when the figure is above zero, none otherwise,
#: so ONE record is refused whatever the figure.  No ``CASE`` in an ``IF``:
#: PL/pgSQL ends an ``IF``'s condition at its first ``THEN``.
_FIGURE_BODY_SQL = f"""    SELECT x.settled_figure INTO v_figure
    FROM budget.transfers x
    WHERE x.id = p_transfer_id;
    IF v_settled AND v_figure IS NULL THEN
        RAISE EXCEPTION
            'transfer % is settled but stores no settled figure: a settled '
            'transfer states what moved, 0.00 when it closed at zero (rule '
            '{_TRIGGER_FUNCTION})',
            p_transfer_id;
    END IF;
    IF NOT v_settled AND v_figure = 0 THEN
        RAISE EXCEPTION
            'transfer % is not settled but stores a settled figure of 0.00: '
            'the revert of a close of nothing clears its figure (rule '
            '{_TRIGGER_FUNCTION})',
            p_transfer_id;
    END IF;
    IF v_dated + v_undated <> 2 * coalesce(v_figure > 0, false)::integer THEN
        RAISE EXCEPTION
            'transfer % stores a settled figure of % but holds % payment '
            'record(s): a figure above zero is recorded on both sides, and '
            'no figure or 0.00 on neither (rule {_TRIGGER_FUNCTION})',
            p_transfer_id, coalesce(v_figure::text, 'none'),
            v_dated + v_undated;
    END IF;
"""

#: The rule's close.
_CHECK_TAIL_SQL = """END;
$$ LANGUAGE plpgsql
"""

#: The trigger function: the transfer a row names, before and after the event.
_CREATE_TRIGGER_FUNCTION_SQL = f"""
CREATE OR REPLACE FUNCTION {_TRIGGER_FUNCTION}()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_TABLE_NAME = 'transfers' THEN
        PERFORM {_CHECK_FUNCTION}(NEW.id);
        RETURN NULL;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        PERFORM {_CHECK_FUNCTION}(
            coalesce(NEW.expense_transfer_id, NEW.income_transfer_id)
        );
    END IF;
    IF TG_OP <> 'INSERT' THEN
        PERFORM {_CHECK_FUNCTION}(
            coalesce(OLD.expense_transfer_id, OLD.income_transfer_id)
        );
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

#: The row arm's one function, asked of the row as it stands at COMMIT.  A row
#: that no longer exists answers no status, and no refusal.
_CREATE_ROW_FUNCTION_SQL = f"""
CREATE OR REPLACE FUNCTION {_ROW_FUNCTION}()
RETURNS TRIGGER AS $$
DECLARE
    v_row_id integer;
    v_status_id integer;
BEGIN
    IF TG_TABLE_NAME = 'transactions' THEN
        v_row_id := NEW.id;
    ELSE
        v_row_id := NEW.transaction_id;
    END IF;
    SELECT status_id INTO v_status_id FROM budget.transactions
    WHERE id = v_row_id {ROW_WRITE_LOCK};
    IF EXISTS (
        SELECT 1 FROM ref.statuses s
        WHERE s.id = v_status_id AND NOT s.is_settled
    ) AND EXISTS (
        SELECT 1 FROM budget.transaction_entries e
        WHERE e.transaction_id = v_row_id AND e.covers_settlement
    ) THEN
        RAISE EXCEPTION
            'transaction % is not settled but holds a payment record: undoing '
            'a payment removes it, and only a settled row records one (rule '
            '{_ROW_FUNCTION})',
            v_row_id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

#: The arm each attachment belongs to, by trigger name.  An attachment is
#: made only when a revision's arms name its arm, so an arm a later revision
#: adds -- with attachments on columns that revision creates -- is never
#: installed by a replay of ``e616adf7fe22``, whose literal ``(BAND_ARM,)``
#: predates those columns (the per-arm shape of
#: ``deleted_row_infrastructure._arms_rows``).  The band's are the pair arm's too.
_ARM_OF = {
    "ck_side_record_band_on_insert": BAND_ARM,
    "ck_side_record_band_on_update": BAND_ARM,
    "ck_side_record_band_on_delete": BAND_ARM,
    "ck_side_record_band_on_status": BAND_ARM,
    "ck_side_record_figure_on_insert": FIGURE_ARM,
    "ck_side_record_figure_on_change": FIGURE_ARM,
    "ck_row_payment_needs_paid_on_arrival": ROW_ARM,
    "ck_row_payment_needs_paid_on_status": ROW_ARM,
}

#: Each attachment's firing clause, by trigger name: everything ``CREATE
#: CONSTRAINT TRIGGER`` says between the name and ``EXECUTE FUNCTION``.
_FIRING = {
    "ck_side_record_band_on_insert": (
        "AFTER INSERT ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (NEW.expense_transfer_id IS NOT NULL "
        "OR NEW.income_transfer_id IS NOT NULL)"
    ),
    "ck_side_record_band_on_update": (
        "AFTER UPDATE OF settled_on, expense_transfer_id, income_transfer_id "
        "ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (NEW.expense_transfer_id IS NOT NULL "
        "OR NEW.income_transfer_id IS NOT NULL "
        "OR OLD.expense_transfer_id IS NOT NULL "
        "OR OLD.income_transfer_id IS NOT NULL)"
    ),
    "ck_side_record_band_on_delete": (
        "AFTER DELETE ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (OLD.expense_transfer_id IS NOT NULL "
        "OR OLD.income_transfer_id IS NOT NULL)"
    ),
    "ck_side_record_band_on_status": (
        "AFTER UPDATE OF status_id ON {table} "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (OLD.status_id IS DISTINCT FROM NEW.status_id)"
    ),
    # No WHEN: the module docstring says why this one fires on every insert.
    "ck_side_record_figure_on_insert": (
        "AFTER INSERT ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW"
    ),
    # The figure alone: its source is the pairing CHECK's, and the rule
    # never reads it.
    "ck_side_record_figure_on_change": (
        "AFTER UPDATE OF settled_figure ON {table} "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (OLD.settled_figure IS DISTINCT FROM NEW.settled_figure)"
    ),
    # A payment arrives by its INSERT, or by an UPDATE that names another row
    # or turns a purchase into a payment.
    "ck_row_payment_needs_paid_on_arrival": (
        "AFTER INSERT OR UPDATE OF transaction_id, covers_settlement "
        "ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (NEW.covers_settlement AND NEW.transaction_id IS NOT NULL)"
    ),
    "ck_row_payment_needs_paid_on_status": (
        "AFTER UPDATE OF status_id ON {table} "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (OLD.status_id IS DISTINCT FROM NEW.status_id)"
    ),
}


def _check_function_sql(arms: tuple[str, ...]) -> str:
    """Return the check function's ``CREATE`` for *arms*: the count's, then each arm's.

    Composed rather than one literal so a revision's arm tuple decides the
    text: ``(BAND_ARM,)`` yields exactly what ``e616adf7fe22`` installed, a
    function that names no column a later revision adds.
    """
    figure = FIGURE_ARM in arms
    return (
        _CHECK_HEAD_SQL
        + (_FIGURE_DECLARATION_SQL if figure else "")
        + _COUNT_BODY_SQL
        + (_PAIR_BODY_SQL if PAIR_ARM in arms else _BAND_BODY_SQL)
        + (_FIGURE_BODY_SQL if figure else "")
        + _CHECK_TAIL_SQL
    )


def _reject_unknown_arms(arms: tuple[str, ...]) -> None:
    """Refuse an arm set this module cannot build.

    Raises:
        ValueError: When *arms* names an arm this module does not build, or
            does not name exactly one of :data:`BAND_ARM` and :data:`PAIR_ARM` -- which
            every arm set needs: the figure
            arm reads the record counts and attaches nothing that
            grades a record on its own, and no revision holds the row arm
            without one.
    """
    builds = (*_COUNTS, FIGURE_ARM, ROW_ARM)
    unknown = tuple(arm for arm in arms if arm not in builds)
    if unknown:
        raise ValueError(
            f"apply_side_band_infrastructure: unknown arm(s) {unknown}; this "
            f"module builds {builds}."
        )
    if sum(arm in arms for arm in _COUNTS) != 1:
        raise ValueError(
            f"apply_side_band_infrastructure: {arms} must name exactly one of {_COUNTS}, "
            "which every other arm extends; a database with no band rule is "
            "remove_side_band_infrastructure."
        )


def apply_side_band_infrastructure(
    executor: Callable[[str], object], *, arms: tuple[str, ...],
) -> None:
    """Make the band rule equal exactly *arms*.

    The functions are created or replaced, then every attachment is dropped
    and the named arms' made again -- PostgreSQL has no ``CREATE TRIGGER IF
    NOT EXISTS`` -- so a second run leaves exactly what the first did.  The row
    arm's function is dropped where *arms* does not name it, so a downgrade is
    the same call naming one fewer.

    **Nothing is legalised here**: the rule grades what a transaction leaves,
    never a row already stored.  A revision that installs an arm refuses to run
    while a stored transfer or row breaks it (``e616adf7fe22``'s census,
    ``a3e58c0d7b16``'s).

    Args:
        executor: Single-argument callable that runs a SQL string -- ``op.execute``
            inside a migration, ``lambda s: session.execute(text(s))``
            elsewhere.  Errors propagate; the caller owns the transaction.
        arms: The arms this database's rule consists of: a migration's
            literal tuple, or :data:`ALL_ARMS` for a HEAD database.

    Raises:
        ValueError: From :func:`_reject_unknown_arms`.
    """
    _reject_unknown_arms(arms)
    executor(_check_function_sql(arms))
    executor(_CREATE_TRIGGER_FUNCTION_SQL)
    if ROW_ARM in arms:
        executor(_CREATE_ROW_FUNCTION_SQL)
    for name, table in SIDE_BAND_TRIGGERS:
        executor(f"DROP TRIGGER IF EXISTS {name} ON {table}")
        arm = _ARM_OF[name]
        if arm in arms or (arm == BAND_ARM and PAIR_ARM in arms):
            function = _ROW_FUNCTION if arm == ROW_ARM else _TRIGGER_FUNCTION
            executor(
                f"CREATE CONSTRAINT TRIGGER {name} "
                f"{_FIRING[name].format(table=table)} "
                f"EXECUTE FUNCTION {function}()"
            )
    if ROW_ARM not in arms:
        executor(f"DROP FUNCTION IF EXISTS {_ROW_FUNCTION}()")


def remove_side_band_infrastructure(executor: Callable[[str], object]) -> None:
    """Drop every attachment, then every function -- the downgrade's half.

    Args:
        executor: As :func:`apply_side_band_infrastructure`.
    """
    for name, table in SIDE_BAND_TRIGGERS:
        executor(f"DROP TRIGGER IF EXISTS {name} ON {table}")
    executor(f"DROP FUNCTION IF EXISTS {_TRIGGER_FUNCTION}()")
    executor(f"DROP FUNCTION IF EXISTS {_CHECK_FUNCTION}(integer)")
    executor(f"DROP FUNCTION IF EXISTS {_ROW_FUNCTION}()")
