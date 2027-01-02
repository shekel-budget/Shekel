"""What a record is left saying once the bank line matched to it goes.

A match writes no amount and no day over what was put down for a record (step#7252), so most
records say that again, and nothing is written.  **What only the line said is said by nobody once
it goes** (step#7253, step#7254):

* **a thing the match made that he has made his own stays**, with the amount its page showed
  and the day its account counted it from.  They are written once as his (:class:`AsShown`),
  since no bank line says them.  The day he typed for when he paid it is his already, and
  stands (step#6537);
* **a transfer that stays paid on somebody else's word** keeps the amount its pages showed
  (:func:`say_how_much`), and has its day worked out from what he said of it, as any side nobody
  gave a day is.

Everything else the match recorded is taken off the books by the undo itself, and keeps the day
its line gave until then (:func:`~._bank_line.release`).
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.financial_event import EventSide
from app.models.statement_match import StatementMatch
from app.services.cash_ledger import account_opening_fact, books_hold, coverage_for
from app.services.money_moved import share_of
from app.services.settle_day import SettleDay

from ._balance_link import keep_a_day
from ._bank_day import owner_denies, write_day
from ._records import is_purchase, raise_versions, share_on, transfer_of


@dataclass(frozen=True)
class AsShown:
    """One matched record as the pages show it, taken while its line still says so.

    Attributes:
        side: The record.
        amount: How much moved.
        bought_on: The day a purchase was made, ``None`` for a payment.
        posted_on: The day the bank took it.
        had_by: A balance typed for a card before that day that only the card's line says had
            the payment (:func:`_had_by`), or ``None``.
    """

    side: EventSide
    amount: Decimal
    bought_on: date | None
    posted_on: date
    had_by: int | None

    @classmethod
    def of(cls, side: EventSide) -> "AsShown":
        """Return what the pages show of *side*, a bank line matched to it.

        Args:
            side: The record.
        """
        shown = share_of(side)
        return cls(
            side=side,
            amount=share_on(side).moved,
            bought_on=shown.happened.day if is_purchase(side) else None,
            posted_on=shown.side.bank_day.civil,
            had_by=_had_by(side),
        )

    def write_as_his(self) -> None:
        """Store what was shown as the owner's own word, its line gone.

        **A tick of his on this account answers before the day**: $500.00 he said was already
        in the balance savings opened with on Oct 20 cannot have reached it on Oct 22, the day
        the line said, so the side is left with no day and worked out.  The day a line posted
        denies no tick (:func:`~._bank_day.owner_denies`), and typed it would.

        **A day he typed for when he paid it stands**, for both its days, as it does where the
        match made nothing: the line's own goes with the line (step#6537).

        Does not flush.
        """
        share = share_on(self.side)
        share.amount, share.amount_from_match_id = self.amount, None
        if self.bought_on is not None:
            self.side.event.occurred_on = self.bought_on
            write_day(self.side, SettleDay(self.posted_on, SettledDayBasisEnum.ENTERED))
        elif self.side.stated_bank_day is None:
            self._date_as_paid()
        raise_versions(self.side)

    def _date_as_paid(self) -> None:
        """Give a payment nobody dated the day its account counted it from, as his word."""
        if transfer_of(self.side) is None:
            write_day(self.side, SettleDay(self.posted_on, SettledDayBasisEnum.ENTERED))
        else:
            self._date_as_his()

    def _date_as_his(self) -> None:
        """Give a transfer's side the day its account counted it from, as the owner's word.

        The day the line posted, or that of a balance typed before it that had the money:
        $200.00 sent to a card Jan 5 and posted Jan 8 was off the $600.00 typed for Jan 6.
        Dated Jan 8 with no line to say it was sent before, it would come off that $600.00
        again, and the card would owe $400.00.

        **On the day the card opened its books can hold no payment**, so one in the balance it
        opened with is said to be in that balance, as his own answer to that question is kept.
        """
        day = self.posted_on
        if self.had_by is not None:
            day = _typed_for(self.had_by)
            if not books_hold(account_opening_fact(self.side.account_id).opened_on, day):
                self.side.in_balance_id = self.had_by
                day = None
        if day is None or owner_denies(self.side.in_balance_id, day):
            self.side.stated_bank_day = None
            keep_a_day(self.side, day)
        else:
            write_day(self.side, SettleDay(day, SettledDayBasisEnum.ENTERED))


def _had_by(side: EventSide) -> int | None:
    """Return the balance that had a payment into a card only because its line says so.

    A card's line says two days of a payment: when it was sent, and when it posted
    (step#6768).  A balance typed between them had it by the first, which goes with the line.

    ``None`` where the books had said that balance had not got it before the line was
    matched, by his answer or by the payment's days: they say so again once it goes
    (``transfer_service._card_dates``, which writes that down as the line is matched).

    Args:
        side: A matched record, its line still matched.
    """
    read = share_of(side).side
    if read.sent_on is None:
        return None
    coverage = coverage_for(side.account_id)
    had_by = coverage.anchor_holding(read)
    if had_by is None:
        return None
    day = coverage.day_of(had_by).civil
    if day >= read.bank_day.civil or (
        coverage.planned_anchor_holding(day, read.after_balance_id) != had_by
    ):
        return None
    return had_by


def _typed_for(balance_id: int) -> date:
    """Return the day a balance was typed for."""
    return db.session.get_one(AccountAnchorHistory, balance_id).observed_on


def say_how_much(side: EventSide, ending: Collection[int]) -> None:
    """Have *side*'s share say how much moved without the line that is about to go.

    Where only that line said: the transfer's other line, which gives its rest to the same share
    (``ck_financial_event_shares_one_amount`` holds one of the two), else the amount its pages
    show.  $300.00 a match on checking recorded, and one on savings shows too, is $300.00 by
    savings' line alone once checking's is undone.

    Args:
        side: A record whose line is about to go, its match still standing.
        ending: The matches about to end.
    """
    share = share_on(side)
    if share.amount_from_match_id not in ending:
        return
    for other in side.event.sides:
        if other.match_id is None or other.match_id in ending:
            continue
        if db.session.get_one(StatementMatch, other.match_id).rest_share_id == share.id:
            share.amount_from_match_id = other.match_id
            return
    share.amount, share.amount_from_match_id = share.moved, None
