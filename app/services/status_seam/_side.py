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
transfer, and a side's day is its record's.  So this arm asks
``money_writer`` for both sides' records at once, and the transfer writer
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
* the DAY and how it is known, for a side its bank or its owner gave one, through
  ``money_writer.state_bank_day``, which decides what a changed day does to the balance the
  side was found in.  A side nobody gave a day stores none, and ``money_moved`` works one
  out as it is read (step#7250);
* NO RECORD on either side where nothing moved: a payment UNDONE, the transfer
  leaving the settled band (step#6229, ruling#2030; a revert un-dated both
  records and kept them until then, ruling **R-BAL61**), and a close at
  ``$0.00`` (rulings **R-BAL82**, **R-BAL141**).  Both sides' records are taken
  off the books through the one removal act
  (:func:`app.services.money_writer.remove`) in ONE call under the save's press, so
  a matched line is freed only where the page named it (rulings **R-CC127**,
  **R-CC135**).

**The transfer's version rises whenever its figure, or a side's record or day,
nets a change** (developer ruling 2026-08-18, the ``$214.37`` two-tab lost
update), since both popups post the transfer's: the writer raises it, whichever
of those it changed (``money_writer``).

**The tender is the side's endpoint**: a record's account is held to its
side's endpoint by the side key, so a transfer settle names no tender and a
new record books on the endpoint.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask imports;
mutates in place and never commits; the removal act's match step FLUSHES when
a match named a movement, and the caller owns the session boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Optional

from app.extensions import db
from app.models.transfer import Transfer
from app.services import money_writer
from app.services.match_press import Press
from app.services.settle_day import SettleDay
from app.services.status_seam._record import Settlement
from app.services.status_seam._refusals import (
    reject_future_settle_day,
    reject_settle_day_without_settled_status,
    reject_settlement_on_a_deleted_row,
    reject_settlement_without_settled_status,
)
from app.services.transfer_legs import held_records
from app.utils.balance_predicates import (
    enters_settled_band,
    settled_status_ids,
    touches_settled_band,
)

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.transfer_legs import TransferLeg


@dataclass(frozen=True)
class SideDays:
    """What an act leaves a transfer saying of when its money moved.

    Attributes:
        given: The day given for each side, ``(expense, income)``, by its bank or its owner;
            ``None`` for one nobody gave.
        paid_on: The day it was paid, kept to place such a side; ``None`` out of the band.
    """

    given: "tuple[SettleDay | None, SettleDay | None]" = (None, None)
    paid_on: date | None = None


def sync_side_records(
    legs: "tuple[TransferLeg, TransferLeg]",
    new_status_id: int,
    *,
    days: SideDays,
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
        days: What the act leaves each side saying of its day, and the day the
            transfer was paid; no day out of the band.
        settlement: WHAT moved, when the act records a settle; ``None``
            states no figure, so a transfer staying in the band keeps the one
            it stores and one leaving it holds none.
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
    for day in days.given:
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
    held = _held_ids(legs)
    if settlement is None and new_status_id in settled_status_ids():
        # A ``$0.00`` close holds none to date.
        _state_days(held, days.given)
    elif settlement is None or settlement.amount == 0:
        _withdraw_sides(transfer, held, settlement, press)
    elif held:
        _state_days(held, days.given)
        money_writer.edit(held[0], figure=_figure_of(settlement))
    else:
        money_writer.record(
            transfer,
            [
                money_writer.NewSide(account.id, day)
                # The RELATIONSHIPS, not their id columns: an account changed earlier in
                # this save is on the relationship alone until a flush.
                for account, day in zip(
                    (transfer.from_account, transfer.to_account), days.given, strict=True,
                )
            ],
            # By the owner: the seam records it on their behalf.
            money_writer.NewEvent(
                _figure_of(settlement), by_user_id=transfer.user_id, own_day=days.paid_on,
            ),
        )


def _held_ids(legs: "tuple[TransferLeg, TransferLeg]") -> list[int]:
    """Return the ids of the records the sides hold, by which the writer is told of them.

    A record this same save made has none until it is flushed.  Only then is there a flush: a
    save that corrects a payment writes its transfer once.
    """
    held = held_records(legs)
    if any(record.id is None for record in held):
        db.session.flush()
    return [record.id for record in held]


def _figure_of(settlement: Settlement) -> money_writer.Figure:
    """Return what *settlement* says moved, and who said so."""
    return money_writer.Figure(settlement.amount, settlement.source)


def _state_days(
    held: list[int], days: "tuple[SettleDay | None, SettleDay | None]",
) -> None:
    """State the day each side's bank took the money, both in one call.

    A day the second account's books do not reach is refused before the first is
    written (the cp2a review's L1).
    """
    if held:
        money_writer.state_bank_day(dict(zip(held, days, strict=True)))


def _withdraw_sides(
    transfer: Transfer, held: list[int], settlement: Settlement | None,
    press: Press | None,
) -> None:
    """Take both sides' records off the books: the payment is undone, or moved nothing.

    A payment undone keeps none (step#6229), and nor does a ``$0.00`` close
    (rulings **R-BAL82**, **R-BAL141**: no day and no link either).  Both in ONE
    call of the one removal act, under the save's press, and then what the transfer
    says of a close at nothing: who said so, or that it is unpaid again.

    Args:
        transfer: The transfer.
        held: Its sides' records: none where it was closed at ``$0.00``.
        settlement: The ``$0.00`` close, or ``None`` where the payment is undone.
        press: The save's press, or ``None`` when its door named nothing.
    """
    if held:
        money_writer.remove(
            held, transfer.user_id,
            because=(
                money_writer.UNDONE if settlement is None
                else money_writer.RE_RECORDED
            ),
            press=press,
        )
    money_writer.close_at_nothing(
        transfer, None if settlement is None else settlement.source,
    )
