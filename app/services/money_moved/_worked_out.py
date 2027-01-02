"""The days of a transfer: when it was paid, and when its money moved on each account.

**It was paid on one day, whichever account asks** (step#6537): :attr:`SaidOfATransfer.paid_on`,
and never after the money had left the account it came from.

**The day it moved on an account** can be one nobody has said.  A transfer moves on two accounts
and often one of them has said nothing: savings whose statements are not imported, or a card
whose line has not come.  Such a side stores no day, and this works one out each time the money
is read (step#7250).

**The rule for it** (``docs/design/event_model.md`` 4.2, row 6):

* the other side's day, where its bank, a ticked balance or the owner gave one;
* else the day the transfer was paid;
* and never after the day of a balance that had the money: it had moved by then.  $200.00
  already in the $1,000.00 savings opened with on Oct 20, and Paid pressed on Oct 29, leaves
  checking on Oct 20; from Oct 29 checking would read $200.00 too much for nine days
  (step#7251's Decision).  A balance typed later says the same of its own account (step#7254):
  $300.00 ticked in checking's of Mar 14 had left it by then, though Mar 16 is typed as the day
  savings got it.  **Of the other account it says so only where that account has no bank line
  and no day of his**: a card's website drops as soon as he pays, and checking's bank can take
  the money days later (**ruling#6763**).  $200.00 in the card's $600.00 of Jan 2, whose line
  posts Jan 5, leaves checking on Jan 5;
* on a credit card, the payment's own date, never after either of those (**ruling#4906**,
  :class:`CardDate`): the other side's day says when the money left THAT account, and the card
  counts the payment from its own date;
* and never before the account opened, nor before the day of a balance the money is known not
  to have been in: $1,000.00 sent from checking on Oct 18 to savings opened on Oct 20 counts
  there from Oct 20, whether what it opened with had it already or not (step#7251).  A loan
  alone has no such floor: its books start where it was borrowed, and a payment by then is
  refused.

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
(:func:`days_of_legs`) and as a save would leave it (``transfer_service``).  It writes
nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import NamedTuple

from app.enums import SettledDayBasisEnum
from app.models.account import Account
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.rule_day import taken_on_its_due_date
from app.services.settle_day import SettleDay
from app.services.transfer_legs import TransferLeg, preload_side_records, side_legs
from app.services.typed_balances import (
    CashOpeningFact,
    StatementCoverage,
    coverage_by_account,
    required_openings,
)
from app.utils.bank_line_days import paid_day
from app.utils.kinds_of_day import MovedOn

from ._days import Days
from ._given import TypedFor, days_given, own_date_on_a_card, what_typed_for
from ._share import DayKnown, HappenedDay


class SaidPaid(NamedTuple):
    """What says when a transfer was paid: its owner's word, and the paying bank's.

    Attributes:
        own: The day somebody said he paid it, or ``None`` where only a bank line or a ticked
            balance says it was (:attr:`SaidOfATransfer.paid_on`).
        spent_on: The day the bank line of the account it left says the money was spent, or
            ``None`` while no line of that account shows it.
    """

    own: date | None
    spent_on: date | None = None


@dataclass(frozen=True)
class SaidOfATransfer:
    """What somebody said of when a transfer's money moved, before anything is worked out.

    Attributes:
        transfer: The transfer, its accounts loaded or loadable.
        paying: The day given for the account the money left, or ``None``.
        arriving: The day given for the account it reached, or ``None``.
        paid: What says when it was paid.
        paying_after_balance_id: The last balance typed for the account the money left that
            it is known not to have been out of, or ``None``.
        after_balance_id: The last one typed for the account it reached that it is known not
            to be in, or ``None``.
        found_in: The balances, of either account, that are known to have had it.
    """

    transfer: Transfer
    paying: SettleDay | None
    arriving: SettleDay | None
    paid: SaidPaid
    paying_after_balance_id: int | None
    after_balance_id: int | None
    found_in: frozenset[int] = frozenset()

    @classmethod
    def each_as_recorded(
        cls, transfers: Collection[Transfer],
    ) -> dict[int, SaidOfATransfer]:
        """Return what the two records of each of *transfers* say, by its id.

        The days their ticks give are asked for once for them all.

        Args:
            transfers: Transfers marked Paid, what moved for each loaded.
        """
        pairs = [side_legs(transfer) for transfer in transfers]
        given = days_given(leg.record for legs in pairs for leg in legs)
        return {
            legs[0].transfer.id: cls._as_recorded(legs, *days)
            for legs, days in zip(
                pairs, zip(given[::2], given[1::2], strict=True), strict=True,
            )
        }

    @classmethod
    def _as_recorded(
        cls, legs: tuple[TransferLeg, TransferLeg],
        paying: SettleDay | None, arriving: SettleDay | None,
    ) -> SaidOfATransfer:
        """Return what one transfer's records say, the day given for each already read."""
        transfer = legs[0].transfer
        return cls(
            transfer=transfer, paying=paying, arriving=arriving,
            paid=SaidPaid(transfer.event.occurred_on, legs[0].record.line_spent_on),
            paying_after_balance_id=legs[0].record.after_balance_id,
            after_balance_id=legs[1].record.after_balance_id,
            found_in=cls.balances_with(legs),
        )

    @staticmethod
    def balances_with(legs: Iterable[TransferLeg]) -> frozenset[int]:
        """Return the balances the records of *legs* say had the money.

        Args:
            legs: Sides of one transfer, each with its record or with none.
        """
        return frozenset(
            leg.record.in_balance_id for leg in legs
            if leg.record is not None and leg.record.in_balance_id is not None
        )

    @property
    def paid_on(self) -> date:
        """Return the day it was paid, which places it where neither side has a day.

        The earlier of the day somebody said and the day the bank line of the account it left
        says the money was spent (``bank_line_days.paid_day``, step#6537), else the day the
        other account's line or a ticked balance shows.  But a payment a card company takes by
        itself was taken on its due date, where that is earlier and nobody has said a day
        (**ruling#2889**).  Where nobody has, one of its sides has a day, which is what says
        that it was paid.
        """
        paid_on = paid_day(*self.paid)
        if self.paid.own is not None:
            return paid_on
        if paid_on is None:
            paid_on = (self.arriving if self.paying is None else self.paying).day
        due = self.transfer.due_date
        if due is None or due >= paid_on or not taken_on_its_due_date(self.transfer):
            return paid_on
        return due

    def given_on(self, leg: TransferLeg) -> SettleDay | None:
        """Return the day given for the account of *leg*, one of the transfer's, or ``None``."""
        return self.arriving if leg.is_income else self.paying

    @property
    def by_its_dates(self) -> SaidOfATransfer:
        """Return the same with no balance it came after: what its dates alone say of it.

        A balance that had the money is one of them: it had moved by that day.
        """
        return replace(self, paying_after_balance_id=None, after_balance_id=None)

    @property
    def sides(self) -> tuple[_SideOf, _SideOf]:
        """Return the side the money left, then the one it reached."""
        transfer = self.transfer
        return (
            _SideOf(
                transfer.from_account, self.paying, transfer.due_date,
                self.paying_after_balance_id,
            ),
            _SideOf(
                transfer.to_account, self.arriving, transfer.due_date,
                self.after_balance_id,
            ),
        )


