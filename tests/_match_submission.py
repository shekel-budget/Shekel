"""What the match page posts back for the rows a review pass offers.

It and the review pass it reads import nothing of :mod:`tests._events`, so that and every helper
built on it can use what is here.
"""

from decimal import Decimal

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.statement_match import (
    MatchSubmission,
    ReviewedDifference,
    ReviewedRow,
    RowKind,
    as_reviewed,
)
from tests._review_pass import as_shown


def a_submission(
    scope, *, line=None, transactions=(), entries=(), residual=None,
    attributed=None, transfers=(),
):
    """Return the submission a screen rendered from *scope* would post back.

    **It reads the reviewed state out of the SCOPE rather than inventing one**,
    which is what makes these tests exercise the real two-moment flow: the
    screen renders a candidate, the owner ticks it, and the door reconciles
    what was ticked with what it finds (finding **N-336**, plan step
    ``bank_import:X-f6d-3``).  A helper that stamped a figure of its own would
    make every case agree with itself by construction, and the staleness guard
    would be untested by every test that uses it.

    A row the scope does NOT offer is carried as the ORM row states it.  That
    is not a fallback that hides a mistake: those cases are the ones asserting
    the door refuses a row it never offered, and ``resolve_rows`` refuses them
    before the reconciliation is reached -- so what the token says about them
    cannot change the outcome, and a helper that raised here would make the
    refusal untestable.

    **A transaction is ticked AS THE SCREEN OFFERS IT** (plan step
    ``credit_card:CC-5-4a-1``, ruling **R-CC43**, developer 2026-09-21: *the
    MOVEMENT is the subject of every settled match; a row is a candidate only
    while Projected*).  A Projected row is offered as itself and ticked as a
    TRANSACTION; a settled row is offered as its covering movement and ticked
    as a SETTLEMENT, so a case that settles a bill and then matches it names
    what the owner would tick -- the payment -- and its assertions about the
    day, the figure and the ledger grade the same act they always did.  A
    row offered neither way falls back to the not-offerable token above.
    Developer confirmation 2026-09-21 (rule 5): "Confirm A, B and C as rule-5 re-expressions under
    R-CC43 -- the member names the payment; a day moves through the seam that mirrors it; a settled
    row is ticked as its payment."

    **A still-planned TRANSFER is ticked as its LEG on the scope's account**
    (leaf ``balance:X-bi-6-4c-1``, rulings **R-BAL87**, **R-BAL159**): each
    of *transfers* names ``(LEG, transfer id)``, the key the screen offers,
    where a case handed the transfer's shadow row in *transactions* before
    that leaf.  A transfer the scope does not offer as a leg takes the same
    not-offerable fallback, keyed by the transfer and revised by its counter.
    Developer approval 2026-09-30 (rule 5): "Yes, inputs only (Recommended)".

    **A PAID transfer is ticked as its side's RECORD on the scope's account**
    (leaf ``balance:X-bi-6-4d-2``), the leg's twin of the settled row above:
    a side whose money has moved is offered as its dated record, a
    SETTLEMENT (ruling **R-BAL80**), which hangs off the transfer by its side
    link since that leaf, where a case handed the side's shadow row in
    *transactions* until then.
    Ruling **R-BAL167**'s class 4, a shared helper re-expressed.

    Args:
        scope: The pass being submitted against
            (:func:`a_scope`).
        line: The bank line row, or ``None`` for a body that named none.  **It is carried AS
            IT STANDS when this helper reads it** (plan step ``bank_import:X-f6b-2``, ruling
            **R-BI14**): the day the bank says it was made, by the package's
            own :attr:`~app.utils.bank_line_days.BankDays.made_on` --
            the two-moment flow the rows already have.  A case about a day
            RESTATED between render and Apply builds the submission first
            and moves the day afterwards, exactly as a screen would be
            stale.
        transactions: Transaction rows, each resolved to the subject the
            screen offers for it.
        entries: Purchases, and the payments of bills, each the
            :class:`~tests._events.Event` it is.
        transfers: Transfer rows, each ticked as its leg on the scope's
            account (leaf ``balance:X-bi-6-4c-1``), or as that side's record
            once it is paid (leaf ``balance:X-bi-6-4d-2``).
        residual: The difference the screen showed and the owner ticked, as a
            string or a ``Decimal``; ``None`` for the ordinary case where they
            accepted none (plan step ``bank_import:X-f6d-4``).  **Stated by the
            caller rather than computed here**, and that is the point: the door
            reconciles what the screen said against its own arithmetic, so a
            helper that derived the figure would make every case agree by
            construction and leave the reconciliation ungraded -- the same
            reason the reviewed row state is read off the scope rather than
            invented.
        attributed: Which member carries that difference, as a
            ``(kind, row)`` pair, or ``None`` for the ordinary case where
            the owner named none (plan step ``bank_import:X-gj-3a``).

            **Resolved out of the rows this submission already carries**,
            which is what the pane does: each option's value carries one of
            the ticked rows' own tokens, so the pointer and the row it points
            at are one value.  A pair naming a row this submission does not
            carry takes the same not-offerable fallback the loop above takes
            -- deliberately, since the cases asserting the door refuses such a
            pointer are the ones that need to build it.

            **Carried INSIDE the consent beside the figure** since plan step
            ``bank_import:X-gp`` (:class:`~app.services.statement_match
            .ReviewedDifference`), so a member with no figure is a shape the
            wire cannot express and this helper REFUSES rather than builds:
            a builder that quietly dropped the member would let a case claim
            it graded *named a member, agreed to nothing* while the door saw
            neither.

    Raises:
        AssertionError: When *attributed* is given without *residual*.

    Returns:
        The :class:`~app.services.statement_match.MatchSubmission`.
    """
    offered = {
        (row.kind, row.row_id): row for row in scope.candidates.rows
    }
    wanted = (
        [(RowKind.TRANSACTION, txn) for txn in transactions]
        + [(_recorded_as(entry), entry) for entry in entries]
        + [(RowKind.LEG, transfer) for transfer in transfers]
    )
    rows = set()
    for kind, what in wanted:
        row_id, version_id = _named(what)
        candidate = offered.get((kind, row_id))
        if candidate is None:
            candidate = _its_payment(scope, kind, row_id)
        if candidate is not None:
            rows.add(as_reviewed(candidate))
            continue
        rows.add(ReviewedRow(
            kind=kind,
            row_id=row_id,
            cash_amount=Decimal("0.00"),
            version_id=version_id,
        ))
    assert residual is not None or attributed is None, (
        "a member cannot be named without a figure: the consent is one value "
        "carrying both since plan step bank_import:X-gp"
    )
    return MatchSubmission(
        line=None if line is None else as_shown(line),
        rows=frozenset(rows),
        consent=(
            None if residual is None
            else ReviewedDifference(
                figure=Decimal(str(residual)),
                on_row=_attribution(rows, attributed),
            )
        ),
    )


