"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_opening_restatement.py``, moved verbatim by ``tools/split``.
"""

from datetime import timedelta
from decimal import Decimal

import sqlalchemy as sa

from app.extensions import db
from app.services.ledger_lines import linked_key
from app.services.transaction_service import delete_transaction, preview_deletion
from tests._events import all_events, paid
from tests._ledger_reads import lines_net, unbudgeted_lines
from tests._test_helpers import (
    create_account_of_type,
    generate_row_of,
    make_expense_template,
)


_ONE_DAY = timedelta(days=1)


#: Every ``budget.account_openings`` row an account carries, oldest RECORDING
#: first, read straight out of SQL.  The append-only claim is about rows that
#: SURVIVE a restatement, so the count and the order are read rather than
#: inferred from what the loader hands back.  The day and the figure are the balance's
#: where the row names one (step#7251).
_ALL_OPENINGS = (
    "SELECT o.id, o.balance_id, coalesce(o.opened_on, h.observed_on) AS opened_on, "
    "coalesce(o.opening_equity, h.anchor_balance) AS opening_equity, o.source_id "
    "FROM budget.account_openings o "
    "LEFT JOIN budget.account_anchor_history h ON h.id = o.balance_id "
    "WHERE o.account_id = :a ORDER BY o.created_at, o.id"
)


#: The constraint's own governing-day function, asked directly.  Going through
#: it rather than re-writing its ``ORDER BY`` here is the point: a hand-written
#: query would agree with the Python loader while the function the CONSTRAINT
#: calls disagreed with both.
_OPENED_ON_IN_SQL = "SELECT budget.account_books_opened_on(:a)"


def _openings(account):
    """Return *account*'s opening rows as tuples, oldest recorded first."""
    return db.session.execute(
        sa.text(_ALL_OPENINGS), {"a": account.id},
    ).fetchall()


def _cash_account(
    seed_user, name, *, anchor_balance=Decimal("1000.00"), kind="Checking",
):
    """Return a fresh Checking account, or one of another cash *kind*, with a known opening.

    **It already carries TWO opening rows, and a test must count from there
    rather than from one.**  ``create_account_of_type`` writes the origination
    and then re-opens the books before anything the fixture could date
    (``open_books_before_the_first_assertion``), because an opening equity is
    the closing balance for its own day and every settle the fixture then
    records has to land after it.  Baselines here are therefore RELATIVE:
    :func:`_opening_count` before, compared after.
    """
    return create_account_of_type(
        seed_user, db.session, kind, name,
        anchor_balance=anchor_balance,
    )


def _opening_count(account):
    """Return how many opening rows *account* carries right now."""
    return len(_openings(account))


def _linked_ledger_total(scenario_id, account, entry_date):
    """Return the net the account's corrections book on its OWN line on one day.

    **Only the linked key, never the counter**, and that distinction is what a
    first version of these cases got wrong: an anchor correction books a
    balanced PAIR, and both legs name the same account, so summing over the
    account returns ``0.00`` for every state and the assertion passes on the
    broken tree and on the fixed one alike.

    Args:
        scenario_id: The scenario.
        account: The account whose own line to total.
        entry_date: The civil day.

    Returns:
        The signed ``Decimal`` net of its lines budgeted in no paycheck that day:
        the opening's on the day the books open, a balance check's on its own.
    """
    return lines_net(
        line
        for line in unbudgeted_lines(db.session, linked_key(account), scenario_id)
        if line.entry_date == entry_date
    )


def _paid_and_deleted(seed_user, period, account):
    """A repeating $25.00 bill of *account*, paid on *period*'s first day and then deleted.

    Its row and its payment are gone, and its item remembers the month (step#5217).

    Returns:
        The day it was paid.
    """
    bill = generate_row_of(
        make_expense_template(
            db.session, seed_user, "25.00", name="Deleted once paid", account=account,
        ),
        period,
    )
    paid(bill, on=period.start_date)
    delete_transaction(bill, seed_user["user"].id, named=preview_deletion(bill).named)
    db.session.flush()
    assert not all_events()
    return period.start_date