class _SideOf(NamedTuple):
    """One side of a transfer, and what was said of its money on the account it is on.

    Attributes:
        account: The side's account.
        given: The day given for it, or ``None``.
        due: The day the transfer is due, or ``None``.
        after_balance_id: The last balance typed for the account that the money is known
            not to be in, or ``None``.
    """

    account: Account
    given: SettleDay | None
    due: date | None
    after_balance_id: int | None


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

    def keeps(self, left_on: date, said: SaidOfATransfer) -> date:
        """Return the day the card counts the payment from.

        Its own date, and never after the day the money had left the other account
        by.  Its own date says nothing where the payment came after a balance that
        closed that date: it is then the day the money left.

        **Nor after a balance typed since for the day he pressed Paid or later**.  The
        card's website drops as soon as he pays (ruling#6700), so that balance has the
        payment, however late the other bank takes the money: $300.00 not in the $800.00
        typed for Jan 17, Paid pressed Jan 18, $500.00 typed for Jan 19, and checking's bank
        shows it Jan 21.  Counted from Jan 21 it would come off the $500.00 a second time.

        Args:
            left_on: The day the money had left the other account by.
            said: What is said of the payment, for the day it was paid.

        Returns:
            The day.
        """
        if self.own is not None and (
            self.after is None
            or self.own > self.after
            or (self.held_on is not None and said.paid_on <= self.held_on < left_on)
        ):
            return min(self.own, left_on)
        return left_on


