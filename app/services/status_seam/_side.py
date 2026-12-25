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
  (``transfer_service._side_days``) through ``money_writer.state_bank_day``,
  which decides what a changed day does to the balance the side was found in;
* NO RECORD on either side where nothing moved: a payment UNDONE, the transfer
  leaving the settled band (step#6229, ruling#2030; a revert un-dated both
  records and kept them until then, ruling **R-BAL61**), and a close at
  ``$0.00`` (rulings **R-BAL82**, **R-BAL141**).  Both sides' records are taken
  off the books through the one removal act
  (:func:`app.services.money_writer.remove`) in ONE call under the save's press, so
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

from typing import TYPE_CHECKING, Optional

from sqlalchemy.orm.attributes import flag_modified

from app import ref_cache
from app.extensions import db
from app.models.account import Account
from app.models.settled_figure import SettledFigure
from app.models.transaction_entry import TransactionEntry
from app.services import money_writer
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.match_press import Press
from app.services.settle_day import SettleDay
from app.services.settle_day_writer import record_settle_day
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
    boundary: a day the second side's books do not reach is refused before
    the first side is written (the cp2a review's L1, measured: a settle naming
    the from-side's day onto a to-side whose books open later left the new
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
    if covers:
        moved = _cover_sides(legs, days)
    elif withdraws:
        moved = _withdraw_sides(
            legs, press,
            because=(
                money_writer.RE_RECORDED if now_settled
                else money_writer.UNDONE
            ),
        )
    else:
        # A ``$0.00`` close holds none to date.
        moved = bool(held_records(legs)) and _state_days(legs, days)
    _follow_figure(transfer, settlement, now_settled=now_settled)
    if moved:
        # ``status_id`` for the row arm's reason (``_covering._record_moved``):
        # the one column every path here has loaded, re-written at its value.
        flag_modified(transfer, "status_id")


def _follow_figure(
    transfer, settlement: Optional[Settlement], *, now_settled: bool,
) -> None:
    """Bring *transfer*'s ONE settled figure to the act: stated, kept or released.

    * A settle or a correction (the act carries a *settlement*): the figure
      and who wrote it, ``0.00`` for a close of nothing (ruling **R-BAL365**).
    * Out of the band: cleared, so the next settle prices from the plan
      (step#6229, ruling#2030).  An undone payment's went with its two records
      (``money_writer.remove``); what is left to clear here is a close of
      nothing, which held none, and the delete's return to plan.  A ``$0.00``
      close still SETTLED keeps its ``0.00``.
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


def _cover_sides(
    legs: "tuple[TransferLeg, TransferLeg]", days: "tuple[SettleDay, SettleDay]",
) -> bool:
    """Ensure each side holds one record, named for the side, on its day.

    A record states no figure: the act's figure is the transfer's
    (:func:`_state_figure`, ruling **R-BAL366**).  Sides holding records -- a
    correction of a settled transfer -- keep them, so a match or a log line
    naming one still names it.  Sides holding none each get a new one.

    Returns:
        Whether a record -- its name, day or link -- netted a change.
    """
    if any(leg.record is None for leg in legs):
        # Before either is written: the second account's books may refuse its day.
        for leg, day in zip(legs, days, strict=True):
            reject_movement_before_books_open(_endpoint(leg).id, day.day)
        for leg, day in zip(legs, days, strict=True):
            _record_side(leg, day)
        return True
    dated = _state_days(legs, days)
    renamed = False
    for leg in legs:
        renamed = renamed or leg.record.description != leg.name
        leg.record.description = leg.name
    return dated or renamed


def _state_days(
    legs: "tuple[TransferLeg, TransferLeg]", days: "tuple[SettleDay, SettleDay]",
) -> bool:
    """State the day each side's bank took the money; say whether either changed.

    Both in one call: a day the second account's books do not reach is refused
    before the first is written (the cp2a review's L1).
    """
    return bool(money_writer.state_bank_day({
        leg.record.id: day for leg, day in zip(legs, days, strict=True)
    }))


def _record_side(leg: "TransferLeg", day: SettleDay) -> None:
    """Write *leg*'s side a new record on *day*, on the side's endpoint.

    Filed under the transfer by its side link, owned and authored by the
    transfer's owner, marked ``covers_settlement``.
    """
    transfer = leg.transfer
    record = TransactionEntry(
        expense_transfer_id=None if leg.is_income else transfer.id,
        income_transfer_id=transfer.id if leg.is_income else None,
        account_id=_endpoint(leg).id,
        # The transfer's OWNER: the record's account is the owner's
        # (``fk_transaction_entries_owner_account``), the side key makes it
        # the endpoint, and the endpoint is the owner's (ruling R-BAL107).
        owner_id=transfer.user_id,
        # The AUTHOR: the seam records it on the owner's behalf.
        user_id=transfer.user_id,
        covers_settlement=True,
        description=leg.name,
        purchased_on=day.day,
    )
    record_settle_day(record, day)
    # Appended to the side's list, the one list the leg's record is read off
    # and the one removal act takes a record out of
    # (``transfer_legs.side_movements``, ruling#1984).
    side_movements(transfer, is_income=leg.is_income).append(record)
    db.session.add(record)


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
            (``money_writer.UNDONE`` or ``RE_RECORDED``).

    Returns:
        Whether any record was taken off.
    """
    records = held_records(legs)
    if not records:
        return False
    money_writer.remove(
        [record.id for record in records], legs[0].transfer.user_id,
        because=because, press=press,
    )
    return True