def _recorded_as(entry):
    """Return what the screen offers money already recorded as: a purchase, or a payment."""
    if entry.kind.value == RowKind.PURCHASE.value:
        return RowKind.PURCHASE
    return RowKind.SETTLEMENT


def _named(what):
    """Return what the screen names *what* by, and its counter.

    Args:
        what: A transaction or a transfer, or a purchase as the
            :class:`~tests._events.Event` it is.

    Returns:
        ``(id, version_id)``.
    """
    if isinstance(what, (Transaction, Transfer)):
        return what.id, what.version_id
    return what.ref, what.record.version


def _its_payment(scope, kind, row_id):
    """Return the payment the screen offers in place of a settled row or transfer.

    A settled row is offered as its payment (ruling **R-CC43**), and a paid
    transfer as its side's record on the scope's account, the only side that
    can be offered here (:func:`a_submission`'s third and fifth paragraphs).

    Args:
        scope: The pass being submitted against.
        kind: What the row was ticked as while it was open.
        row_id: The row's id, or the transfer's.

    Returns:
        The :class:`~app.services.statement_match.CandidateRow`, or ``None``
        where the screen offers none: a purchase is only ever itself.
    """
    parent = {
        RowKind.TRANSACTION: "transaction_id", RowKind.LEG: "transfer_id",
    }.get(kind)
    if parent is None:
        return None
    return next(
        (
            row for row in scope.candidates.rows
            if row.kind is RowKind.SETTLEMENT and getattr(row, parent) == row_id
        ),
        None,
    )


def _attribution(rows, attributed):
    """Return the submitted row an attribution names, or ``None``.

    Args:
        rows: The reviewed rows this submission carries.
        attributed: A ``(kind, row)`` pair, the row as :func:`_named` takes
            it, or ``None``.

    Returns:
        The matching :class:`~app.services.statement_match.ReviewedRow` from
        *rows*, so the pointer is one of the submission's own values; or one
        built from the ORM row where the submission does not carry it, which
        is the shape a crafted body has.
    """
    if attributed is None:
        return None
    kind, what = attributed
    row_id, version_id = _named(what)
    for row in rows:
        if row.kind is kind and row.row_id == row_id:
            return row
    return ReviewedRow(
        kind=kind, row_id=row_id, cash_amount=Decimal("0.00"),
        version_id=version_id,
    )
