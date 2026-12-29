"""Transfers made from a bank line by its page's TRANSFER press, and what the press is made with:
the accounts at the other end, the line itself, and the other account's statement already matched.

Each account and line is built through the ORM and the account factory, never through the
door under test: a broken door cannot then break the case that would have caught it.
"""

from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.models.transfer import Transfer
from app.services import statement_match
from app.services.statement_match import TransferCreation, make_transfer_from_line, review_set
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_of_type, restate_account_opening

#: What the bank moved on the line each case presses TRANSFER on.
MOVED = Decimal("500.00")


def shown_by_the_other_statement(seed_user, transfer, account, *, amount, posted_on):
    """Match a line on *account*'s statement to *transfer*'s side there.

    Args:
        seed_user: The seeded user bundle.
        transfer: The transfer, planned or settled.
        account: The account at the transfer's other end from the case's.
        amount: The line's signed figure, as a string, positive INTO
            *account*: the transfer's own, so the match needs no residual.
        posted_on: The day the bank posted it.

    Returns:
        The matched line.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user, account), amount=amount,
        posted_on=posted_on, description="ONLINE TRANSFER",
    )
    scope = a_scope(seed_user, account)
    statement_match.accept_match(
        a_submission(scope, lines=[line], transfers=[transfer]), scope,
    )
    db.session.flush()
    return line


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


def a_transfer_line(
    seed_user, *, account=None, amount=None, posted_on=None, ordinal=0, **more,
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
        **more: Anything else :func:`~tests._statement_rows.a_bank_line` takes, such as the
            merchant the bank names.

    Returns:
        The staged line.
    """
    return a_bank_line(
        seed_user, an_import(seed_user, account),
        amount=amount or str(-MOVED),
        posted_on=posted_on or a_day(seed_user),
        description="ONLINE TRANSFER", sequence_in_group=ordinal, **more,
    )


def make_transfer(seed_user, line, other, *, account=None, **answers):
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
        **answers: What else the owner told the page, as
            :class:`~app.services.statement_match.TransferCreation` holds it:
            ``separate_from``, the transfers they said the line is not, each
            as the page showed it (``as_reviewed``), and ``loan_month``, which
            month a payment into a loan pays (``LoanMonthAnswer``).  None by
            default.

    Returns:
        The :class:`~app.services.statement_match.MadeTransfer`.
    """
    other_id = other if isinstance(other, int) else other.id
    scope = a_scope(seed_user, account)
    return make_transfer_from_line(
        TransferCreation(line_id=line.id, other_account_id=other_id, **answers),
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
