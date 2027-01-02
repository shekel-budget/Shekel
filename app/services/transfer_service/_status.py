"""
Shekel Budget App -- Transfer Service status and settle-day writers

The writer that moves a transfer and its two SIDES together: the status
applier (the transfer to its status through the one seam, and each side's
payment record, dated with ITS OWN side's day, through the seam's Transfer
arm).  The born-settled create's writer stood beside it until ruling **R-BAL379** (developer
2026-10-23) deleted the create's settled arm: a transfer is created unsettled
and enters the band only through the applier.

Extracted from ``transfer_service`` at plan step **X-f1b**, on the same ground
every earlier split from that module used -- it was at the 1000-line ceiling and
finding **N-152** recorded that the next change to it would hit the gate again.
This is that change.  The split is by responsibility rather than by line count:
these functions are the ONLY place a transfer's status is written, and each
side's record and settle day move with it here on every status move.  The
acts that move no status have a side's record written elsewhere: a delete takes it
off the books (``_delete``, through ``money_writer.remove``); and an answer to which
typed balance had it is kept (``_balance_answer.record_answer`` and
``_paying_balance.record_paying_answer``, through ``in_balance`` and
``not_in_balance``).  Plan step
X-f2-c3 then made ``transfer_service`` a PACKAGE (**N-152** / **N-156**) and
this module a leaf of it; the responsibility is unchanged and the file moved from
``app/services/_transfer_status.py``.

**The two sides' DAYS part here since plan step ``balance:X-bi-6-4c-3``**
(ruling **R-BAL142**): each side keeps its own day and basis, and a side nobody
gave one stores none and has it worked out as it is read (``money_moved``,
step#7250), which the applier asks too (:func:`_days_left`).  The day CORRECTION
door (``apply_settle_day_correction``, ruling **R-ED**) is gone: a correction
states a day for a side and goes through
:func:`apply_status_to_all_three` at the pair's current status, which is how a
figure correction already travelled.

**Nothing here writes ``status_id`` or constructs a status-bearing
model**, so this module stays clear of the W9907 status fence: the status goes
through :func:`app.services.status_seam.apply_status_change`, which is the
sanctioned door.  **The package move is where that sentence could have quietly stopped
being true**: the fence's allowlist read ``app.services.transfer_service`` and
:func:`_module_in_allowlist` matches a package PREFIX, so this leaf would have
become exempt without anybody deciding it should be.  The entry now names
:mod:`app.services.transfer_service._create` -- the one leaf holding the
CONSTRUCTOR that holds it open (``create_transfer``'s; the shadow constructor
went with the shadows at plan step X-bi-6-4d-2), which plan step X-aj2
replaces.

Flask-isolated like the parent service: plain data and ORM rows in, mutations
applied in place, no ``request`` / ``session`` imports, no flush or commit of
its own -- the caller owns the session boundary.  (The applier reads both
sides' records by one query when its move touches the settled band, which
may autoflush pending writes; the seam's Transfer arm moves the transfer's
counter itself when a record or day moves.)
"""

from dataclasses import dataclass
from datetime import date

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.exceptions import ValidationError
from app.models.transfer import Transfer
from app.services import money_writer, status_seam
from app.services.cash_ledger import (
    CashAnchorFact,
    account_opening_fact,
    reject_movement_before_books_open,
)
from app.services.money_moved import (
    PairMoved,
    SaidOfATransfer,
    SaidPaid,
    WorkingOut,
    days_given,
)
from app.services.old_card_payment import is_an_old_payment
from app.services.planned_rows_books import reject_revert_below_the_books
from app.services.rule_day import taken_on_its_due_date
from app.services.settle_day import SettleDay
from app.services.state_machine import verify_transition
from app.services.transfer_legs import TransferLeg, side_legs, transfer_sides
from app.services.transfer_service._card_dates import (
    DatedPayment,
    balance_it_came_after,
    say_it_is_not_in,
)
from app.services.transfer_service._goal_sides import take_its_repeats_goals
from app.services.transfer_service._opening_reach import reject_one_planned_later
from app.services.transfer_service._side_days import (
    NO_DAYS,
    PairDays,
    given_days,
)
from app.utils.balance_predicates import (
    reverts_to_projected,
    settled_status_ids,
    touches_settled_band,
)
from app.utils.dates import display_today


