"""
Shekel Budget App -- Transfer Service: what a MOVE means for a card's PAYOFF ROW

A payoff row (:func:`~app.services.payoff_row.is_payoff_row`) is the card's
worked-out payment for one paycheck: it asks for what the card owes when that
paycheck starts.  Its figure belongs to the paycheck, so a row moved to a later
one has no money of its own to bring, and the paycheck it would land in has a
payoff row already.

**Two rows in one paycheck split what the card owes by date, and the split was
wrong once anything was bought between the two dates** (task#4807;
measured).  $800 on the card Jan 10, Jan 16's payoff carried into Jan 30's
paycheck on Feb 1, and $50 bought Jan 31: Jan 30's row asked the $800 and the
carried row, dated Feb 1, the $50, so the $50 left checking a paycheck early and
checking read $150.00 on Feb 12 where it keeps $200.00.

**So a later paycheck's move CANCELS, and never moves** (**ruling#4909**
and **ruling#4910**, developer 2026-12-19):

* Carry Forward and the popup's Pay Period both put the payment off until the
  paycheck chosen.  The row is cancelled where it is, and so is each unpaid
  payoff row from its paycheck up to the chosen one, typed over or not, because
  an unpaid one in between would ask the money first.  The chosen paycheck's own
  payoff row then asks for what the card owes.
* That paycheck's own row is never written.  Typed over, paid, cancelled or
  missing, it stays so, and what is left waits for the next payoff row nobody
  changed.
* An earlier paycheck is refused, saying what to do instead: that paycheck has a
  payoff row too, and a bigger amount typed on it, or a one-time transfer to the
  card, pays the card sooner.

**One decision, read by every surface** (:func:`payoff_moves`): the transfer
door acts on it, whichever screen asked (:func:`put_a_payoff_off`), and the
Carry Forward window and the popup say it before the press, in the same words
(:attr:`PayoffMove.says`).

A scheduled payment, a standing transfer and a one-time transfer into the card
move as :mod:`._placed` says: each pays its own statement or is its own money.

Flask-isolated like the rest of the package.  Deciding reads the definition's
rows in one query and writes nothing.
"""

import enum
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import contains_eager

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transfer import Transfer
from app.services.cash_ledger import AmountRule, transfer_amount_rule
from app.services.pay_calendar import DerivedPeriod
from app.services.payoff_row import is_payoff_row
from app.utils.balance_predicates import is_projected, settled_status_ids

#: What an earlier paycheck is refused with (**ruling#4910**).
A_PAYOFF_MAY_NOT_MOVE_EARLIER = (
    "A card's payment can't move to an earlier paycheck. To pay the card "
    "sooner, type a bigger amount on that paycheck's payment, or add a "
    "one-time transfer to the card."
)

#: What a save is refused with when it states more than the move (decided under
#: ruling **R-BAL207**): the move cancels the row, so the figure, the date or the
#: status would be saved on a row that asks for nothing.
NOTHING_ELSE_WITH_A_PAYOFFS_MOVE = (
    "Moving a card's payment to a later paycheck cancels it, so its amount, "
    "date or status can't change in the same save. Save the move on its own, "
    "or make the change without moving it."
)

#: What a save states about the row that a cancelled one would drop.
_STATED_ABOUT_THE_ROW = frozenset({"amount_ownership", "due_date"})


class _OwnRow(enum.Enum):
    """What the chosen paycheck's own payoff row does once the money is put off to it."""

    ASKS = "asks"            # worked out and unpaid: it asks what the card owes
    TYPED = "typed"          # unpaid, its amount typed over
    PAID = "paid"
    CANCELLED = "cancelled"
    MISSING = "missing"      # deleted, or the paycheck never held one


