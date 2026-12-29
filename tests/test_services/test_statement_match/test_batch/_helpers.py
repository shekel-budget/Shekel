"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_match/test_batch.py``, moved verbatim by ``tools/split``,
and :func:`_what_moved`, what two runs of the same acts are compared by.
"""

from app.extensions import db
from app.models.transaction import Transaction
from app.services import statement_match
from app.services.statement_match import PurchaseCreation, Consent, ReviewedBatch

from tests._events import all_events
from tests._filed_lines import answered
from tests._match_submission import a_submission
from tests._review_pass import a_scope


def _batch(seed_user, matches=(), creations=(), incomes=(), skips=()):
    """Apply one reviewed pass over the seeded account.

    Args:
        seed_user: The seeded user bundle.
        matches: :class:`~app.services.statement_match.MatchSubmission` values.
        creations: :class:`PurchaseCreation` values.
        incomes: :class:`~app.services.statement_match.IncomeCreation` values
            (ruling **bank_import:R-GW**).
        skips: :class:`~app.services.statement_match.SkipRequest` values
            (ruling **bank_import:R-JG**, plan step ``bank_import:X-gj-4b``).

    Returns:
        The :class:`~app.services.statement_match.BatchOutcome`.
    """
    # DERIVED HERE, so every pass sees the rows this test has staged.  The
    # ROUTE is what builds one in the app; a door that built its own would
    # force its caller to derive a second time for the refusal render.
    scope = a_scope(seed_user)
    return statement_match.apply_reviewed(
        ReviewedBatch(
            transfers=(),
            consent=Consent.TICKED,
            matches=tuple(matches),
            creations=answered(scope, *creations),
            incomes=answered(scope, *incomes),
            skips=tuple(skips),
        ),
        scope,
    )


def _match(seed_user, lines=(), transactions=(), entries=(), residual=None):
    """Return one match item naming exactly these subjects.

    **The reviewed state comes off a freshly derived pass**, exactly as the
    screen's would (plan step ``bank_import:X-f6d-3``): a batch item carries
    the figure and revision the owner was looking at, and the door refuses one
    whose row has moved since.  Deriving here rather than taking the caller's
    scope keeps the helper's contract the same as it was -- a case that wants
    a STALE item builds one deliberately, and several in this package do.
    """
    return a_submission(
        a_scope(seed_user),
        lines=lines, transactions=transactions, entries=entries,
        residual=residual,
    )


def _creation(line, *, transaction_id=None, new_envelope=None):
    """Return one creation item for *line*."""
    return PurchaseCreation(
        line_id=line.id,
        transaction_id=transaction_id,
        new_envelope=new_envelope,
    )


def _what_moved():
    """Return every event stored, as what two runs of the same acts must agree on.

    No id is in it: what a run creates takes the next one, and rolling the run back
    does not hand it back, so the second run's differ and nothing about its money does.

    Returns:
        A sorted list, one tuple of texts an event: the plan it was for, what it is and
        is called, how much and who said so, and the days and balance the tables hold
        for it.
    """
    names = {txn.id: txn.name for txn in db.session.query(Transaction)}
    return sorted(
        (
            names[share.plan.id], one.kind.value, one.description,
            str(share.amount), share.said_by.value, str(one.held_happened_on),
            str(one.side.held_bank_day), str(one.side.in_balance_id),
        )
        for one in all_events() for share in one.shares
    )