@dataclass(frozen=True)
class _DaysLeft:
    """What an act leaves a paid transfer saying of when its money moved.

    Attributes:
        given: The day each side has been given: what the records are to say.
        sent_on: The day he paid it by his own word, which is to be kept (:func:`_sent_on`).
        paid_on: The day it was paid, by his word and the paying bank's
            (``money_moved.SaidOfATransfer.paid_on``), which places a side nobody gave one.
        after: The last balance typed for the account the money reached that it is not in,
            or ``None``.
        moved_by: The day the money is known to have moved by on the account it left, and
            on the one it reached, each ``None`` where no balance says
            (``money_moved.WorkingOut.moved_by``).
    """

    given: PairDays
    sent_on: date | None
    paid_on: date
    after: CashAnchorFact | None
    moved_by: tuple[date | None, date | None]


#: What a transfer the act leaves unpaid says of when it moved: nothing.
_NOT_PAID = status_seam.SideDays()


def _days_left(
    legs: "tuple[TransferLeg, TransferLeg]",
    stated: PairDays,
    settlement: "status_seam.Settlement | None",
) -> _DaysLeft:
    """Return what this act leaves a transfer in the settled band saying of its days.

    A side keeps the day it was given, by this act or before it.  One nobody gave a day has
    it worked out by the reader of money that moved (``money_moved.WorkingOut``), which
    answers for the transfer again each time it is read.

    **On a card the days are worked out by the payment's dates first**, because those
    are what say whether it needs a balance named to be told apart from one
    (:func:`~._card_dates.balance_it_came_after`, task#5093).

    Args:
        legs: The ``(expense, income)`` legs with their records
            (``transfer_legs.transfer_sides``).
        stated: What the act states, already admitted by its verb.
        settlement: What the act records, or ``None`` when it records no figure.

    Returns:
        The :class:`_DaysLeft`, for a pair in or entering the settled band.
    """
    given = given_days(_held_days(legs), stated)
    said = _said_of(legs, given, stated)
    working_out = WorkingOut.over((said,))
    by_date = working_out.days_of(said.by_its_dates)
    after = balance_it_came_after(DatedPayment(
        transfer=said.transfer, settlement=settlement,
        recorded=legs[0].record is not None,
        given=given, by_date=by_date,
        # A Yes and the card's own list each state a day a person gave
        # (``_balance_answer.mark_as_sent``, ``reconcile_service._transfers``);
        # the card's bank line is ``observed``, and a Yes goes beside its day.
        said_on_card=stated.in_a_balance or (
            stated.income is not None
            and stated.income.basis is not SettledDayBasisEnum.OBSERVED
        ),
    ))
    return _DaysLeft(given, said.paid.own, said.paid_on, after, working_out.moved_by(said))


def _held_days(legs: "tuple[TransferLeg, TransferLeg]") -> PairDays:
    """Return the day each side's record holds, ``None`` for one with no day or no record."""
    if legs[0].record is None:
        return NO_DAYS
    return PairDays(*days_given(leg.record for leg in legs))


def _said_of(
    legs: "tuple[TransferLeg, TransferLeg]", given: PairDays, stated: PairDays = NO_DAYS,
) -> SaidOfATransfer:
    """Return what is said of a transfer that *given* leaves its sides dated by.

    The balances it names are those the act leaves it in (:func:`_balances_with`), which a
    save's answer is written to before its days are worked out (``._balance_answer``), but for
    the ones its accounts were opened with, whose answer is written after
    (:mod:`._opening_question`).

    Args:
        legs: The ``(expense, income)`` legs with their records.
        given: The day each side has been given.
        stated: What the act states, with what it was told of the openings.
    """
    dating = given.dating
    return SaidOfATransfer(
        transfer=legs[0].transfer, paying=dating.expense, arriving=dating.income,
        paid=SaidPaid(_sent_on(legs, stated), _spent_on(legs[0], stated.expense)),
        paying_after_balance_id=legs[0].after_balance_id,
        after_balance_id=legs[1].after_balance_id,
        found_in=(_balances_with(legs, given) - stated.told_of) | stated.told_in,
    )


def _balances_with(
    legs: "tuple[TransferLeg, TransferLeg]", given: PairDays,
) -> frozenset[int]:
    """Return the balances an act leaves saying they had a transfer's money.

    Those its sides are ticked in, each unless the day the act gives that side ends the tick
    (``money_writer.owner_denies``), and those the act ticks it in.

    Args:
        legs: The ``(expense, income)`` legs with their records.
        given: The day the act leaves each side.
    """
    ended = {
        leg.record.in_balance_id for leg, day in zip(legs, given[:2], strict=True)
        if leg.record is not None and day is not None and day.is_his
        and money_writer.owner_denies(leg.record.in_balance_id, day.day)
    }
    ticked = {
        day.balance_id for day in given[:2] if day is not None and day.balance_id is not None
    }
    return (SaidOfATransfer.balances_with(legs) - ended) | ticked


