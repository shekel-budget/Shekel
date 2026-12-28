"""The day money moved on a side of a transfer that nobody has said a day for.

A transfer moves on two accounts and often one of them has said nothing: savings whose
statements are not imported, or a card whose line has not come.  Such a side stores no day,
and this works one out each time the money is read (step#7250).

**The rule** (``docs/design/event_model.md`` 4.2, row 6):

* the other side's day, where its bank, a ticked balance or the owner gave one;
* else the day the transfer was paid, which the paying side's record keeps
  (:attr:`~app.models.transaction_entry.TransactionEntry.purchased_on`);
* on a credit card, the payment's own date, never after either of those (**ruling#4906**,
  :class:`CardDate`): the other side's day says when the money left THAT account, and the card
  counts the payment from its own date.

**What it cost while the answer was stored** (finding#6793).  A card owes $800.00, typed for
Jan 17, and its Jan 16 payment of $300.00 is not in it.  Paid is pressed on Jan 20, and then
$500.00 is typed for Jan 19, which has the payment.  The card's side kept the day worked out
before that balance was typed, and the payment's popup worked it out again and said the
$500.00 had it: the card read $200.00, or $500.00 once the popup was saved untouched.

**The days cannot say which of the two is right**: the card's website could as well have
shown $800.00 on Jan 19, and the $300.00 then comes off it.  So the balance's save asks
(``transfer_service._typed_balance``, ruling#7331), and until he has said, the payment is in no
balance typed for a day before he pressed Paid.

:class:`WorkingOut` is the one place, for a transfer as it is recorded
(:func:`days_nobody_said`) and as a save would leave it (``transfer_service``).  It writes
nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from typing import NamedTuple

from app.enums import SettledDayBasisEnum
from app.models.account import Account
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.settle_day import SettleDay, recorded_settle_day
from app.services.transfer_legs import TransferLeg, preload_side_records, side_legs
from app.services.typed_balances import (
    StatementCoverage,
    coverage_by_account,
    required_openings,
)
from app.utils.books_boundary import books_hold
from app.utils.kinds_of_day import MovedOn


@dataclass(frozen=True)
class SaidOfATransfer:
    """What somebody said of when a transfer's money moved, before anything is worked out.

    Attributes:
        transfer: The transfer, its accounts loaded or loadable.
        paying: The day given for the account the money left, or ``None``.
        arriving: The day given for the account it reached, or ``None``.
        paid_on: The day it was paid, which places it where neither side has a day.
        after_balance_id: The last balance typed for the card it pays that it is known not to
            be in, or ``None``.
    """

    transfer: Transfer
    paying: SettleDay | None
    arriving: SettleDay | None
    paid_on: date
    after_balance_id: int | None

    @classmethod
    def as_recorded(cls, transfer: Transfer) -> SaidOfATransfer:
        """Return what *transfer*'s two records say, both held or loadable.

        Args:
            transfer: A transfer marked Paid, its payment recorded on both sides.
        """
        paying, arriving = side_legs(transfer)
        return cls(
            transfer=transfer,
            paying=recorded_settle_day(paying.record),
            arriving=recorded_settle_day(arriving.record),
            paid_on=paying.record.purchased_on,
            after_balance_id=transfer.after_balance_id,
        )


@dataclass(frozen=True)
class CardDate:
    """The date a credit card keeps a payment on (**ruling#4906**).

    Attributes:
        own: The payment's own date, one the card's books can hold, or ``None``
            where it has none (:func:`own_date_on_a_card`).
        after: The day of the last balance typed for the card that the payment is
            known not to be in, or ``None``.
        held_on: The day of the first balance typed since that one whose day is the
            payment's own date or later, or ``None`` where none is.
    """

    own: date | None
    after: date | None
    held_on: date | None = None

    def keeps(self, left_on: date, paid_on: date) -> date:
        """Return the day the card counts the payment from.

        Its own date, and never after the day the money had left the other account
        by.  Its own date says nothing where the payment came after a balance that
        closed that date: it is then the day the money left.  Never before that
        balance's day, whichever day the other account shows.

        **Nor after a balance typed since for the day he pressed Paid or later**.  The
        card's website drops as soon as he pays (ruling#6700), so that balance has the
        payment, however late the other bank takes the money: $300.00 not in the $800.00
        typed for Jan 17, Paid pressed Jan 18, $500.00 typed for Jan 19, and checking's bank
        shows it Jan 21.  Counted from Jan 21 it would come off the $500.00 a second time.

        Args:
            left_on: The day the money had left the other account by.
            paid_on: The day Paid was pressed.

        Returns:
            The day.
        """
        day = left_on
        if self.own is not None and (
            self.after is None
            or self.own > self.after
            or (self.held_on is not None and paid_on <= self.held_on < left_on)
        ):
            day = min(self.own, left_on)
        return day if self.after is None else max(day, self.after)


def own_date_on_a_card(due: date | None, opened_on: date) -> date | None:
    """Return the date a card keeps a payment due on *due* on, or ``None`` for none.

    ``None`` for a payment with no date, and for one dated by the card's books' opening,
    on which no money can be recorded: its side then takes the other side's day, as on every
    other account.  That moves the day and no figure: until it is marked paid a payment is
    inside no balance of the card's, its opening among them (step#6528), so it comes off
    the card once either way.  The card's own list offers a payment by this date too
    (``balance_at.tick_day_on_a_card``).

    Args:
        due: The day the payment is due, or ``None``.
        opened_on: The day the card's books opened.
    """
    return due if due is not None and books_hold(opened_on, due) else None


def worked_out_day(
    other: SettleDay | None, paid_on: date, card: CardDate | None,
) -> date:
    """Return the day of a side nobody has said a day for: the module docstring's rule.

    A day the owner TYPED for the other side is taken itself on a card too, the real day of
    a payment sent late or early (ruling#2889, "a later real day goes under 'Money moved
    on'").

    Args:
        other: The other side's own day, or ``None`` when it has none either.
        paid_on: The day the transfer was paid.
        card: The date this side's card keeps the payment on, or ``None`` off a card.
    """
    left_on = paid_on if other is None else other.day
    typed = other is not None and other.basis is SettledDayBasisEnum.ENTERED
    return left_on if card is None or typed else card.keeps(left_on, paid_on)


class PairMoved(NamedTuple):
    """The day the money moved on each side of a transfer.

    Nothing orders the two against each other: a bank can take money before the other
    account shows it.

    Attributes:
        paying: On the account it left.
        arriving: On the account it reached.
    """

    paying: MovedOn
    arriving: MovedOn


@dataclass(frozen=True)
class _Card:
    """What a card's payment is dated against.

    Attributes:
        opened_on: The day its books opened.
        balances: The balances typed for it, and which holds what.
    """

    opened_on: date
    balances: StatementCoverage


@dataclass(frozen=True)
class WorkingOut:
    """Says the day each side of some transfers moved, their cards read once for them all.

    Made by :meth:`over` for the transfers it is to be asked of.  A save asks it twice of one
    transfer, before and after it knows which of the card's balances the payment came after
    (``transfer_service._status``), and reads the card once.
    """

    _cards: dict[int, _Card]

    @classmethod
    def over(cls, said: Collection[SaidOfATransfer]) -> WorkingOut:
        """Read what the cards among *said* are dated against.

        Their openings in one statement and their typed balances in another, and neither
        where no side without a day is on a card.

        Args:
            said: What is said of each transfer.
        """
        # Off the RELATIONSHIPS: an account changed earlier in a save is on the relationship
        # alone until a flush.
        ids = {
            account.id
            for one in said
            for own, account in (
                (one.paying, one.transfer.from_account),
                (one.arriving, one.transfer.to_account),
            )
            if own is None and is_revolving(account)
        }
        if not ids:
            return cls({})
        openings, balances = required_openings(ids), coverage_by_account(ids)
        return cls({
            account_id: _Card(openings[account_id].opened_on, balances[account_id])
            for account_id in ids
        })

    def days_of(self, said: SaidOfATransfer) -> PairMoved:
        """Return the day the money moved on each side of one of those transfers.

        A side somebody gave a day keeps it, known as they knew it.  One nobody did is
        worked out, and says so by naming no way it is known.

        Args:
            said: What is said of it.
        """
        transfer = said.transfer
        # A card takes payments.  One that sends money has no balance said to leave it out.
        return PairMoved(
            paying=self._day_of(said.paying, said.arriving, said.paid_on, _OnACard(
                transfer.from_account, transfer.due_date, None,
            )),
            arriving=self._day_of(said.arriving, said.paying, said.paid_on, _OnACard(
                transfer.to_account, transfer.due_date, said.after_balance_id,
            )),
        )

    def _day_of(
        self, own: SettleDay | None, other: SettleDay | None, paid_on: date,
        where: _OnACard,
    ) -> MovedOn:
        """Return one side's day: its own, else worked out."""
        if own is not None:
            return MovedOn(own.day, own.basis)
        return MovedOn(worked_out_day(other, paid_on, self._card_date(where)), None)

    def _card_date(self, where: _OnACard) -> CardDate | None:
        """Return the date the account in *where* keeps the money on, or ``None`` off a card."""
        card = self._cards.get(where.account.id)
        if card is None:
            return None
        own = own_date_on_a_card(where.due, card.opened_on)
        if where.after_balance_id is None:
            return CardDate(own=own, after=None)
        # The rule the card's balances read for the payment.  One with no date is held by
        # none.
        holder = None if own is None else (
            card.balances.planned_anchor_holding(own, where.after_balance_id)
        )
        return CardDate(
            own=own,
            after=card.balances.day_of(where.after_balance_id).civil,
            held_on=None if holder is None else card.balances.day_of(holder).civil,
        )


class _OnACard(NamedTuple):
    """One side of a transfer, as the card it may be on reads it.

    Attributes:
        account: The side's account.
        due: The day the payment is due, or ``None``.
        after_balance_id: The last balance typed for the account that it is not in.
    """

    account: Account
    due: date | None
    after_balance_id: int | None


def days_nobody_said(legs: Iterable[TransferLeg]) -> dict[tuple[int, int], MovedOn]:
    """Return the day of each side among *legs* that has none of its own.

    What the other side says, and the day it was paid, are on the transfer's other record
    too, so both are loaded: in one statement for them all, and in none where none is
    missing.

    Args:
        legs: Sides of transfers marked Paid, none with a day of its own.

    Returns:
        ``{side's key (TransferLeg.cell_key): its day}``.
    """
    legs = list(legs)
    transfers = {leg.transfer.id: leg.transfer for leg in legs}
    if not transfers:
        return {}
    preload_side_records(transfers.values())
    said = {
        transfer_id: SaidOfATransfer.as_recorded(transfer)
        for transfer_id, transfer in transfers.items()
    }
    working_out = WorkingOut.over(said.values())
    days = {
        transfer_id: working_out.days_of(one) for transfer_id, one in said.items()
    }
    return {
        leg.cell_key: (
            days[leg.transfer.id].arriving if leg.is_income
            else days[leg.transfer.id].paying
        )
        for leg in legs
    }
