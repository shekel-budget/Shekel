"""Stepping a database built at head down to an older schema, for a case about a revision below it.

Each function here runs one revision's ``downgrade()``, or several in their order, and says
what of head's schema the revisions below it cannot read.  Moved out of :mod:`._migrations`,
which runs and loads a migration.
"""

from sqlalchemy import text

from ._migrations import (
    load_migration_module,
    number_an_older_writers_rows,
    run_migration_callable,
)

#: Step#1034's revision dropping the old Credit shape's columns
#: (``b7bf7238c785``), whose ``downgrade()`` is the one statement that puts
#: them back.
_OLD_CREDIT_DROP_REVISION_FILE = (
    "b7bf7238c785_every_row_names_a_definition_and_a_due_date.py"
)


#: Step#1034's revision deleting Credit's ``ref.statuses`` row
#: (``41dcb2a1f33f``), whose ``downgrade()`` puts it back under a new id.
_CREDIT_STATUS_REVISION_FILE = "41dcb2a1f33f_credit_leaves_the_status_list.py"


#: step#6229's revision, whose ``downgrade()`` lets a payment record stand
#: with no day, and under an item that is not paid, again.
_PAYMENT_RULE_REVISION_FILE = (
    "a3e58c0d7b16_a_payment_stands_only_under_a_paid_item.py"
)


#: step#6236's revision, whose ``downgrade()`` writes a bill row's own copy of its
#: payment's day, its basis and its balance back.
_ROW_DAY_REVISION_FILE = "f0efafc440bd_a_bills_day_is_its_payments.py"


def _the_bill_row_says_its_day(connection) -> bool:
    """Whether ``budget.transactions`` has a ``settled_on``: *connection* is below step#6236."""
    return connection.execute(text(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'budget' "
        "AND table_name = 'transactions' AND column_name = 'settled_on'"
    )).scalar() is not None


def give_the_bill_row_its_day_back(db_session):
    """Run ``f0efafc440bd``'s downgrade, for a case about any revision below it.

    The suite's database is built at head, where ``budget.transactions`` has no
    ``settled_on``, ``settled_day_basis_id`` or ``reconciled_by_id`` (step#6236).  Every
    revision below it may name them.

    **``closed_on``, which it takes away, is put back empty**, so the mapped class, which is
    head's, still reads and writes the table.

    It does not come back up, for
    :func:`step_down_through_the_transfer_column_drop`'s reason.  Skipped where the columns
    are already there, so a case may come through two of these helpers.

    Args:
        db_session: The test ``db.session``.  Committed.
    """
    if _the_bill_row_says_its_day(db_session.connection()):
        return
    run_migration_callable(
        load_migration_module(_ROW_DAY_REVISION_FILE).downgrade, db_session,
    )
    db_session.execute(text(
        "ALTER TABLE budget.transactions ADD COLUMN closed_on DATE"
    ))
    db_session.commit()


def with_the_bill_rows_day_back(step):
    """Return an older revision's *step*, to be run below ``f0efafc440bd``.

    As :func:`with_the_envelope_flag_back`'s: down through step#6236's revision, *step*, and
    back up, all in the one transaction, so the case goes on reading rows through the app.
    A row *step* writes gets its ``closed_on`` from the day it wrote.  *step* alone on a
    database already down there, as a helper that planted an older state leaves it.

    Args:
        step: The older migration module's ``upgrade`` or ``downgrade``.

    Returns:
        A callable of no arguments, for :func:`run_migration_callable`.
    """
    revision = load_migration_module(_ROW_DAY_REVISION_FILE)

    def run():
        """Down to the row's own day, *step*, and back up."""
        if _the_bill_row_says_its_day(revision.op.get_bind()):
            step()
            return
        revision.downgrade()
        step()
        revision.upgrade()

    return run


def step_down_through_the_payment_rule(db_session):
    """Run ``a3e58c0d7b16``'s downgrade: a kept, un-dated payment is storable again.

    The suite's database is built at head, where a payment record always has a
    day and stands only under a paid item (step#6229).  Every revision below it
    crossed data that held the other state, so a case that plants one steps down
    first.  Skipped where the CHECK is already gone, so a case may plant twice.

    It does not come back up, for
    :func:`step_down_through_the_transfer_column_drop`'s reason: each case's
    database is its own, and the upgrade would delete what the case planted.

    Args:
        db_session: The test ``db.session``.  Committed.
    """
    if db_session.execute(text(
        "SELECT 1 FROM pg_constraint "
        "WHERE conname = 'ck_transaction_entries_payment_record_is_dated'"
    )).scalar() is None:
        return
    give_the_bill_row_its_day_back(db_session)
    run_migration_callable(
        load_migration_module(_PAYMENT_RULE_REVISION_FILE).downgrade, db_session,
    )


#: step#6536's revision, whose ``downgrade()`` gives every row of a definition a due
#: date again and puts back the rules requiring one.
_EMPTY_DUE_DATE_REVISION_FILE = "e5a91c7d3f28_a_due_date_may_be_empty.py"