def _sent_on(
    legs: "tuple[TransferLeg, TransferLeg]", stated: PairDays,
) -> date | None:
    """Return the day an act leaves a transfer saying it was paid, or ``None`` for none.

    The day he types for the account it left is his word for when he sent it, and one already
    paid keeps the day it has.  **None is stored of a payment whose bank line or whose tick is
    what says it was made**: that shows when, and the day this was entered is no part of it
    (step#7254).  Otherwise it is the day he pressed Paid (:func:`day_paid_on`).

    Args:
        legs: The ``(expense, income)`` legs with their records.
        stated: What the act states.
    """
    left_on = stated.expense
    if left_on is not None and left_on.is_his:
        return left_on.day
    transfer = legs[0].transfer
    if legs[0].record is not None:
        return transfer.event.occurred_on
    shown = stated.income if left_on is None else left_on
    if shown is not None and not shown.is_his:
        return None
    return day_paid_on(transfer)


def _spent_on(paying: TransferLeg, stated: SettleDay | None) -> date | None:
    """Return the day the bank line of the account it left says the money was spent, or ``None``.

    Off the line matched already, or the one this act goes on to match, whose days it states.

    Args:
        paying: The leg the money left by.
        stated: What the act states of that account's day, or ``None``.
    """
    if paying.record is not None and paying.record.line_spent_on is not None:
        return paying.record.line_spent_on
    return None if stated is None else stated.made_on


def days_by_date(legs: "tuple[TransferLeg, TransferLeg]") -> PairMoved:
    """Return the days a settled pair's dates alone give it, whatever balance it names.

    What :func:`_days_left` starts from, for a reader asking whether the dates put
    the payment inside a balance (:mod:`._balance_question`).

    Args:
        legs: The ``(expense, income)`` legs of a settled transfer, with their records.

    Returns:
        Both sides' days.
    """
    said = _said_of(legs, _held_days(legs)).by_its_dates
    return WorkingOut.over((said,)).days_of(said)


def _reject_a_day_inside_an_opening(
    legs: "tuple[TransferLeg, TransferLeg]", days: _DaysLeft, stated: PairDays,
) -> None:
    """Refuse money that left the other account by the day an account's records start.

    **Unless its owner has said whether a balance of that account had the money**
    (step#7251, :mod:`._opening_question`, :mod:`._balance_answer`): the account then counts
    it once either way.  With nobody asked it could be counted twice, so this is what stops one
    planned after that day, which nobody is asked about (:mod:`._opening_reach`), and a door
    that forgot to ask.

    The writer refuses a day somebody gave (``money_writer``), and the database behind it;
    one worked out is on no record, so it is refused here, before anything is written.

    Args:
        legs: The ``(expense, income)`` legs with their records, the transfer's accounts as
            the act leaves them.
        days: What the act leaves it saying.
        stated: What the act states, with what it was told of either account's balances.

    Raises:
        ValidationError: As above, naming the account and the payment, and the date to change
            where that has him asked.
    """
    transfer, (paying, arriving) = legs[0].transfer, (leg.record for leg in legs)
    left_by, reached_by = days.moved_by
    for account, record, came_after, given, other, moved_by in (
        (
            transfer.from_account, paying, legs[0].after_balance_id,
            days.given.expense, days.given.income, left_by,
        ),
        (
            transfer.to_account, arriving, days.after,
            days.given.income, days.given.expense, reached_by,
        ),
    ):
        if given is not None:
            continue
        # What a balance typed since says counts it once too: from the day he says it was not
        # in, or in the balance it was found in.
        if came_after is not None or (
            record is not None and record.in_balance_id is not None
        ):
            continue
        if stated.in_a_balance and account is transfer.to_account:
            continue
        if account_opening_fact(account.id).balance_id in stated.told_of:
            continue
        # In a balance of the other account, it had left this one by that day, whenever Paid
        # was pressed: an opening nobody typed for a later day leaves it out already.
        moved_on = days.paid_on if other is None else other.day
        if moved_by is not None:
            moved_on = min(moved_on, moved_by)
        reject_one_planned_later(transfer, account, moved_on)
        reject_movement_before_books_open(
            account.id, moved_on, about=money_writer.which_payment(transfer),
        )