def worked_out_day(
    said: SaidOfATransfer, other: SettleDay | None, card: CardDate | None,
    moved_by: date | None,
) -> date:
    """Return the day of a side nobody has said a day for, whatever balance it came after.

    A day the owner TYPED for the other side is taken itself on a card too, the real day of
    a payment sent late or early (ruling#2889, "a later real day goes under 'Money moved
    on'").

    Args:
        said: What is said of the transfer.
        other: The other side's own day, or ``None`` when it has none either.
        card: The date this side's card keeps the payment on, or ``None`` off a card.
        moved_by: The day the money is known to have moved by on this side, or ``None``
            (:meth:`WorkingOut.moved_by`).
    """
    left_on = said.paid_on if other is None else other.day
    if moved_by is not None:
        left_on = min(left_on, moved_by)
    typed = other is not None and other.basis is SettledDayBasisEnum.ENTERED
    return left_on if card is None or typed else card.keeps(left_on, said)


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
class WorkingOut:
    """Says the day each side of some transfers moved, their accounts read once for them all.

    Made by :meth:`over` for the transfers it is to be asked of.  A save asks it twice of one
    transfer, before and after it knows which of a card's balances the payment came after
    (``transfer_service._status``), and reads the card once.

    Attributes:
        _openings: ``{account id: what its books opened with}``, of each account but a loan,
            whose books start where it was borrowed and not at its opening's record.
        _balances: ``{account id: the balances typed for it, and which holds what}``, of each
            card and each account a side names a balance of.
        _had_by: ``{balance id: the account and the day it was typed for}``, of each known
            to have had the money of a transfer with a side to work out.
    """

    _openings: Mapping[int, CashOpeningFact]
    _balances: dict[int, StatementCoverage]
    _had_by: Mapping[int, TypedFor]

    @classmethod
    def over(cls, said: Collection[SaidOfATransfer]) -> WorkingOut:
        """Read what the sides among *said* with no day are dated against.

        Their accounts' openings, the typed balances of a card and the days of the balances
        that had their money, each in one statement, and none where no such side needs it.

        Args:
            said: What is said of each transfer, each balance it names among it.
        """
        # Off the RELATIONSHIPS: an account changed earlier in a save is on the relationship
        # alone until a flush.
        silent = [side for one in said for side in one.sides if side.given is None]
        # A side with no day is dated by the balances of the OTHER account too, where one had
        # the money: what it opened with among them.
        found = [one for one in said if one.found_in and None in (one.paying, one.arriving)]
        dated_against = silent + [side for one in found for side in one.sides]
        opened = {
            side.account.id for side in dated_against
            if not side.account.account_type.has_amortization
        }
        dated_by = {
            side.account.id for side in silent
            if is_revolving(side.account) or side.after_balance_id is not None
        }
        return cls(
            _openings=required_openings(opened) if opened else {},
            _balances=coverage_by_account(dated_by) if dated_by else {},
            _had_by=what_typed_for({
                balance_id for one in found for balance_id in one.found_in
            }),
        )

    def days_of(self, said: SaidOfATransfer) -> PairMoved:
        """Return the day the money moved on each side of one of those transfers.

        A side somebody gave a day keeps it, known as they knew it.  One nobody did is
        worked out, and says so by naming no way it is known.

        Args:
            said: What is said of it.
        """
        paying, arriving = said.sides
        left_by, reached_by = self.moved_by(said)
        return PairMoved(
            paying=self._day_of(said, paying, said.arriving, left_by),
            arriving=self._day_of(said, arriving, said.paying, reached_by),
        )

    def moved_by(self, said: SaidOfATransfer) -> tuple[date | None, date | None]:
        """Return the day the money of one of those transfers had moved by, on each side.

        That of the first balance that had it, of those that say so of the side: one either
        account opened with, by the day its books open, which need not be the day it was typed
        for; one typed later for the side's own account; and one typed later for the other, only
        where neither a bank line nor the owner dates that account (**ruling#6763**, the module
        docstring).

        Args:
            said: What is said of it.

        Returns:
            For the side the money left, then the one it reached.  ``None`` where no balance
            says, and for both where each has a day of its own: there is none to bound.
        """
        if None not in (said.paying, said.arriving):
            return None, None
        opened = {
            opening.balance_id: opening.opened_on for side in said.sides
            if (opening := self._openings.get(side.account.id)) is not None
        }
        paying, arriving = (
            min((
                opened.get(balance_id, self._had_by[balance_id].day)
                for balance_id in said.found_in
                if balance_id in opened or other is None or other.balance_id is not None
                or self._had_by[balance_id].account_id == side.account.id
            ), default=None)
            for side, other in zip(said.sides, (said.arriving, said.paying), strict=True)
        )
        return paying, arriving

    def _day_of(
        self, said: SaidOfATransfer, side: _SideOf, other: SettleDay | None,
        moved_by: date | None,
    ) -> MovedOn:
        """Return one side's day: its own, else worked out.

        Never before its account was opened, nor before the balance it is known not to be in,
        whichever day the other account shows and whoever said it: by the close of that day the
        money was not there.
        """
        if side.given is not None:
            return MovedOn(side.given.day, side.given.basis)
        day = worked_out_day(said, other, self._card_date(side), moved_by)
        opening = self._openings.get(side.account.id)
        if opening is not None:
            day = max(day, opening.opened_on)
        if side.after_balance_id is not None:
            day = max(day, self._day_typed_for(side, side.after_balance_id))
        return MovedOn(day, None)

    def _card_date(self, side: _SideOf) -> CardDate | None:
        """Return the date the account of *side* keeps the money on, or ``None`` off a card."""
        if not is_revolving(side.account):
            return None
        own = own_date_on_a_card(side.due, self._openings[side.account.id].opened_on)
        if side.after_balance_id is None:
            return CardDate(own=own, after=None)
        # The rule the card's balances read for the payment.  One with no date is held by
        # none.
        holder = None if own is None else (
            self._balances[side.account.id].planned_anchor_holding(
                own, side.after_balance_id,
            )
        )
        return CardDate(
            own=own,
            after=self._day_typed_for(side, side.after_balance_id),
            held_on=None if holder is None else self._day_typed_for(side, holder),
        )

    def _day_typed_for(self, side: _SideOf, balance_id: int) -> date:
        """Return the day a balance of the account of *side* was typed for."""
        return self._balances[side.account.id].day_of(balance_id).civil


