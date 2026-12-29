"""The helpers and constants two or more of this package's parts read: the module-level helpers of
``tests/test_services/test_statement_match/test_income.py``, moved verbatim by ``tools/split``.
"""

from app.extensions import db
from app.models.transaction import Transaction
from app.services.statement_match import (
    Consent,
    IncomeCreation,
    ReviewedBatch,
    apply_reviewed,
)
from tests._filed_lines import add_income, answered
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import


def _a_deposit(seed_user, amount="0.15", **kwargs):
    """Stage one unexplained line of money coming IN.

    Args:
        seed_user: The seeded user bundle.
        amount: Signed, POSITIVE into the account.
        **kwargs: Passed through to :func:`a_bank_line`.

    Returns:
        The staged line.
    """
    return a_bank_line(
        seed_user, an_import(seed_user), amount=amount,
        description="DIVIDEND EARNED (Dividend Earned)",
        merchant=kwargs.pop("merchant", "Dividend Earned"), **kwargs,
    )


def _record(seed_user, line, account=None):
    """Run the door for one line, through a scope derived at the point of use.

    **The ANSWERS are derived at the point of use too**, for the reason the
    scope is (:func:`a_scope`): the door reads them to decide whether the line
    is its own and what it is filed under (**R-HT(a)**), and a stale read would
    answer with rules a case had just replaced.

    Args:
        seed_user: The seeded user bundle.
        line: The bank line to record.
        account: The account being reviewed, defaulting to the seeded one.

    Returns:
        The :class:`~app.services.statement_match.RecordedIncome`.
    """
    return add_income(
        seed_user, IncomeCreation(line_id=line.id), account=account,
    )


def _record_ticked(seed_user, *lines):
    """Apply one pass that ticks *lines* to be added as income, and nothing else.

    Args:
        seed_user: The seeded user bundle.
        *lines: The bank lines, in the order the page sends them.

    Returns:
        The :class:`~app.services.statement_match.BatchOutcome`.
    """
    scope = a_scope(seed_user)
    return apply_reviewed(
        ReviewedBatch(
            transfers=(),
            skips=(), consent=Consent.TICKED, matches=(), creations=(),
            incomes=answered(
                scope, *(IncomeCreation(line_id=line.id) for line in lines),
            ),
        ),
        scope,
    )


def _rows(seed_user):
    """Return every transaction on the seeded account, newest id last.

    Args:
        seed_user: The seeded user bundle.

    Returns:
        The rows.
    """
    return (
        db.session.query(Transaction)
        .filter(Transaction.account_id == seed_user["account"].id)
        .order_by(Transaction.id)
        .all()
    )