def day_paid_on(transfer: Transfer) -> date:
    """Return the day a transfer is paid on where this act records its payment.

    What places both sides where nobody gives either a day, kept on the payment's event.
    **The one derivation every door that states no day reaches** -- the
    grid's Paid, which the keyboard and the palette post, the phone's Mark
    Paid and the window's with its day left alone -- for a pair
    entering the band: the day Paid was pressed, the owner's today, save for
    the two below, each its transfer's DUE DATE but **never a day after
    today** (ruling R-EJ: a day ahead is refused):

    * **A transfer repeating on each statement's due date** (task#4044,
      **ruling#2889**: "Marking it Paid records the scheduled date by
      default; a later real day goes under 'Money moved on', and a day after
      the due date means interest").  The card company takes it on that day,
      so a press after it does not move it: the $800.00 statement payment due
      Jan 27, pressed Feb 2, is paid Jan 27 and the card owes nothing from
      then; dated Feb 2, the card read it owed $800.00 for six more days.
      Pressed before the date, it is today.  Decided under ruling **R-BAL207**,
      revisitable: the card's worked-out scheduled payment and a fixed one set
      up as a plain recurring transfer alike
      (:func:`~app.services.rule_day.taken_on_its_due_date`).  Any other payment into a
      card, one of these the owner moved among them (step#6885), is sent by hand:
      it leaves the paying account on the click day, and the card keeps the
      payment's own date (``money_moved``, **ruling#4906**).
      The window's box for another day is drawn with this day, so the day it shows
      is the one the press records (step#7758).
    * **A pair ALREADY settled with no day on either side is a ``$0.00``
      close** (ruling **R-BAL90**: it stores no day), and a later figure
      correction with no typed day dates it by its due date (ruling
      **R-BAL169**, the rule ruling **R-BAL139** gives a ``$0.00`` loan
      payment): the same answer whenever the correction is made, today where
      that date is still ahead (ruling **R-BAL231**, amending R-BAL169: the
      future day was refused with the advice to leave it Projected, which is
      wrong for a transfer already Paid).

    A transfer with no due date falls back to today.  A due date the
    account's books no longer reach is refused by the arm's books grade,
    naming the day and the books' opening, so the owner restates the date or
    the opening.  A repeating row's own dates start above its accounts' books
    (ruling **R-PC85**); a date typed on a moved one has no such floor yet
    (finding#3037), and Paid on it is refused so.  Read before the act
    writes the transfer's status, so "already settled" is the status the act
    is leaving.

    **It reads the due date the act LEAVES the transfer with** (step#6885):
    ``_update`` writes the paycheck and the dates ahead of the status
    (``_update._apply_the_plan``), so Paid beside a changed date records the
    payment by the new one.  Ruling **R-PC97**'s refusal of a revert reads the
    same day, the one the transfer would be planned for again, as a bill's save
    already did.

    Args:
        transfer: The transfer being written.

    Returns:
        The fallback day.
    """
    today = display_today()
    if transfer.due_date is not None and (
        transfer.status_id in settled_status_ids()
        or taken_on_its_due_date(transfer)
    ):
        return min(transfer.due_date, today)
    return today


def reject_stated_days_without_settle(status_id: int, stated: PairDays) -> None:
    """Refuse a stated day beside a status that settles nothing.

    No money has moved, so there is no day to record: the seam's own refusal
    (:func:`app.services.status_seam.reject_settle_day_without_settled_status`),
    asked of each side's stated day.  One rule at two moments -- the update
    before its first write, and this module's writer before either side is
    written.  (The create asked it a third time, of the days a born-settled
    create stated, until ruling **R-BAL379** deleted the create's settled arm
    and its days with it.)

    Args:
        status_id: The status the transfer is, or is about to be, in.
        stated: The days stated by side.

    Raises:
        ValidationError: When a day is stated and *status_id* is not settled.
    """
    for day in (stated.expense, stated.income):
        status_seam.reject_settle_day_without_settled_status(status_id, day)


#: The refusal of a day stated on a pair the act leaves holding no record, in
#: the words the developer picked (ruling **R-BAL230**, 2026-10-08).
ZERO_CLOSE_HAS_NO_DAY = (
    "A $0.00 close moved no money, so it has no day. Type the amount the "
    "bank took to date it."
)