def require_a_due_date_again(db_session):
    """Run ``e5a91c7d3f28``'s downgrade: every row of a definition states a due date.

    The suite's database is built at head, where a one-time item given no due date
    stores none (step#6536).  Every revision below it reads the column as always
    filled.  It does not come back up, for
    :func:`step_down_through_the_transfer_column_drop`'s reason.

    Args:
        db_session: The test ``db.session``.  Committed.
    """
    give_the_bill_row_its_day_back(db_session)
    run_migration_callable(
        load_migration_module(_EMPTY_DUE_DATE_REVISION_FILE).downgrade, db_session,
    )


def let_a_due_date_be_empty(db_session):
    """Run ``e5a91c7d3f28``'s upgrade: the due dates the app filled in are cleared.

    Args:
        db_session: The test ``db.session``, :func:`require_a_due_date_again` having run
            on it.  Committed.
    """
    run_migration_callable(
        load_migration_module(_EMPTY_DUE_DATE_REVISION_FILE).upgrade, db_session,
    )


def step_down_through_the_old_credit_drop(db_session):
    """Run the downgrades of ``41dcb2a1f33f`` and ``b7bf7238c785``: the old Credit shape, empty.

    **The ONE statement of what a migration case below step#1034's column drop
    does first** (its task#5587).  The suite's database is built at head, where
    ``budget.transactions`` has no ``credit_payback_for_id``,
    ``budget.transaction_entries`` no ``is_credit`` or ``credit_payback_id``,
    ``template_id`` and ``due_date`` are NOT NULL, and
    ``ck_transactions_one_pricing_link``,
    ``ck_transactions_template_row_needs_due_date`` and
    ``ck_transactions_carry_names_a_definition`` are gone.  A lower revision
    whose statements name one of those, or a case that plants a row a lower
    revision held (a CC Payback, a flagged purchase, a row with no definition
    or no date), fails at head; the downgrade puts each back as
    ``078c307c3932`` left it, every column empty.  Credit's ``ref.statuses``
    row goes back first (its task#5818), as ``flask db downgrade`` walks them:
    those revisions' rows are stored in it, and no enum member names it, so a
    case reads its id by name.  Before either,
    :func:`require_a_due_date_again` and :func:`step_down_through_the_payment_rule`:
    every revision down there crossed rows that all stated a due date, and rows
    holding a kept payment.

    A row a lower revision writes names no price series
    (:func:`number_an_older_writers_rows`).

    It does not come back up, for
    :func:`step_down_through_the_transfer_column_drop`'s reason: each case's
    database is its own.

    Args:
        db_session: The test ``db.session``.
    """
    number_an_older_writers_rows(db_session)
    require_a_due_date_again(db_session)
    step_down_through_the_payment_rule(db_session)
    for filename in (_CREDIT_STATUS_REVISION_FILE, _OLD_CREDIT_DROP_REVISION_FILE):
        run_migration_callable(load_migration_module(filename).downgrade, db_session)


def step_down_through_the_transfer_column_drop(db_session):
    """Run the downgrades of revisions ``93610f087ad4``, ``1712c506ee99`` and ``c956c1d83108``.

    **The ONE statement of what a migration case below plan step
    ``balance:X-bi-6-5``'s column drop does first** (card step#1844).  The
    suite's database is built at head, where ``budget.transactions`` has no
    ``transfer_id``, so a lower revision whose upgrade or downgrade names the
    column -- ``82f7b7ed4332``'s twins, ``c4a4e7d1b9f2``'s row-only deleted-row
    rule, ``596408fab6f1``'s pricing CHECK -- fails on it.  In order:

    1. ``93610f087ad4`` puts back the stored ledger's tables, EMPTY, with
       their reference rows (task#4783): the next revision down
       alters two of them, and the cases' own revisions name them.
    2. ``1712c506ee99`` puts back the journal entries' two old links (card
       step#1845): both columns, EMPTY, since it deleted every entry that
       carried one and re-creates none (ruling#1867), with their keys,
       their two partial indexes and both reference rows.
    3. ``c956c1d83108`` puts back the column (EMPTY: no row names a transfer),
       its key, its two indexes, its two CHECKs and the ``parent_transfer``
       source.  The twin copy that revision dropped is not re-created
       (ruling#1851), and ``82f7b7ed4332``'s downgrade reads a missing copy as an
       empty one.

    Step#1034's drop goes first (:func:`step_down_through_the_old_credit_drop`):
    ``c956c1d83108``'s downgrade re-cuts ``ck_transactions_one_pricing_link``
    over ``credit_payback_for_id``, which only that downgrade puts back.

    The case then walks its own revisions exactly as it did before the drops.
    **It does not come back up**, deliberately: each case's database is its
    own and is dropped after it, and the upgrades would delete the legacy
    entries and drop the twin copy a revision below had written for the case
    to read.

    Args:
        db_session: The test ``db.session``.
    """
    step_down_through_the_old_credit_drop(db_session)
    for filename in (
        "93610f087ad4_the_stored_ledger_s_tables_go.py",
        "1712c506ee99_a_ledger_entry_links_only_its_movement.py",
        "c956c1d83108_a_transaction_names_no_transfer.py",
    ):
        run_migration_callable(
            load_migration_module(filename).downgrade, db_session,
        )
