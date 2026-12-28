"""The account a transfer lands on, and a transfer its statement has already shown.

step#5047, ruling#5258 and ruling#5460.  A bank line matched to one side of a
transfer at another amount writes the bank's figure to the transfer, unless
the other account's statement has already matched the other side: the two
banks then disagree, and the door refuses.  A case about that refusal has the
other statement match first, through the door, as an owner would.
"""

from decimal import Decimal

from app.extensions import db
from app.services import account_service, statement_match

from tests._match_submission import a_submission
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import open_books_before_the_first_assertion

from ._filing_and_the_pass import a_scope


def a_savings_account(seed_user):
    """Return a second account of the owner's, holding $100.00, for a transfer to land on.

    **Its BOOKS open before the bootstrap period** (plan step X-f3c-2b, ruling
    **R-HG**).  Its balance is typed on the period's first day, which would open
    them there too, while a case's transfer may settle on that same day: an
    opening equity is its own day's CLOSING balance, so that settle would be
    inside it.

    Args:
        seed_user: The seeded user bundle.

    Returns:
        The :class:`~app.models.account.Account`.
    """
    savings = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=seed_user["account"].account_type_id,
            name="Savings",
            anchor_balance=Decimal("100.00"),
            observed_on=seed_user["bootstrap_period"].start_date,
        )
    )
    db.session.flush()
    open_books_before_the_first_assertion(db.session, savings)
    return savings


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