def reject_stated_day_on_a_zero_close(
    legs: "tuple[TransferLeg, TransferLeg]",
    stated: PairDays,
    settlement: "status_seam.Settlement | None",
) -> None:
    """Refuse a day stated for a pair this act leaves settled with no record.

    Ruling **R-BAL230** (developer 2026-10-08, "Refuse, say why"): a pair
    closed at ``$0.00`` keeps no record on either side and so no day (rulings
    **R-BAL82**, **R-BAL141**), and a day typed into its popover's empty
    day box and saved used to be accepted and dropped: the arm writes a day
    only onto a side holding a record (the cp2a review's M1).  The act
    leaves no record when it records ``$0.00`` (both sides' records come
    off), or when it records nothing on a pair already settled with none --
    the popover's Save, which posts the Actual box's untouched ``$0.00`` as
    an echo.  Either way a stated day has nowhere to go, and saying so beats
    a Save that answers OK and stores nothing.  A figure above ``$0.00`` in
    the same Save is what dates the pair, so that Save is not refused.

    **Wider than the question the developer was asked, deliberately, and
    fail-closed**: the rule is "a stated day on an act that records no
    money", so it also refuses a settle INTO the band at ``$0.00`` beside a
    stated day -- a typed ``$0.00`` with a typed day on a Projected pair,
    and a door-supplied day: the reconcile tick's statement day on a leg
    priced ``$0.00`` with its box cleared (ledger row **BAL-596**'s hole,
    which recorded the close and dropped the day).  The same day is dropped
    the same way in each, so one sentence answers all of them.

    Asked after :func:`reject_stated_days_without_settle`, so a stated day
    here sits beside a settled status.  A pair holding no record that is NOT
    yet settled is a move into the band with no settlement, which the arm
    refuses as a programming error, so this leaves it to the arm.

    Args:
        legs: The ``(expense, income)`` legs with their records as they stand.
        stated: The days the act states, by side.
        settlement: What the act records, or ``None`` when it records nothing.

    Raises:
        ValidationError: When a day is stated and the act leaves the pair
            settled holding no record.
    """
    if not stated.states_a_day:
        return
    if settlement is not None:
        if settlement.amount != 0:
            return
    elif (
        any(leg.record is not None for leg in legs)
        or legs[0].transfer.status_id not in settled_status_ids()
    ):
        return
    raise ValidationError(ZERO_CLOSE_HAS_NO_DAY)


