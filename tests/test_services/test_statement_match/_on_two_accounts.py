"""One bank line, and the rows on the owner's other accounts it is asked about.

What ``test_money_written_down_on_another_account`` (which rows count) and
``test_what_a_row_on_another_account_is_told`` (what is said of them) both
stage and read (step#5197).
"""

from datetime import date

from app.services.statement_match import (
    Consent,
    PurchaseCreation,
    ReviewedBatch,
    apply_reviewed,
    review_set,
)
from tests._empty import EMPTY_TUPLE
from tests._review_pass import a_scope, as_shown
from tests._statement_rows import a_bank_line, an_import


MERCHANT = "Food Lion"

#: The day of every line and row here that does not say otherwise.
DAY = date(2024, 1, 10)


def a_line(seed_user, account, *, amount="-54.12", merchant=MERCHANT, **more):
    """Stage one line of *account*'s statement, a $54.12 Food Lion charge by default."""
    return a_bank_line(
        seed_user, more.pop("statement", None) or an_import(seed_user, account),
        amount=amount, merchant=merchant,
        posted_on=more.pop("posted_on", DAY),
        description=f"POINT OF SALE ({merchant})", **more,
    )


def held_as(seed_user, account, line):
    """Return what the pass says the books may already hold *line* as, or ``None``.

    Raises:
        AssertionError: When neither ADD door would take the line, which a
            line with a suggestion of its own looks like: ``None`` would then
            say nothing about what is held.
    """
    review = review_set(a_scope(seed_user, account))
    for item in (*review.creatable, *review.recordable_inflows):
        if item.line.line_id == line.id:
            return item.already_held
    raise AssertionError(f"no ADD door takes line {line.id} in this pass")


def press(seed_user, account, *creations, incomes=()):
    """Apply one pass over *account* exactly as submitted, answering for nothing."""
    return apply_reviewed(
        ReviewedBatch(
            transfers=(), consent=Consent.TICKED, matches=(), skips=(),
            creations=tuple(creations), incomes=tuple(incomes),
        ),
        a_scope(seed_user, account),
    )


def into(envelope, line):
    """Return the ADD filing *line* in *envelope*, nothing answered."""
    return PurchaseCreation(
        line_id=line.id, transaction_id=envelope.id,
        reviewed_line=as_shown(line),
    )


def refusal_of(outcome):
    """Return the one refusal of a pass that did nothing else."""
    assert outcome.applied == EMPTY_TUPLE, outcome.applied
    [refusal] = outcome.refused
    return refusal.reason
