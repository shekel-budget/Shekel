"""
Shekel Budget App -- Status seam: a TRANSFER SIDE'S payment record (the Transfer arm).

Plan step ``balance:X-bi-6-4d-2`` (rulings **R-BAL88**, **R-BAL142**).  A
transfer's money moves on its two SIDES, and each side's payment record hangs
off the TRANSFER by a side link (``transaction_entries.expense_transfer_id`` /
``income_transfer_id``), keyed with the record's account onto that side's
endpoint.  Until this step each side's record hung off a hidden twin row and
this seam wrote it through the row's arm (:mod:`._covering`), one call per
twin, with the twin's own status, day and clearing link copied onto it.  The
twins carried nothing a side needs: a transfer's status is ONE column on the
transfer, and a side's day is its record's.  So this arm writes a side's record
DIRECTLY, and the transfer writer
(``transfer_service._status.apply_status_to_all_three``) calls it once per act
for both sides, under ONE press.

**What it writes, and the row arm's rule it follows for each fact:**

* the FIGURE and who wrote it, ONCE, on the TRANSFER (plan step
  ``balance:X-bi-6-4d-2``, rulings **R-BAL365**, **R-BAL366**:
  :attr:`~app.models.transfer.Transfer.settled_figure_pair`), ``0.00`` for a
  close of nothing; released when the transfer leaves the band.  A side's record
  states NO figure (ruling **R-BAL366**,
  ``ck_transaction_entries_side_record_states_no_figure``): it carries the
  side's leg label as its name, and the band's figure arm
  (``app.side_band_infrastructure.FIGURE_ARM``) holds the figure to the
  records at commit;
* the DAY and how it is known -- the side's resolved day
  (``transfer_service._side_days``) through ``settle_day_writer.record_settle_day``,
  so the books boundary refuses a day the account's books do not reach; a
  payment's purchase day IS its settle day (ruling **R-BAL39**), so
  ``purchased_on`` follows a day that moves;
* the STATEMENT LINK, which says a balance the owner typed already had the
  money.  It outlives the bank's day (step#6768): a line can post after the
  balance that had the payment, and says nothing against it.  A day the owner
  types after that balance's own does, and ends it (:func:`_follow_day`).  A day
  re-stated on the SAME day raises the basis by
  :func:`._covering.raises_basis`, never lowering a side's own evidence
  (``settle_day.is_evidence``);
* NO RECORD on either side where nothing moved: a payment UNDONE, the transfer
  leaving the settled band (step#6229, ruling#2030; a revert un-dated both
  records and kept them until then, ruling **R-BAL61**), and a close at
  ``$0.00`` (rulings **R-BAL82**, **R-BAL141**).  Both sides' records are taken
  off the books through the one removal act
  (:mod:`app.services.movement_removal`) in ONE call under the save's press, so
  a matched line is freed only where the page named it (rulings **R-CC127**,
  **R-CC135**).

**The transfer's optimistic-lock counter moves whenever its figure, or a
side's record or day, nets a change** (developer ruling 2026-08-18, the
``$214.37`` two-tab lost update); both popovers pin the transfer's
``version_id``.  A figure correction writes the transfer's own column, so the
counter moves with it.  A record is a row of another table, so a day
correction writes nothing of the transfer and its counter would stand still:
``flag_modified`` forces the transfer into the flush, exactly as the row
arm's ``_record_moved`` does for a row.  Until this step the transfer
service compared the twins' counters before and after the act
(``_update._bump_parent_version_if_a_leg_moved``), which saw a day move only
because the twin's own day column moved -- a side record's day is its own
now, and the arm that writes it is the one that knows.

**The tender is the side's endpoint**: a record's account is held to its
side's endpoint by the side key, so a transfer settle names no tender and a
new record books on the endpoint.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask imports;
mutates in place and never commits; the removal act's match step FLUSHES when
a match named a movement, and the caller owns the session boundary.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING, Optional

from sqlalchemy.orm.attributes import flag_modified

from app import ref_cache
from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.settled_figure import SettledFigure
from app.models.transaction_entry import TransactionEntry
from app.services import match_withdrawal, movement_removal
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.match_press import Press
from app.services.settle_day import SettleDay, is_evidence, recorded_settle_day
from app.services.settle_day_writer import record_settle_day
from app.services.status_seam._covering import raises_basis
from app.services.status_seam._record import Settlement
from app.services.status_seam._refusals import (
    reject_future_settle_day,
    reject_settle_day_without_settled_status,
    reject_settlement_on_a_deleted_row,
    reject_settlement_without_settled_status,
)
from app.services.transfer_legs import held_records, side_movements
from app.utils.balance_predicates import (
    enters_settled_band,
    settled_status_ids,
    touches_settled_band,
)

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.transfer_legs import TransferLeg


def sync_side_records(
    legs: "tuple[TransferLeg, TransferLeg]",
    new_status_id: int,
    *,
    days: "tuple[Optional[SettleDay], Optional[SettleDay]]",
    settlement: Optional[Settlement],
    press: Press | None,
) -> None:
    """Keep a transfer's two side records in step with the act its writer is applying.

    Called by the transfer writer BEFORE it writes the transfer's own status
    (``status_seam.apply_status_change``), so the transfer's ``status_id`` is
    still the status the act is LEAVING -- which is what
    ``balance_predicates.enters_settled_band`` and ``touches_settled_band``
    read.
    Four cases, total over what the writer can ask:

    * **neither before nor after in the settled band** -- a cancel of a
      Projected transfer: nothing moves;
    * **out of the band** -- the payment is undone: both sides' records are
      taken off the books and the transfer's figure goes with them;
    * **in the band with a record** -- a settle or a figure correction: the
      transfer carries the figure and each side's record its own day (a new
      record when the side holds none), or, for a ``$0.00`` figure, neither
      side keeps one;
    * **in the band with none** -- each side's record follows its day: a day
      correction re-dates it, an identity re-submit moves nothing.

    Every refusal runs before the first write, for the seam's reason: a
    refused act leaves both records untouched.  That includes the books
    boundary: each day this act will write is graded against its side's
    endpoint here (``cash_ledger.reject_movement_before_books_open``, the
    producer ``settle_day_writer.record_settle_day`` asks again at the write), so a
    day the second side's books do not reach is refused before the first
    side is written (the cp2a review's L1, measured: a settle naming the
    from-side's day onto a to-side whose books open later left the new
    from-side record staged when the to-side was refused).  The removal act
    is the exception: it refuses a line the press did not name before taking
    either record off, and the transfer's figure is written after it.

    Args:
        legs: The transfer's ``(expense, income)`` legs
            (``transfer_legs.transfer_side_leg``), each reading its side's
            record LIVE off the transfer's list for that side
            (**ruling#1984**), ``None`` when the side holds none -- so a record
            this act appends or takes out is what a later read sees.
        new_status_id: The ``ref.statuses.id`` the transfer is moving to --
            its current one for a correction.
        days: Each side's day once the act lands, ``(expense, income)``, as
            the writer resolved them (ruling **R-BAL142**); ``(None, None)``
            out of the band.
        settlement: WHAT moved, when the act records a settle; ``None``
            states no figure, so a transfer staying in the band keeps the one
            it stores and one leaving it holds none (:func:`_follow_figure`).
        press: The save's :class:`~app.services.match_press.Press`, or
            ``None`` when its door named nothing -- asked by the one removal
            act an undo and a ``$0.00`` close run.

    Raises:
        ValidationError: When a day is stated beside a status that settles
            nothing, a day is in the future (ruling **R-EJ**) or on or before
            its side's books (graded here, before any write), a record is handed over
            beside a status that settles nothing, a record would be written
            under a deleted transfer (ruling **R-CC89**), or the removal act
            would free a line the press's page did not name.
        ValueError: When the transfer ENTERS the settled band with no
            *settlement* -- a programming error, as for a row.
    """
    transfer = legs[0].transfer
    for day in days:
        reject_settle_day_without_settled_status(new_status_id, day)
        reject_future_settle_day(day)
    reject_settlement_without_settled_status(new_status_id, settlement)
    reject_settlement_on_a_deleted_row(transfer, settlement)
    # The predicate the row seam's twin refusal asks (``_seam``).
    if enters_settled_band(transfer, new_status_id) and settlement is None:
        raise ValueError(
            f"Transfer {transfer.id} is entering the settled band with no "
            "settlement record. A settle states what moved as well as when: "
            "pass settlement=Settlement(...)."
        )
    # Neither end in the band: no record moves, so none is read (the writer
    # asks the same predicate before it loads the sides' records).
    if not touches_settled_band(transfer, new_status_id):
        return
    now_settled = new_status_id in settled_status_ids()
    # A record is refused above beside a status that settles nothing, so a
    # figure here is one that moved.
    covers = settlement is not None and settlement.amount != 0
    withdraws = not now_settled or (settlement is not None and not covers)
    # The sides this act writes a day onto, each with its day: every side
    # when the act records a figure, none when an undo or a ``$0.00`` close
    # takes both records off, else each side holding a record.  One list, read by the
    # books grade and by the writes, so the grade asks of exactly the days
    # the writes write.
    if covers:
        written = tuple(zip(legs, days))
    elif withdraws:
        written = ()
    else:
        written = tuple(
            (leg, day) for leg, day in zip(legs, days)
            if leg.record is not None
        )
    _reject_days_before_books(written)
    if covers:
        moved = [
            _cover_side(leg, day, typed=_he_typed(day, days)) for leg, day in written
        ]
    elif withdraws:
        moved = [_withdraw_sides(
            legs, press,
            because=(
                match_withdrawal.RE_RECORDED if now_settled
                else match_withdrawal.UNDONE
            ),
        )]
    else:
        moved = [
            _follow_day(leg.record, day, typed=_he_typed(day, days))
            for leg, day in written
        ]
    _follow_figure(transfer, settlement, now_settled=now_settled)
    if any(moved):
        # ``status_id`` for the row arm's reason (``_covering._record_moved``):
        # the one column every path here has loaded, re-written at its value.
        flag_modified(transfer, "status_id")


def _reject_days_before_books(
    written: "tuple[tuple[TransferLeg, SettleDay], ...]",
) -> None:
    """Refuse the act when a day it writes is one its side's books do not reach.

    :func:`sync_side_records`' books grade, before its first write: each side
    the act writes a day onto, with that day, asked of the side's endpoint
    (``cash_ledger.reject_movement_before_books_open``) by the one predicate
    the writes write by (:func:`_writes_day`), so the grade is of exactly the
    days the writes write.

    **The refusal names the payment too** (finding#3050): a tick on one account's list
    settles both sides on the payment's own day (ruling#3046), so the opening in the
    way can be the other account's.  What else the save held, and whether any of it was
    saved, is the door's to say: a tick saves all or nothing, and a batch of matches
    saves its other lines (``statement_match._batch``).

    Raises:
        ValidationError: When a written day is on or before its endpoint's
            books.
    """
    for leg, day in written:
        if _writes_day(leg.record, day):
            reject_movement_before_books_open(
                _endpoint(leg).id, day.day,
                remedy=f"The payment is {leg.transfer.name}.",
            )


def _follow_figure(
    transfer, settlement: Optional[Settlement], *, now_settled: bool,
) -> None:
    """Bring *transfer*'s ONE settled figure to the act: stated, kept or released.

    * A settle or a correction (the act carries a *settlement*): the figure
      and who wrote it, ``0.00`` for a close of nothing (ruling **R-BAL365**).
    * Out of the band: cleared, whether the undo took two records off or the
      close was of nothing, so the next settle prices from the plan (step#6229,
      ruling#2030); the delete's return to plan is the same move, after its own
      removal act.  The figure's lifetime is its records' (the build plan's
      O4), and a ``$0.00`` close still SETTLED keeps its ``0.00``.
    * Otherwise kept: an act in the band stating no figure leaves it alone.
    """
    if settlement is not None:
        _state_figure(transfer, settlement)
    elif not now_settled and transfer.settled_figure_pair is not None:
        transfer.settled_figure_pair = None


def _state_figure(transfer, settlement: Settlement) -> None:
    """Store *settlement*'s figure and who wrote it on *transfer*: its one home.

    Assigned only when it differs, so an echo writes nothing and the
    transfer's version counter moves only for a figure that netted a change.
    """
    stated = SettledFigure(
        settlement.amount,
        ref_cache.movement_figure_source_id(settlement.source),
    )
    if transfer.settled_figure_pair != stated:
        transfer.settled_figure_pair = stated


def _he_typed(
    day: SettleDay, days: "tuple[Optional[SettleDay], Optional[SettleDay]]",
) -> bool:
    """Return whether *day* is one the owner typed, for its own side or the other.

    A borrowed day is as good as the one it follows: a card's side with no day of its
    own takes the bank's day for checking, or the one he typed for checking.

    Args:
        day: One side's day.
        days: Both sides' days in this act, which say whose day a borrowed one is.
    """
    word = SettledDayBasisEnum.ENTERED
    if day.basis is not SettledDayBasisEnum.BORROWED:
        return day.basis is word
    return any(other is not None and other.basis is word for other in days)


def _cover_side(leg: "TransferLeg", day: SettleDay, *, typed: bool) -> bool:
    """Ensure *leg*'s side holds one record, named for the side, on *day*.

    The record states no figure: the act's figure is the transfer's
    (:func:`_state_figure`, ruling **R-BAL366**).  A side holding a record --
    a correction of a settled transfer -- takes the side's leg label
    as its name and its day, so its id survives and a match or a log
    line naming it still names it.  A side holding none gets a new record,
    filed under the transfer by its side link, on the side's endpoint
    (:func:`_endpoint`), owned and authored by the transfer's owner, marked
    ``covers_settlement``.

    Returns:
        Whether the side's record -- its name, day or link -- netted a
        change.
    """
    record = leg.record
    if record is not None:
        renamed = record.description != leg.name
        record.description = leg.name
        return _follow_day(record, day, typed=typed) or renamed
    transfer = leg.transfer
    endpoint = _endpoint(leg)
    record = TransactionEntry(
        expense_transfer_id=None if leg.is_income else transfer.id,
        income_transfer_id=transfer.id if leg.is_income else None,
        account_id=endpoint.id,
        # The transfer's OWNER: the record's account is the owner's
        # (``fk_transaction_entries_owner_account``), the side key makes it
        # the endpoint, and the endpoint is the owner's (ruling R-BAL107).
        owner_id=transfer.user_id,
        # The AUTHOR: the seam records it on the owner's behalf.
        user_id=transfer.user_id,
        covers_settlement=True,
        description=leg.name,
    )
    _follow_day(record, day, typed=typed)
    # Appended to the side's list, the one list the leg's record is read off
    # and the one removal act takes a record out of
    # (``transfer_legs.side_movements``, ruling#1984).
    side_movements(transfer, is_income=leg.is_income).append(record)
    db.session.add(record)
    return True


def _follow_day(record: TransactionEntry, day: SettleDay, *, typed: bool) -> bool:
    """Bring *record*'s day pair to *day*, and end what it says of a balance *day* denies.

    * The civil day DIFFERS -- a settle or a correction: the record takes the
      pair, and its purchase day follows it (ruling **R-BAL39**).
    * The day is the SAME: the pair is re-stated only where *day* raises the
      basis (:func:`~._covering.raises_basis`).
    * The link to a balance that had the money ends where the owner types a later day
      (:func:`_he_dates_it_after`).  *Any new day ended it until step#6768*, so
      $200.00 in the $800.00 typed for Jan 17 came off a second time once the bank's
      line of Jan 18 was matched: $600.00 owed.
    * Evidence that the money moved before the balance the record says it
      was not yet out of ends that (:func:`_was_out_by_then`).

    Args:
        record: The side's record.
        day: The day being written.
        typed: Whether the owner typed it (:func:`_he_typed`).

    Returns:
        Whether the record's day pair or link netted a change.
    """
    if not _writes_day(record, day):
        return False
    moves = record.settled_on != day.day
    if moves:
        record.purchased_on = day.day
    record_settle_day(record, day)
    if typed and _he_dates_it_after(record, day):
        record.reconciled_by_id = None
    if _was_out_by_then(record, day):
        record.after_balance_id = None
    return True


def _he_dates_it_after(record: TransactionEntry, day: SettleDay) -> bool:
    """Return whether *day* is after the balance *record* is linked to.

    Args:
        record: The side's record.
        day: A day the owner typed.

    Returns:
        ``False`` too for a record linked to no balance.
    """
    if record.reconciled_by_id is None:
        return False
    named = db.session.get(AccountAnchorHistory, record.reconciled_by_id)
    return day.day > named.observed_on


def _was_out_by_then(record: TransactionEntry, day: SettleDay) -> bool:
    """Return whether *day* shows money left before the balance *record* names.

    $200.00 not yet out of the $2,000.00 typed for Jan 14, and the bank's own line then
    dates it Jan 13: the $2,000.00 had already lost it.  A line of Jan 14 itself does not
    say the hour, so what the owner said stands (ruling#6700's rule for a card), and a day
    borrowed from the card's side says nothing of this account's bank.

    Args:
        record: The side's record.
        day: The day being written.

    Returns:
        ``False`` too for a record naming no balance.
    """
    if record.after_balance_id is None or not is_evidence(day):
        return False
    named = db.session.get(AccountAnchorHistory, record.after_balance_id)
    return day.day < named.observed_on


def _writes_day(record: Optional[TransactionEntry], day: SettleDay) -> bool:
    """Return whether this arm writes *day*'s pair onto a side holding *record*.

    The one predicate :func:`_follow_day` writes by and
    :func:`sync_side_records`' books grade asks by, so the grade is of exactly
    the days the writes write.  A side holding no record takes *day* with
    the new record :func:`_cover_side` files; a record whose civil day
    differs takes it; on the SAME day, only a day that raises the record's
    basis (:func:`~._covering.raises_basis`) is written.

    Args:
        record: The side's record, or ``None`` when it holds none.
        day: The day the act resolved for the side.

    Returns:
        Whether the record's day pair is (re-)written.
    """
    if record is None or record.settled_on != day.day:
        return True
    return raises_basis(day, recorded_settle_day(record))


def _endpoint(leg: "TransferLeg") -> Account:
    """Return the account *leg*'s side is on: the transfer's endpoint for it.

    Read off the transfer's account RELATIONSHIP rather than its id column,
    because an endpoint move earlier in the same act assigns the relationship
    and the column reads the old account until a flush.
    """
    transfer = leg.transfer
    return transfer.to_account if leg.is_income else transfer.from_account


def _withdraw_sides(
    legs: "tuple[TransferLeg, TransferLeg]", press: Press | None, *,
    because: str,
) -> bool:
    """Take every record the two sides hold off the books: nothing moved.

    A payment undone keeps none (step#6229), and nor does a ``$0.00`` close
    (rulings **R-BAL82**, **R-BAL141**: no day and no link either); the band's
    figure arm ties a stored ``0.00`` to no record on either side at commit
    (ruling **R-BAL365**).  Both sides in ONE call of the one removal act,
    under the save's press.

    Args:
        legs: The ``(expense, income)`` legs with their records.
        press: The save's press, or ``None`` when its door named nothing.
        because: The withdrawal event's sentence
            (``match_withdrawal.UNDONE`` or ``RE_RECORDED``).

    Returns:
        Whether any record was taken off.
    """
    records = held_records(legs)
    if not records:
        return False
    movement_removal.remove_movements(
        records, legs[0].transfer.user_id,
        because=because, press=press,
    )
    return True


def record_side_clearing(leg: "TransferLeg", anchor_id: int) -> None:
    """Record WHICH statement showed one side of a transfer (ruling **R-FL**).

    The side twin of :func:`._covering.record_clearing`.  A statement of
    account X links the record on X, whose account is its side's endpoint.
    Per SIDE and never mirrored to the other: a transfer leaves one bank and
    arrives at another, and the other account's statement is a document nobody
    read in this act.  A side holding no record -- a ``$0.00`` close -- keeps
    no link (ruling **R-BAL141**): there is no money on that account for the
    statement to have shown.  The caller settles first, so the record it links
    exists.

    The account is read off the assertion the link names, never passed beside
    it: a caller handing both could pair one account's assertion with another
    account (rule 14).

    Args:
        leg: The side, its record read as it stands now (live, off the
            transfer's list for the side, **ruling#1984**).
        anchor_id: The ``budget.account_anchor_history`` row that was read.
    """
    record = leg.record
    if record is None:
        return
    statement_account_id = db.session.get(
        AccountAnchorHistory, anchor_id,
    ).account_id
    if record.account_id == statement_account_id:
        record.reconciled_by_id = anchor_id


def release_side_clearing(leg: "TransferLeg", anchor_ids: Collection[int]) -> None:
    """Take back that one of *anchor_ids* showed *leg*'s side, where one did.

    :func:`record_side_clearing` undone, for a payment its owner now says was not in a
    balance he had said it was in (step#6528).  Its day stands, and so does a link to a
    balance that is none of these.

    Args:
        leg: The side.
        anchor_ids: The ``budget.account_anchor_history`` rows that did not show it.
    """
    record = leg.record
    if record is not None and record.reconciled_by_id in anchor_ids:
        record.reconciled_by_id = None


def record_side_left_out(leg: "TransferLeg", anchor_id: int | None) -> None:
    """Record the last balance *leg*'s money was not yet out of, or that there is none.

    What the owner says of the paying side (step#6528, ruling#6763).  Money not out of the
    LAST balance typed for the account is out of none before it either, so a link saying
    one had shown it goes.  A side holding no record, a ``$0.00`` close, moved nothing.

    Args:
        leg: The paying side, its record read as it stands now.
        anchor_id: The account's last balance, or ``None`` where the side's day places it.
    """
    record = leg.record
    if record is None:
        return
    record.after_balance_id = anchor_id
    if anchor_id is not None:
        record.reconciled_by_id = None
    # The transfer's version covers its sides' records (:func:`sync_side_records`).
    flag_modified(leg.transfer, "status_id")


def free_moving_side_record(
    record: TransactionEntry, owner_id: int, press: Press | None,
) -> None:
    """Free a side's record for its endpoint's move: out of its matches, unlinked, flushed.

    The first half of carrying a side's record to a new endpoint (ruling
    **R-BAL168**; design D5 of plan step ``balance:X-bi-6-4d-2``), called by
    ``transfer_service._endpoints`` BEFORE the transfer's accounts are
    assigned.  A match asserts that a named account's bank line IS this
    payment, and a statement link that a named account's statement showed it;
    money that moved on another account was shown by neither, and the
    composite keys holding each to the record's account
    (``fk_statement_match_members_entry_account``,
    ``fk_transaction_entries_reconciled_by``) would refuse the side key's
    ``ON UPDATE CASCADE`` while either stands.  So the record leaves its
    matches through ``match_withdrawal.withdraw_for_moved_movement`` -- which
    frees a line only where the save's press NAMED it, and otherwise refuses,
    so nothing saves (ruling **R-BAL229**: the page check governs the move,
    and no screen names one today) -- its link is released, and the balance it says
    the money was not yet out of (``fk_transaction_entries_after_balance``), and all is
    FLUSHED: the cascade fires inside the transfer's own ``UPDATE``, which the
    unit of work orders before this record's.

    Args:
        record: The moving side's record.
        owner_id: The transfer's owner.
        press: The save's press, or ``None`` when its door named nothing.

    Raises:
        ValidationError: When the withdrawal would free a line *press*'s page
            did not name.
    """
    match_withdrawal.withdraw_for_moved_movement(record.id, owner_id, press=press)
    record.reconciled_by_id = None
    record.after_balance_id = None
    db.session.flush()


def land_moved_side_record(
    record: TransactionEntry, account: Account, day: SettleDay,
) -> None:
    """Land a freed side record on its side's NEW endpoint, on its borrowed day.

    The second half of :func:`free_moving_side_record`, called as the
    transfer's accounts are assigned.  The account is assigned in the session
    as both the column and the relationship (ruling **R-BAL46**: the ORM never
    learns what a cascade writes, and the books boundary below reads the
    column).  The record takes *day* -- the moved side's day, now
    ``borrowed`` (ruling **R-BAL168**: its evidence was about the old
    account) -- through ``settle_day_writer.record_settle_day``, whose books boundary
    refuses, by the day's name, a day the NEW account's books do not reach
    before any flush, rather than meeting the deferred
    ``ck_movement_after_books_open`` at COMMIT.  This is the one place a
    side's evidence is LOWERED, because the move voids it; the arm's follow
    rule never lowers it.

    Args:
        record: The freed record.
        account: The side's new endpoint (:class:`~app.models.account.Account`).
        day: The moved side's ``borrowed`` day.

    Raises:
        ValidationError: When *day* is on or before the new account's opening.
    """
    record.account_id = account.id
    record.account = account
    if record.settled_on != day.day:
        record.purchased_on = day.day
    record_settle_day(record, day)
