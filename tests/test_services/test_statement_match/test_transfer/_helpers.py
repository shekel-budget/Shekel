"""The accounts, lines and calls the TRANSFER door's cases share.

Each case builds its own rows through the ORM and the account factory, never
through the door under test, for the reason ``_builders`` gives.
"""

from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.models.statement_match import StatementMatch
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    TransferCreation,
    make_transfer_from_line,
    review_set,
)
from app.utils.dates import display_today
from tests._test_helpers import create_account_of_type, restate_account_opening

from .._builders import a_bank_line, a_scope, an_import

#: What the bank moved on the line each case presses TRANSFER on.
MOVED = Decimal("500.00")


def a_savings(seed_user, name="Rainy Day"):
    """Return a savings account of the owner's, holding $1,000.00, its books open early."""
    return create_account_of_type(
        seed_user, db.session, "Savings", name,
        anchor_balance=Decimal("1000.00"),
    )


def a_savings_opening_after(seed_user, day):
    """Return Rainy Day, its books restated to open the day after *day*, and that day.

    The other account whose books do not reach a line posted on *day*
    (task#5698): the door refuses it, and the pane says so once it is picked.

    Returns:
        ``(savings, opened)``.
    """
    savings = a_savings(seed_user)
    opened = day + timedelta(days=1)
    restate_account_opening(db.session, savings, opened)
    return savings, opened


def other_books_refusal(day, opened):
    """Return what the pane says of Rainy Day for a line posted on *day*.

    The door says the same with *Nothing was changed.* appended.

    Args:
        day: The line's posting day.
        opened: The day Rainy Day's books open, after *day*.
    """
    return (
        f"Your bank posted this line on {day.isoformat()}, and Rainy "
        f"Day's books open on {opened.isoformat()}, so money moved to it "
        "by then is already inside what they open with.  If this money "
        "really moved to Rainy Day, its books have to start before "
        f"{day.isoformat()} first."
    )


def a_card(seed_user):
    """Return the owner's credit card, owing $500.00, its books open early."""
    return create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("-500.00"),
    )


def a_day(seed_user, offset=5):
    """Return the day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def a_line(
    seed_user, *, account=None, amount=None, posted_on=None, ordinal=0,
    merchant=None,
):
    """Stage one bank line on *account*'s statement, $500.00 leaving it by default.

    Args:
        seed_user: The seeded user bundle.
        account: Whose statement; the seeded Checking by default.
        amount: Signed, positive INTO the account, as a string.
        posted_on: The day the bank posted it; five days into the paycheck
            by default.
        ordinal: The line's ``sequence_in_group``, telling two equal lines
            on one day apart.
        merchant: The merchant the bank names, or ``None`` for none.

    Returns:
        The staged line.
    """
    return a_bank_line(
        seed_user, an_import(seed_user, account),
        amount=amount or str(-MOVED),
        posted_on=posted_on or a_day(seed_user),
        description="ONLINE TRANSFER", sequence_in_group=ordinal,
        merchant=merchant,
    )


def make(
    seed_user, line, other, *, account=None, made_on=None,
    separate_from=frozenset(), loan_month=None,
):
    """Press TRANSFER on *line*, naming *other*, through the door itself.

    **The door, not the batch**: no savepoint stands between a refusal and
    what it may have written, so a case asserting nothing was written grades
    the door's own ordering.  The door is handed the review read now, as the
    batch reads it once its matches have landed.

    Args:
        seed_user: The seeded user bundle.
        line: The bank line.
        other: The account at the other end, or its id.
        account: Whose statement the line is on; Checking by default.
        made_on: The day of the press; the app's today by default.
        separate_from: The transfers the owner said the line is not, each
            as the page showed it (``as_reviewed``); none by default.
        loan_month: Which month a payment into a loan pays
            (``LoanMonthAnswer``); none by default.

    Returns:
        The :class:`~app.services.statement_match.MadeTransfer`.
    """
    other_id = other if isinstance(other, int) else other.id
    scope = a_scope(seed_user, account)
    return make_transfer_from_line(
        TransferCreation(
            line_id=line.id, other_account_id=other_id,
            made_on=made_on or display_today(),
            separate_from=separate_from, loan_month=loan_month,
        ),
        scope,
        review_set(scope),
    )


def transfers_of(seed_user):
    """Return every transfer of the owner's, oldest first."""
    return (
        db.session.query(Transfer)
        .filter(Transfer.user_id == seed_user["user"].id)
        .order_by(Transfer.id)
        .all()
    )


def definitions_of(seed_user):
    """Return every transfer definition of the owner's, oldest first."""
    return (
        db.session.query(TransferTemplate)
        .filter(TransferTemplate.user_id == seed_user["user"].id)
        .order_by(TransferTemplate.id)
        .all()
    )


def matches_of(seed_user):
    """Return every match act of the owner's, oldest first."""
    return (
        db.session.query(StatementMatch)
        .filter(StatementMatch.user_id == seed_user["user"].id)
        .order_by(StatementMatch.id)
        .all()
    )


def nothing_written(seed_user):
    """Whether no transfer, no definition and no match act of the owner's exists."""
    return (
        transfers_of(seed_user) == [] and definitions_of(seed_user) == []
        and matches_of(seed_user) == []
    )


def balance_of(seed_user, account, day):
    """Return what the books say *account* holds at the close of *day*."""
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id, scenario=seed_user["scenario"],
            as_of=day,
        ),
        day,
    )


def side_record(transfer, account):
    """Return *transfer*'s payment record on *account*."""
    (record,) = [
        record
        for record in (*transfer.expense_movements, *transfer.income_movements)
        if record.account_id == account.id
    ]
    return record