#: What each says, after the sentence naming the cancelled rows.
_OWN_ROW_SAYS = {
    _OwnRow.ASKS: "The {own} payment will ask for what the card owes then.",
    _OwnRow.TYPED: (
        "The {own} payment keeps the amount typed on it, and anything left "
        "waits for {waits_for}."
    ),
    _OwnRow.PAID: (
        "The {own} payment is already paid, so anything left waits for "
        "{waits_for}."
    ),
    _OwnRow.CANCELLED: (
        "The {own} payment stays cancelled, so what the card owes waits for "
        "{waits_for}."
    ),
    _OwnRow.MISSING: (
        "The {paycheck} paycheck has no payment to the card, so what the card "
        "owes waits for {waits_for}."
    ),
}


@dataclass(frozen=True)
class PayoffMove:
    """What moving one payoff row to one other paycheck does.

    Attributes:
        cancelled: The rows it cancels, in paycheck order, the moved row among
            them; empty for a move it refuses.
        says: What it does, in the words every surface shows: which rows it
            cancels and which row then asks, or why it is refused.
        refused: Whether the paycheck is an earlier one, which no payoff row may
            move to.
    """

    cancelled: "tuple[Transfer, ...]"
    says: str
    refused: bool = False


def payoff_moves(
    transfer: Transfer, targets: "Iterable[DerivedPeriod]",
) -> "dict[int, PayoffMove]":
    """Return what moving payoff row *transfer* to each of *targets* does.

    **The one decision** the transfer door, the Carry Forward window and the
    popup read.  The popup asks it of every paycheck its Pay Period box offers,
    so the definition's rows are read once for them all, and not at all where no
    target is another paycheck than the row's own: an ordinary save names the
    paycheck the row is in.

    Args:
        transfer: The transfer, before any write.
        targets: The paychecks it might move to, off the owner's calendar.

    Returns:
        ``{paycheck id: its PayoffMove}`` for each target that is not the row's
        own paycheck; empty for a transfer that is not a payoff row, which a move
        moves.
    """
    others = [
        target for target in targets if target.period_id != transfer.pay_period_id
    ]
    if not others or not is_payoff_row(transfer):
        return {}
    starts_on = transfer.pay_period.start_date
    rows = _rows_from(transfer, starts_on)
    return {
        target.period_id: (
            _put_off_to(transfer, target, rows) if target.start_date > starts_on
            else PayoffMove((), A_PAYOFF_MAY_NOT_MOVE_EARLIER, refused=True)
        )
        for target in others
    }


def _rows_from(transfer: Transfer, starts_on: date) -> "list[Transfer]":
    """Return the live rows of *transfer*'s definition from its paycheck on.

    Args:
        transfer: The payoff row.
        starts_on: Its paycheck's first day.

    Returns:
        The rows in *transfer*'s scenario, whatever their status, each with its
        paycheck loaded, in paycheck order.
    """
    return (
        db.session.query(Transfer)
        .join(Transfer.pay_period)
        .options(contains_eager(Transfer.pay_period))
        .filter(
            Transfer.user_id == transfer.user_id,
            Transfer.transfer_template_id == transfer.transfer_template_id,
            Transfer.scenario_id == transfer.scenario_id,
            Transfer.is_deleted.is_(False),
            PayPeriod.start_date >= starts_on,
        )
        .order_by(PayPeriod.start_date, Transfer.id)
        .all()
    )


def _asks_for_what_is_owed(row: Transfer) -> bool:
    """Return whether payoff *row* is unpaid and still the card's to work out."""
    return is_projected(row) and transfer_amount_rule(row) is AmountRule.CARD_PAYMENT


def _state_of(row: "Transfer | None") -> _OwnRow:
    """Return what the chosen paycheck's own payoff *row* does, ``None`` for none."""
    if row is None:
        return _OwnRow.MISSING
    if is_projected(row):
        return _OwnRow.ASKS if _asks_for_what_is_owed(row) else _OwnRow.TYPED
    if row.status_id in settled_status_ids():
        return _OwnRow.PAID
    return _OwnRow.CANCELLED


