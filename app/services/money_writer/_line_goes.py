"""What a record is left saying once the bank line matched to it goes.

A match writes no amount and no day over what was put down for a record (step#7252), so most
records say that again, and nothing is written.  **What the match recorded itself is stored as
the bank's word**, and undoing it takes that word back (step#7253):

* **a thing the match made that he has made his own stays**, with the amount its page showed
  and the day its account counted it from.  They are written once as his (:class:`AsShown`),
  since no bank line says them;
* **a transfer that stays paid on somebody else's word** keeps no day of this bank's: the side is
  worked out from the other one, as any side nobody gave a day is (:func:`end_the_banks_day`),
  or from the balance he said had it (:func:`_paid_by_its_balance`).

Everything else the match recorded is taken off the books by the undo itself.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services.cash_ledger import account_opening_fact, books_hold, coverage_for
from app.services.money_moved import share_of
from app.services.settle_day import SettleDay, recorded_bought_day, recorded_settle_day

from ._bank_day import owner_denies, write_day
from ._event import Figure, state_figure
from ._records import raise_plans_version, transfer_of


@dataclass(frozen=True)
class AsShown:
    """One matched record as the pages show it, taken while its line still says so.

    Attributes:
        record: The record.
        amount: How much moved.
        bought_on: The day a purchase was made, ``None`` for a payment.
        posted_on: The day the bank took it.
        had_by: A balance typed for a card before that day that only the card's line says had
            the payment (:func:`_had_by`), or ``None``.
    """

    record: TransactionEntry
    amount: Decimal
    bought_on: date | None
    posted_on: date
    had_by: int | None

    @classmethod
    def of(cls, record: TransactionEntry) -> "AsShown":
        """Return what the pages show of *record*, a bank line matched to it.

        Args:
            record: The record.
        """
        transfer = transfer_of(record)
        return cls(
            record=record,
            amount=record.moved if transfer is None else transfer.settled_figure,
            bought_on=None if record.covers_settlement else recorded_bought_day(record),
            posted_on=recorded_settle_day(record).day,
            had_by=_had_by(record),
        )

    def write_as_his(self) -> None:
        """Store what was shown as the owner's own word, its line gone.

        **A tick of his own answers before the day**: $500.00 he said was already in the
        balance savings opened with on Oct 20 cannot have left checking on Oct 22, the day the
        line said, so the side is left with no day and worked out.  The day a line posted
        denies no tick (:func:`~._bank_day.owner_denies`), and typed it would.

        Does not flush.
        """
        figure = Figure(self.amount, MovementFigureSourceEnum.TYPED)
        transfer = transfer_of(self.record)
        if transfer is None:
            self.record.amount = figure.amount
            self.record.figure_source_id = ref_cache.movement_figure_source_id(figure.source)
            if self.bought_on is not None:
                self.record.purchased_on = self.bought_on
            write_day(self.record, SettleDay(self.posted_on, SettledDayBasisEnum.ENTERED))
        else:
            state_figure(transfer, figure)
            self._date_as_his(transfer)
        raise_plans_version(self.record)

    def _date_as_his(self, transfer: Transfer) -> None:
        """Give *transfer*'s side the day its account counted it from, as the owner's word.

        The day the line posted, or that of a balance typed before it that had the money:
        $200.00 sent to a card Jan 5 and posted Jan 8 was off the $600.00 typed for Jan 6.
        Dated Jan 8 with no line to say it was sent before, it would come off that $600.00
        again, and the card would owe $400.00.

        **On the day the card opened its books can hold no payment**, so one in the balance it
        opened with is said to be in that balance, as his own answer to that question is kept.

        Args:
            transfer: The transfer.
        """
        day = self.posted_on
        if self.had_by is not None:
            day = _typed_for(self.had_by)
            if not books_hold(account_opening_fact(self.record.account_id).opened_on, day):
                self.record.reconciled_by_id = self.had_by
                day = None
        if day is None or _his_tick_denies(transfer, self.record, day):
            _clear_day(self.record)
            _paid_by_its_balance(transfer)
        else:
            write_day(self.record, SettleDay(day, SettledDayBasisEnum.ENTERED))


def _had_by(record: TransactionEntry) -> int | None:
    """Return the balance that had a payment into a card only because its line says so.

    A card's line says two days of a payment: when it was sent, and when it posted
    (step#6768).  A balance typed between them had it by the first, which goes with the line.

    ``None`` where the books had said that balance had not got it before the line was
    matched, by his answer or by the payment's days: they say so again once it goes
    (``transfer_service._card_dates``, which writes that down as the line is matched).

    Args:
        record: A matched record, its line still matched.
    """
    side = share_of(record).side
    if side.sent_on is None:
        return None
    coverage = coverage_for(record.account_id)
    had_by = coverage.anchor_holding(side)
    if had_by is None:
        return None
    day = coverage.day_of(had_by).civil
    if day >= side.bank_day.civil or (
        coverage.planned_anchor_holding(day, side.after_balance_id) != had_by
    ):
        return None
    return had_by


def _typed_for(balance_id: int) -> date:
    """Return the day a balance was typed for."""
    return db.session.get_one(AccountAnchorHistory, balance_id).observed_on


def _his_tick_denies(transfer: Transfer, side: TransactionEntry, day: date) -> bool:
    """Return whether *day*, typed for *side*, would deny a balance he ticked *transfer* in.

    As a day typed in its popup would (``_bank_day._end_the_ticks_it_denies``): the other
    side's tick too, but for one in the balance its account was opened with.

    Args:
        transfer: The transfer.
        side: The side whose day it would be.
        day: The day.
    """
    return any(
        owner_denies(one.reconciled_by_id, day)
        and (
            one is side
            or one.reconciled_by_id != account_opening_fact(one.account_id).balance_id
        )
        for one in _sides(transfer)
    )


def _sides(transfer: Transfer) -> list[TransactionEntry]:
    """Return *transfer*'s records, the paying side's first."""
    return [*transfer.expense_movements, *transfer.income_movements]


def _clear_day(side: TransactionEntry) -> None:
    """Leave *side* with no day of its own, and what is said of a typed balance as it is."""
    side.settled_on = None
    side.settled_day_basis_id = None


def _paid_by_its_balance(transfer: Transfer) -> None:
    """Date *transfer* by the balance he said had it, where that is all that says it moved.

    With no day on either side, both are worked out from the day it was paid, which the paying
    side keeps (``money_moved._worked_out``).  The match gave it the line's.  $200.00 he said was
    in the $600.00 typed for a card for Jan 6, checking's line of Jan 7: with the line gone it had
    left checking by Jan 6, and not on Jan 7, which only the line said.

    One no balance has is left alone: the undo takes its payment off the books next.

    Args:
        transfer: The transfer, the bank's day ended on the side a match gave it to.
    """
    sides = _sides(transfer)
    had_it = [side.reconciled_by_id for side in sides if side.reconciled_by_id is not None]
    if not had_it or any(
        side.settled_on is not None or side.line_day is not None for side in sides
    ):
        return
    paying = sides[0]
    paying.purchased_on = min(_typed_for(balance_id) for balance_id in had_it)


def end_the_banks_day(freed: Iterable[TransactionEntry]) -> None:
    """End what the match stored as the bank's word on each side of a transfer among *freed*.

    **The mark that only a match said it moved passes to the line that still shows it.**  A
    transfer the match on checking recorded, and a later one on savings shows too, is paid by
    savings' line alone once checking's is undone; undone in its turn, that one leaves it
    unpaid.  So savings' side is given its own line's day, stored as the bank's.  A day he
    gave that side is his word and stands.

    **With no line left, the amount is his too**: he ticked it, or gave its other side a day,
    with that amount shown.

    Does not flush.

    Args:
        freed: The records whose lines have gone, but for those written as his.
    """
    for side in freed:
        transfer = transfer_of(side)
        if transfer is None or (
            side.settled_day_basis_id
            != ref_cache.settled_day_basis_id(SettledDayBasisEnum.OBSERVED)
        ):
            continue
        _clear_day(side)
        (other,) = [one for one in _sides(transfer) if one is not side]
        if other.line_day is None:
            state_figure(
                transfer, Figure(transfer.settled_figure, MovementFigureSourceEnum.TYPED),
            )
            _paid_by_its_balance(transfer)
        elif other.settled_on is None:
            write_day(other, SettleDay(other.line_day, SettledDayBasisEnum.OBSERVED))
        raise_plans_version(side)
