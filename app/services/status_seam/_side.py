"""
Shekel Budget App -- Status seam: what moved for a TRANSFER (the Transfer arm).

A paid transfer is one event with a side on each of its two accounts and one amount
(step#7254), so this arm is told of both sides at once, and the transfer writer
(``transfer_service._status.apply_status_to_all_three``) calls it once per act.

**What it writes, and the row arm's rule it follows for each fact:**

* **HOW MUCH**, once, on the event;
* **the DAY each account's bank took it**, for a side its bank or its owner gave one, through
  ``money_writer.state_bank_day``, which decides what a changed day does to the balance the
  side was found in.  A side nobody gave a day stores none, and ``money_moved`` works one
  out as it is read (step#7250);
* **NOTHING where nothing moved**: a payment UNDONE, the transfer leaving the settled band
  (step#6229, ruling#2030), and a close at ``$0.00`` (rulings **R-BAL82**, **R-BAL141**).  A
  transfer that is Paid and has no event is the close at nothing, so no figure is stored to
  say so.  Both sides go through the one removal act (:func:`app.services.money_writer.remove`)
  in ONE call, which refuses where a bank line is matched to either (**ruling#563**).

**The transfer's version rises whenever its amount or a side's day nets a change**
(developer ruling 2026-08-18, the ``$214.37`` two-tab lost
update), since both popups post the transfer's: the writer raises it, whichever
of those it changed (``money_writer``).

**The tender is the side's endpoint**: a side's account is its end of the transfer, so a
transfer settle names no tender.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask imports;
mutates in place and never commits; the caller owns the session boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Optional

from app.extensions import db
from app.services import money_writer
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
        sent_on: The day a transfer being paid was sent, kept to place a side nobody gave a
            day.  ``None`` where another day says it, and out of the band.
    """

    given: "tuple[SettleDay | None, SettleDay | None]" = (None, None)
    sent_on: date | None = None


def sync_side_records(
    legs: "tuple[TransferLeg, TransferLeg]",
    new_status_id: int,
    *,
    days: SideDays,
    settlement: Optional[Settlement],
) -> None:
    """Keep what moved for a transfer in step with the act its writer is applying.

    Called by the transfer writer BEFORE it writes the transfer's own status
    (``status_seam.apply_status_change``), so the transfer's ``status_id`` is
    still the status the act is LEAVING -- which is what
    ``balance_predicates.enters_settled_band`` and ``touches_settled_band``
    read.
    Four cases, total over what the writer can ask:

    * **neither before nor after in the settled band** -- a cancel of a
      Projected transfer: nothing moves;
    * **out of the band** -- the payment is undone: both sides are taken off the books;
    * **in the band with a record** -- a settle or a correction: the event carries the
      amount and each side its own day (a new event when the transfer holds none), or, for a
      ``$0.00`` amount, the transfer keeps none;
    * **in the band with none** -- each side follows its day: a day
      correction re-dates it, an identity re-submit moves nothing.

    Every refusal runs before the first write, for the seam's reason: a
    refused act leaves both sides untouched.  That includes the books
    boundary: a day the second side's books do not reach is refused before
    the first side is written (the cp2a review's L1, measured: a settle naming
    the from-side's day onto a to-side whose books open later left the new
    from-side record staged when the to-side was refused).  What a matched bank
    line refuses is the writer's own to say (``money_writer``), so it comes from
    the act itself: before either side is taken off, and before the amount or
    that side's day is written.

    Args:
        legs: The transfer's ``(expense, income)`` legs
            (``transfer_legs.transfer_side_leg``), each reading its side LIVE off the
            transfer's event (**ruling#1984**), ``None`` when there is none -- so what
            this act records or takes out is what a later read sees.
        new_status_id: The ``ref.statuses.id`` the transfer is moving to --
            its current one for a correction.
        days: What the act leaves each side saying of its day, and the day a transfer being
            paid was sent; no day out of the band.
        settlement: WHAT moved, when the act records a settle; ``None``
            states no amount, so a transfer staying in the band keeps its own
            and one leaving it holds none.

    Raises:
        ValidationError: When a day is stated beside a status that settles
            nothing, a day is in the future (ruling **R-EJ**) or on or before
            its side's books (graded here, before any write), a record is handed over
            beside a status that settles nothing, or a record would be written
            under a deleted transfer (ruling **R-CC89**).
        MatchedToABankLine: When a bank line is matched to either side and the act
            would change what it says: the amount, that side's day, or that the
            money moved.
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
    # Neither end in the band: nothing moves, so nothing is read (the writer
    # asks the same predicate before it loads the sides).
    if not touches_settled_band(transfer, new_status_id):
        return
    held = _held_ids(legs)
    if settlement is None and new_status_id in settled_status_ids():
        # A ``$0.00`` close holds none to date.
        _state_days(held, days.given)
    elif settlement is None or settlement.amount == 0:
        if held:
            money_writer.remove(held)
    elif held:
        _state_days(held, days.given)
        money_writer.edit(held[0], amount=settlement.amount)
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
                settlement.amount, by_user_id=transfer.user_id, is_purchase=False,
                own_day=days.sent_on,
            ),
        )


def _held_ids(legs: "tuple[TransferLeg, TransferLeg]") -> list[int]:
    """Return the ids of the transfer's two sides, by which the writer is told of them.

    A side this same save made has none until it is flushed.  Only then is there a flush: a
    save that corrects a payment writes its transfer once.
    """
    held = held_records(legs)
    if any(record.id is None for record in held):
        db.session.flush()
    return [record.id for record in held]


def _state_days(
    held: list[int], days: "tuple[SettleDay | None, SettleDay | None]",
) -> None:
    """State the day each side's bank took the money, both in one call.

    A day the second account's books do not reach is refused before the first is
    written (the cp2a review's L1).
    """
    if held:
        money_writer.state_bank_day(dict(zip(held, days, strict=True)))