def days_of_legs(legs: Iterable[TransferLeg]) -> dict[tuple[int, int], Days]:
    """Return the two days of each of *legs*: when the bank took its money, and when it was paid.

    **Both legs of a transfer were paid on one day** (step#6537): :attr:`SaidOfATransfer
    .paid_on`, and never after the day the money had left the account it came from, which a
    balance typed for it or the other account's line can put before the day Paid was pressed.

    What the other side says is on the transfer's other record, so both are loaded: in one
    statement for them all, and in none where none is missing.  A day is worked out only for a
    leg that has none of its own, and for the account the money left.

    Args:
        legs: Sides of transfers marked Paid.

    Returns:
        ``{side's key (TransferLeg.cell_key): its days}``.
    """
    legs = list(legs)
    transfers = {leg.transfer.id: leg.transfer for leg in legs}
    preload_side_records(transfers.values())
    said = SaidOfATransfer.each_as_recorded(transfers.values())
    silent = {
        transfer_id: said[transfer_id] for transfer_id in (
            leg.transfer.id for leg in legs
            if None in (said[leg.transfer.id].paying, said[leg.transfer.id].given_on(leg))
        )
    }
    working_out = WorkingOut.over(silent.values())
    worked_out = {
        transfer_id: working_out.days_of(one) for transfer_id, one in silent.items()
    }
    return {
        leg.cell_key: _days_of(
            leg, said[leg.transfer.id], worked_out.get(leg.transfer.id),
        )
        for leg in legs
    }


def _days_of(
    leg: TransferLeg, said: SaidOfATransfer, worked_out: PairMoved | None,
) -> Days:
    """Return the two days of one leg.

    Args:
        leg: The leg.
        said: What is said of its transfer.
        worked_out: The day its money moved on each account, or ``None`` where *leg*'s
            account and the one it left were each given theirs.
    """
    if worked_out is None:
        given = said.given_on(leg)
        bank_day, left_on = MovedOn(given.day, given.basis), said.paying.day
    else:
        bank_day = worked_out.arriving if leg.is_income else worked_out.paying
        left_on = worked_out.paying.civil
    paid_on = min(said.paid_on, left_on)
    return Days(bank_day, HappenedDay(
        paid_on, DayKnown.OWN if paid_on == said.paid.own else DayKnown.BY_THE_BANK,
    ))
