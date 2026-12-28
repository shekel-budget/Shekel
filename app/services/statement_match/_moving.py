"""What a match does to each row it names, before its line is joined.

**A row recorded already is not written** (step#7252): while the line is matched the bank's
day and amount are read off it (``app.models._line_word``), and what the row stores is what
somebody put down, which an undo shows again.  A bill, a paycheck or a transfer still planned
is paid by the match, on the bank's day and at its amount, since nothing else says either.

Plan step ``bank_import:X-gj-3a``, split out of :mod:`._accept` when that
module reached pylint's 1,000-line ceiling.

**WHY it was split is ruling balance:R-IR; WHERE the cut goes is not.**  That
ruling says the ceiling stays and *the session that breaks a module is the one
that splits it* -- it deliberately names no module and blesses no seam, so
citing it for the seam would be a category error.  What it settles is that the
split happened here rather than being left to whoever committed next.

**The seam is by SUBJECT, and it is NEW rather than pre-drawn.**  Before this
step :mod:`._accept`'s own opening paragraph said that module *does both* --
records the correspondence AND moves the days -- and its taxonomy paragraph
said three subjects in three files.  Both were true and both were edited with
this split rather than cited for it.  The subject here is what applying a
match does to ONE member, which has different collaborators from recording the
correspondence: three settle doors, the day rule, and the figure the bank
leaves that row.  Nothing here reads a match, a member table or a claim;
nothing in :mod:`._accept` calls a settle verb.

**It writes and does NOT commit** -- the route owns the unit of work, exactly
as every door in this package does.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service, transfer_service
from app.services.settle_day import SettleDay
from app.services.stated_figure import StatedFigure

from ._offers import (
    CandidateRow,
    MatchDays,
    RowKind,
    corrected_purchase_day,
)
from ._paying_day import PayingDay
from ._payment_asks import Heard
from ._scope import ReviewScope
from ._landing import DifferenceLanding


@dataclass(frozen=True)
class TransferActs:
    """What a match does to its transfers besides dating a side.

    Each is resolved before the first write, since resolving it can refuse
    (:func:`~._accept.record_match`).

    Attributes:
        moves: Where each settled transfer the Transfer button made moves, by
            transfer id (:func:`~._paying_day.paying_days`, ruling#5260).
        heard: What the owner said of the balances that could hold each transfer
            (:func:`~._payment_asks.heard_answers`, ruling#6760, step#7251).
    """

    moves: "dict[int, PayingDay]"
    heard: Heard


def _move_transfer_side(
    row: CandidateRow, scope: ReviewScope, settle_day: SettleDay,
    acts: TransferActs, stated: StatedFigure | None,
) -> None:
    """Date one side of a transfer on the bank's day, and move the transfer with it.

    The transfer arm of :func:`_apply_day`, through ``transfer_service`` on
    the TRANSFER.  The bank showed THIS account's side (ruling **R-BAL89**,
    per side since plan step ``balance:X-bi-6-4c-3``): that side takes the
    day as ``observed`` and the other side, on an account whose statement
    nobody read here, borrows it unless it holds evidence of its own, or on a
    card keeps the payment's own date (ruling#4906).  It was stated for BOTH
    sides until that step, which is how every far side of a matched transfer
    came to claim a bank line it never had.

    *acts* moves a transfer the Transfer button made to the paycheck
    and day of the paying account's line (ruling#5260,
    :mod:`._paying_day`), **in the same call that dates the side**, so one
    act of the door re-dates and re-places it.  Two arms:

    * a SETTLED transfer takes the day as a correction
      (``update_transfer``), with the move beside it when there is one;
    * a Projected one is settled by the named verb (``settle_transfer``).
      It never moves: the act that says the button made a transfer names the
      transfer's payment, and an undo takes both away (step#6229).  A payment
      into a card he was asked about is settled as he answered
      (``settle_as_said``, ruling#6760).

    Either arm is handed what he said of the balance the OTHER account was opened with
    (step#7251), which refuses a transfer nobody answered for.

    *stated* is the bank's figure for the TRANSFER where it differs from
    what the transfer holds and no statement has shown the other side
    (ruling#5258, :attr:`~._subjects.CandidateRow.figure_is_correctable`).
    It rides each arm's one call, as the settle's own figure or, on a
    transfer already settled, as a correction of it (``update_transfer``'s
    ``figure``), so both sides take it with the day.

    Args:
        row: The member, one side of a transfer on this account.
        scope: The pass: the owner, and the account whose statement it is.
        settle_day: The bank's day for this side, observed.
        acts: Where a settled transfer moves, and what he said of an unpaid one.
        stated: The bank's figure for the transfer, observed, or ``None``
            where the transfer already holds it.

    Raises:
        ValidationError: From ``transfer_service``: a future day, a day
            before an account's books, an illegal transition.
    """
    shown = transfer_service.SideDay(scope.account_id, settle_day)
    of_the_opening = acts.heard.of_openings.get(row.transfer_id, ())
    if not row.is_settled:
        of_the_card = acts.heard.of_cards.get(row.transfer_id)
        if of_the_card is not None:
            transfer_service.settle_as_said(
                of_the_card.asks, of_the_card.said, shown, submitted=stated,
                opening_answers=of_the_opening,
            )
            return
        transfer_service.settle_transfer(
            row.transfer_id, scope.owner_id, submitted=stated,
            side_days=(shown,), opening_answers=of_the_opening,
        )
        return
    paying_day = acts.moves.get(row.transfer_id)
    # What the call states beside the day: the move, and the bank's figure.
    fields = {} if paying_day is None else paying_day.fields()
    if stated is not None:
        fields["figure"] = stated
    transfer_service.update_transfer(
        row.transfer_id, scope.owner_id, side_days=(shown,),
        opening_answers=of_the_opening, **fields,
    )


def _apply_day(
    row: CandidateRow, scope: ReviewScope, days: "MatchDays",
    figure: Decimal | None = None,
    *,
    acts: TransferActs,
) -> str:
    """Move one member row onto the bank's days AND figure through its own door.

    **A PURCHASE, and the payment of a bill or a paycheck, is left as it is** (step#7252): the
    bank's word is read off the line from the join on, and the writer of money that moved
    stores none of it over what is there.  What a door would have refused of the bank's day is
    refused of the whole match first (:func:`~._accept.record_match`).

    The rest go through a verb that exists:

    * one side of a TRANSFER, still planned or paid
      (:attr:`~._subjects.CandidateRow.transfer_id`), through ``transfer_service`` on the
      TRANSFER, stating the day for THIS account's side only (:func:`_move_transfer_side`).
      A paid one is told the bank's day and amount because what he answers of its accounts'
      balances goes by them, and the writer keeps what was there;
    * a plan row still PROJECTED through ``transaction_service.apply_requested_status``, to
      its type's settled status, **naming NO tender** (ruling **R-CC137**, developer
      2026-10-04: *"A bill's payment then changes account only through 'Paid from'"*).  The
      seam's default is this account for every row an accept can reach.

    Args:
        row: The member being moved.
        scope: The pass: the owner the route proved owns the account, and
            the account whose statement is being reviewed.
        days: The days the bank states for this match.
        figure: What the bank says this row is worth
            (:meth:`~._variance.DifferenceLanding.figure_for`), or ``None``
            where this match's difference is not this row's, or is nobody's,
            or already agrees with what the row holds.  **It rides the SAME
            call as the day**: each settle door validates the state it is asked
            to produce.  **This is the ONE door that states a figure as the
            BANK's** (``observed``, ruling **R-BAL61**): every other writer of a
            stated figure is a person's.
        acts: What this match does to its transfers besides dating a side
            (:class:`TransferActs`), which every other row ignores.

    Returns:
        ``"settled"`` when the row entered the settled band, ``"corrected"``
        when it was already settled on a different day, ``"unchanged"`` when it
        already carried the bank's own day.  It is what the pages say of the row's
        day before and after, and not whether anything was written.

    Raises:
        ValidationError: From a settle door, an illegal transition or an answer that is
            missing.  Surfaced to the owner.
    """
    # **"unchanged" requires the row to be SETTLED as well as correctly
    # dated.**  Deciding on the day alone would let a Projected row carrying
    # the bank's own day be recorded as matched and left Projected -- the bank
    # line would read explained while the money was never booked.  The status
    # seam should make that state unreachable (it refuses a day on a
    # non-settled status and clears the column on the way out), but no CHECK
    # pairs the two columns, so the arm does not rest on that discipline.
    posts_on = days.posts_on
    purchase_day = corrected_purchase_day(row, days)
    outcome = (
        "unchanged" if row.bank_day is not None
        and row.bank_day.civil == posts_on and purchase_day is None
        else "corrected" if row.is_settled
        else "settled"
    )
    if row.kind.names_an_entry and row.transfer_id is None:
        return outcome
    # A paid side the bank has shown on this very day has nothing left to answer.
    if (
        outcome == "unchanged"
        and row.bank_day.basis is SettledDayBasisEnum.OBSERVED
        and figure is None
        and row.transfer_id not in acts.moves
    ):
        return outcome

    settle_day = days.settle_day
    stated = (
        None if figure is None
        else StatedFigure(
            amount=figure, source=MovementFigureSourceEnum.OBSERVED,
        )
    )
    if row.transfer_id is not None:
        _move_transfer_side(row, scope, settle_day, acts, stated)
        return outcome
    txn = db.session.get(Transaction, row.transaction_id)
    transaction_service.apply_requested_status(
        txn, transaction_service.settled_status_id(txn), settle_day=settle_day,
        stated=transaction_service.StatedRecord(figure=stated),
    )
    return outcome


@dataclass(frozen=True)
class Moved:
    """What applying a match's days and figures to its member rows did.

    Three counts derived in one pass over the members, because each of them
    has to be read BEFORE the writes that make it false and reading them apart
    would be three passes over one question.

    Attributes:
        outcomes: One of ``"settled"`` / ``"corrected"`` / ``"unchanged"`` per
            member, in the order they were moved -- see :func:`_apply_day`.
        redated_count: How many member purchases had their PURCHASE day
            corrected (ruling **R-FW**).
        repriced_count: How many members took the bank's own figure (ruling
            **R-GD(a)**).
    """

    outcomes: "list[str]"
    redated_count: int
    repriced_count: int


def move_members(
    scope: ReviewScope,
    rows: "list[CandidateRow]",
    landing: DifferenceLanding,
    days: MatchDays,
    acts: TransferActs,
) -> Moved:
    """Move every member row onto the bank's days and figure, and count it.

    **The purchases move first** (a SETTLEMENT is a row's record and moves
    with the rows), for the reason
    ``reconcile_service.record_reconciliation`` states for its own order: a
    purchase's posting day changes what its parent envelope's cash leg is worth
    (ruling **R-FM**), so settling a parent first and stamping its purchase
    afterwards would book the parent at a figure the purchase then moves.
    That pairing is unreachable in ONE match and across matches alike.  A row
    holding a purchase is worth ``$0.00`` to the offer and is never offered
    (ruling **R-BAL81**); a parent an earlier match settled on a payment takes
    no purchase while it stays settled (ruling **R-BAL78**), and set back to
    Projected it holds no payment and no match names it (step#6229).  So no
    submission this door accepts can actually hit the interaction today, and
    the accept door's guard against the pairing was deleted as unreachable
    (plan step ``credit_card:CC-5-4a-5``, leaf 5c-2c-1, finding **CC-386**,
    ruling **R-CC144**).  **The order is kept anyway and the reason is stated
    rather than invented**: a first draft justified it by "the parent is in a
    different match accepted in the same request", which cannot happen.  Not
    because one POST accepts one match -- the statement review's batch
    accepts several in one request (:func:`~._batch.apply_reviewed`), and
    this paragraph said otherwise until leaf 5c-2c-2 -- but for the reason
    above: no match of any request names a row holding a purchase as a row
    (it is worth ``$0.00`` to the offer), so no two matches of one batch can
    name a parent and its purchase between them.
    What the order really buys is that the
    rule does not rest on what the offer admits: if a later step widens what a
    match may name, the sequence is already the safe one rather than something
    that has to be rediscovered.

    Args:
        scope: The pass, for the owner every settle door is scoped by.
        rows: The submitted app rows, already priced.
        landing: Where this match's difference goes
            (:class:`~._variance.DifferenceLanding`).  **Taken rather than
            derived, because the caller decides the two remedies by the same
            answer**: the value that says a member absorbs the gap is the
            value that says no row has to be minted for it, so the two cannot
            be answered differently.
        days: The days the match writes.
        acts: What the match does to its transfers besides dating a side.
            **Taken rather than derived**, because resolving it can refuse and
            the caller asks every refusal before the first write.

    Returns:
        Its :class:`Moved`.

    Raises:
        ValidationError: From a settle door -- a future day, a posting day
            before its purchase, an illegal transition.
    """
    ordered = sorted(
        rows, key=lambda row: (row.kind is not RowKind.PURCHASE, row.row_id),
    )
    # Read BEFORE the writes: once `_apply_day` has moved a purchase onto the
    # bank's day the predicate no longer holds, so counting afterwards would
    # report zero every time.
    redated_count = sum(
        1 for row in ordered if corrected_purchase_day(row, days) is not None
    )
    # Read BEFORE the writes, exactly as ``redated_count`` is and for the same
    # reason: once a settle door has taken the bank's figure the row agrees
    # with it, so counting afterwards would report zero every time.
    #
    # **Asked of every member and answered by ONE value** (plan step
    # ``bank_import:X-gj-3a``).  This read ``corrected_figure(row, bank_cash)``
    # while the bank's figure could only ever name a lone row, so passing the
    # same figure to every member was harmless -- there was only one.  A group
    # that attributes its difference to one of several members makes that
    # false, and the fix is not a condition here: ``figure_for`` answers
    # ``None`` for a member the difference does not belong to, so the rule
    # about WHICH row moves stays in the value that owns it.
    figures = [landing.figure_for(row) for row in ordered]
    return Moved(
        outcomes=[
            _apply_day(row, scope, days, figure, acts=acts)
            for row, figure in zip(ordered, figures, strict=True)
        ],
        redated_count=redated_count,
        repriced_count=sum(1 for figure in figures if figure is not None),
    )