def _put_off_to(
    transfer: Transfer, target: DerivedPeriod, rows: "list[Transfer]",
) -> PayoffMove:
    """Return what putting payoff row *transfer* off to later paycheck *target* does.

    Args:
        transfer: The row.
        target: The later paycheck.
        rows: :func:`_rows_from`'s answer for *transfer*.

    Returns:
        The :class:`PayoffMove`, refusing nothing.
    """
    cancelled = tuple(
        row for row in rows
        if row.pay_period.start_date < target.start_date
        and (row is transfer or (is_projected(row) and is_payoff_row(row)))
    )
    in_target = [row for row in rows if row.pay_period_id == target.period_id]
    own = next(
        (row for row in in_target if _asks_for_what_is_owed(row)),
        next(iter(in_target), None),
    )
    later = next(
        (
            row for row in rows
            if row.pay_period.start_date > target.start_date
            and _asks_for_what_is_owed(row)
        ),
        None,
    )
    what_then = _OWN_ROW_SAYS[_state_of(own)].format(
        own=None if own is None else _day(own),
        paycheck=target.label,
        waits_for=(
            "the card's next payment" if later is None
            else f"the {_day(later)} payment"
        ),
    )
    return PayoffMove(
        cancelled, f"{_what_is_cancelled(cancelled)} {what_then}",
    )


def _what_is_cancelled(cancelled: "tuple[Transfer, ...]") -> str:
    """Return the sentence naming the rows a put-off cancels, by the day each is due."""
    days = [_day(row) for row in cancelled]
    if len(days) == 1:
        return f"The {days[0]} payment will be cancelled, not moved."
    return (
        f"The {', '.join(days[:-1])} and {days[-1]} payments will be cancelled, "
        "not moved."
    )


def _day(row: Transfer) -> str:
    """Return the day *row* is due, as the sentences name a row (``"Jan 16"``)."""
    return f"{row.due_date:%b} {row.due_date.day}"


def put_a_payoff_off(
    transfer: Transfer, updates: "dict[str, object]",
    target: "DerivedPeriod | None",
) -> "tuple[Transfer, ...]":
    """Turn a payoff row's move into the cancel it is, before any write.

    The pre-write half of a payoff row's move, asked by
    ``._update._apply_transfer_updates`` once the paycheck the save names is
    resolved and before any rule about a moved row's date.  The save's own
    cancel goes through the status arm every cancel does; the rows in between are
    the caller's to cancel with it, once nothing is left to refuse the save.

    Args:
        transfer: The transfer being updated, before any write.
        updates: The update kwargs, mutated in place for a payoff row's move: the
            paycheck and the hold a move raises are dropped, since the row stays
            where its repeat put it, and the status becomes Cancelled.
        target: The paycheck the save names, off the owner's calendar; ``None``
            when it names none of the period-bearing fields.

    Returns:
        The OTHER rows to cancel, in paycheck order; empty when the save moves no
        payoff row.

    Raises:
        ValidationError: The paycheck is an earlier one, or the save states an
            amount, a date or a status beside the move.
    """
    if target is None:
        return ()
    move = payoff_moves(transfer, (target,)).get(target.period_id)
    if move is None:
        return ()
    if move.refused:
        raise ValidationError(move.says)
    if not _states_only_a_move(transfer, updates):
        raise ValidationError(NOTHING_ELSE_WITH_A_PAYOFFS_MOVE)
    for dropped in ("pay_period_id", "is_override"):
        updates.pop(dropped, None)
    updates["status_id"] = ref_cache.status_id(StatusEnum.CANCELLED)
    return tuple(row for row in move.cancelled if row is not transfer)


def _states_only_a_move(
    transfer: Transfer, updates: "dict[str, object]",
) -> bool:
    """Return whether a payoff row's move arrives with nothing a cancelled row drops.

    The popup posts the row's status on every save, so a Projected row's own
    status is an echo.  Cancelled is what the move writes: it is allowed, and a
    row already cancelled -- by a save earlier in the same Carry Forward -- stays
    so.  A paid or cancelled row set back to Projected in the save that moves it
    is refused, the move cancelling what the save asks to plan again.
    """
    if _STATED_ABOUT_THE_ROW & updates.keys():
        return False
    status_after = updates.get("status_id", transfer.status_id)
    if status_after == ref_cache.status_id(StatusEnum.CANCELLED):
        return True
    return is_projected(transfer) and status_after == transfer.status_id