def apply_status_to_all_three(
    transfer: Transfer,
    new_status_id: int,
    *,
    stated: PairDays = NO_DAYS,
    settlement: "status_seam.Settlement | None" = None,
) -> None:
    """Move a transfer to a status and both its sides' records with it, each on its own day.

    **The ONE writer of a transfer's status, and of each side's record and
    day on every status move** (plan steps ``balance:X-bi-6-4c-3`` and
    ``X-bi-6-4d-2``): a settle, a revert, a cancel, a figure correction and a
    day correction all come through here.  (A delete and a statement's
    clearing write a side's record without moving the status: the module
    docstring names both.)  Whenever the pair is in or entering the settled band each
    side keeps ITS OWN day (:func:`_days_left`, ruling **R-BAL142**).  A
    day correction is an identity status change carrying a stated day, and a
    Save that states nothing moves no side that holds evidence (finding
    **N-304**, closed).  The "three" are the transfer and its two sides.

    **Since plan step ``balance:X-bi-6-4d-2`` the sides are written by the
    status seam's Transfer arm** (``status_seam.sync_side_records``), which
    writes each side's record directly; the twin rows' status and day are no
    longer kept and no longer read.  Until then the seam was applied to each
    twin row in turn and copied the twin's day onto its record, which made a
    twin's status a second home of the transfer's (Transfer Invariant 3, rule
    14).  So the twins' transitions are no longer verified, and the "pair
    settlement repair" that read a drifted twin's sibling's record went with
    them: every move INTO the band carries its record (the settle verb, the
    one door into the band since ruling **R-BAL379** deleted the create's
    settled arm), and an identity move stating no figure keeps the transfer's
    one settled figure.

    **Verified in FULL before anything is assigned**: the transfer's own
    transition, the revert refusal, every stated day and a day stated on a
    pair the act leaves at ``$0.00`` (:func:`reject_stated_day_on_a_zero_close`)
    and a day worked out for an account whose books do not reach it
    (:func:`_reject_a_day_inside_an_opening`) -- then the arm's own refusals, each side's
    books included, before its first write -- so an illegal request leaves the transfer
    and both records untouched (F-047 / commit C-21).

    **An undone payment is left CANCELLED where it is a card's old one** (step#4601,
    :mod:`app.services.old_card_payment`): the card is paid on another schedule now, so
    unpaid again it would ask for the money that schedule's own payment asks for.  Two
    moves in one act, since a paid transfer becomes nothing but unpaid
    (``state_machine``).

    **One planned again is for what its repeat says now** (step#7072,
    :func:`~._goal_sides.take_its_repeats_goals`), but for one its owner changed.

    Args:
        transfer: The transfer; only it and its sides' records are written.
        new_status_id: The ``ref.statuses.id`` the transfer moves to.  The
            pair's CURRENT status for a correction.
        stated: The days the act STATES, by side
            (:class:`~app.services.transfer_service._side_days.PairDays`),
            already admitted by the calling verb.  Empty derives every day,
            which is what every door that knows none means.  What it was told of an
            opening's balance its caller stores, once the records are written.
        settlement: WHAT moved, when this change records a settle
            (:class:`app.services.status_seam.Settlement`) -- its figure stored
            once, on the payment's event, while each side takes its day (a
            ``$0.00`` figure leaves no event).  **A move INTO the
            settled band must carry one**, which the arm refuses otherwise.
            ``None`` on a correction of a settled pair keeps the
            figure, and a move out of the band removes it with the event.

    Raises:
        ValidationError: If the transfer's transition is illegal (propagated
            from the state machine), if a day is stated beside a status that
            settles nothing or on a pair the act leaves at ``$0.00`` (ruling
            **R-BAL230**), if a day is refused (a future day, ruling R-EJ,
            or one the account's books do not reach), or if a revert to
            Projected lands inside the transfer's books
            (:func:`~app.services.planned_rows_books.reject_revert_below_the_books`,
            ruling **R-PC97**).
        MatchedToABankLine: If a bank line is matched to either side and the act would
            change what it says of it (propagated from the arm, **ruling#563**).
        ValueError: If the move enters the settled band with no *settlement*
            (propagated from the arm).
    """
    verify_transition(transfer, new_status_id)
    # A revert to Projected that the books hold is refused here, the
    # transfer's one status door, before anything is assigned (ruling
    # **R-PC97**).
    reject_revert_below_the_books(transfer, new_status_id)
    reject_stated_days_without_settle(new_status_id, stated)
    # Both sides' records in ONE statement (ruling#2136), each read LIVE
    # off the transfer's list for its side (ruling#1984), so a record an
    # earlier write of the same request appended is what this act reads --
    # and only for a move that reads them: one with neither end in the band
    # (a cancel) moves no record, and the arm returns before its first read.
    legs = (
        transfer_sides(transfer)
        if touches_settled_band(transfer, new_status_id)
        else side_legs(transfer)
    )
    reject_stated_day_on_a_zero_close(legs, stated, settlement)
    # Each SIDE's day, worked out before either side is written; out of the
    # band the arm takes both records off, so there is none to say.
    settles, says = new_status_id in settled_status_ids(), _NOT_PAID
    if settles:
        days = _days_left(legs, stated, settlement)
        if (
            legs[0].record is not None if settlement is None else settlement.amount != 0
        ):
            # A ``$0.00`` close keeps no record, so no money for an opening to hold.
            _reject_a_day_inside_an_opening(legs, days, stated)
        # Kept when the payment is undone, where the figure is not: it is what
        # the owner said about the plan, not about the payment, and the next
        # Paid reads it (step#6229's first Decision).
        say_it_is_not_in(transfer, None if days.after is None else days.after.anchor_id)
        says = status_seam.SideDays((days.given.expense, days.given.income), days.sent_on)
    if reverts_to_projected(transfer, new_status_id):
        take_its_repeats_goals(transfer)
    # The sides BEFORE the transfer's status, so the arm reads the status the
    # act is leaving.
    status_seam.sync_side_records(
        legs, new_status_id, days=says, settlement=settlement,
    )
    undoes = transfer.status_id in settled_status_ids() and not settles
    status_seam.apply_status_change(transfer, new_status_id)
    if undoes and is_an_old_payment(transfer):
        status_seam.apply_status_change(
            transfer, ref_cache.status_id(StatusEnum.CANCELLED),
        )
