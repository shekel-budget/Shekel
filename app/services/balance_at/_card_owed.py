"""Balance-at-T seam -- what a card owes at the end of a day, as its payments and closes read it.

Plan step ``credit_card:CC-6``, ruling **R-CC22**.  The rule prices a worked-out
payment off what the card owes on a day (:mod:`._card_payment`'s A and B), read
off the card's running total WITHOUT its worked-out rows: each row already priced
is laid on top, the payment's own recorded money is taken back out, and money dated
by the day and not yet held is taken off.  :class:`_CardOwed` is those readings,
the last day the balance was stated, which says which day B is read on for
everything on the card, and what is left of a statement, which the rule and the
interest a cycle is charged (:mod:`._card_interest`) both read.
Which day each amount reads, and why, is :mod:`._card_payment`'s module docstring.

**The interest worked out for each cycle that has closed is laid on top too**
(step#1247, :class:`InterestCharge`), from its closing day to the day a balance is
typed: from then on the card owes the figure typed, which holds it.  The running
total and what each balance typed moved it by are measured with no charge in them,
so a charge joins what is owed without either being worked out again, and the walk
that prices a card's payments and closes in date order
(:mod:`._card_walk`) can read a day before any later close is priced.  A day's
reading sees no charge dated after it, so what the walk read of a day is what every
later reader reads of it.

**A recorded interest charge takes the worked-out one's place and its day**
(step#1247, :attr:`~._card_charges.CardCharge.interest_for`): it is owed from the close it
is for, though its bank dated it after, so the statement that closed holds it and the
payment of that statement pays it.  The running total has it from its own day, as any
movement.  $800.00 missed and $19.94 dated Feb 6 for the Feb 5 close: that statement is
$819.94, and so is the card from Feb 6.

**Asked about a statement, a balance typed since is measured against books holding the
charges through that statement's own close, and none worked out here for a later one**
(:meth:`_CardOwed.moved`, step#1247's Decision).  A later charge worked out here can rest
on whether that statement was paid, so it cannot also be what says so.  $800.00 bought
Jan 3, closed Jan 5 and missed, $19.94 charged Feb 5 and $800.00 typed Feb 10: of
January's statement nothing has gone, and of February's $819.94 the $19.94 has.  **A
recorded charge is in the books whichever close it is for**: it is the bank's word and
rests on no answer of this app's, so with that $19.94 recorded, the same $800.00 typed
says $19.94 of January's went.

**What it would owe with no interest is the same card with each charge left off**
(task#6726, :attr:`_CardOwed.without`), from the day it is owed to the day a balance is
typed.  The figures typed, and what they moved the card by, stay as they are: what the
card's payments ask without it is asked of the books as they stand
(:mod:`._raised_payments`).

**A module of its own since task#6595**, a pure move: :mod:`._card_payment` stood
at 995 lines against the 1,000-line ceiling.  The dependency runs one way:
:mod:`._card_payment` imports this, and this imports nothing of it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.enums import ItemlessMoneyEnum
from app.services.cash_ledger import CashLedgerWalk
from app.services.liability_sign import owed
from app.services.unpaid_item import ItemKey
from app.utils.money import ZERO

from ._assertions import CardLine, CashAnchorCorrection, day_held
from ._card_charges import CardCharge
from ._card_credits import _counted_after, _Credit, _is_own, _money_coming
from ._fold import sample_cumulative
from ._statements_due import TrueUpDrop

#: What a card's worked-out interest is called where the lines of a day are listed.
WORKED_OUT_INTEREST_NAME = "Interest the app works out"


@dataclass(frozen=True)
class InterestCharge:
    """The interest worked out for one of a card's cycles, a line of its books (step#1247).

    Worked out each time and never stored (step#1247's Decision), as a redemption
    the card makes by itself is.

    Attributes:
        on: The cycle's closing day, whose statement holds it.
        amount: What it adds to what the card owes, above zero.
        held_on: The day of the first balance typed for the card on or after
            :attr:`on`, which is taken to hold it; ``None`` with none.
    """

    on: date
    amount: Decimal
    held_on: "date | None"

    @classmethod
    def closing(cls, walk: CashLedgerWalk, on: date, amount: Decimal) -> "InterestCharge":
        """Return the charge of *amount* the cycle closing on *on* makes.

        Args:
            walk: The card's walk, which says what balance typed holds it
                (:func:`~._assertions.day_held`).
            on: The closing day.
            amount: The charge, above zero.

        Returns:
            The charge.
        """
        return cls(on=on, amount=amount, held_on=day_held(walk, _interest_line(on, amount)))

    def as_line(self) -> CardLine:
        """Return it as the line of the card's books it is, money out of the card."""
        return _interest_line(self.on, self.amount)

    def on_top_at(self, day: date) -> bool:
        """Return whether the card owes it at the end of *day* and no balance typed holds it."""
        return _on_top_at(day, self.on, self.held_on)


@dataclass(frozen=True)
class InterestOwed:
    """One interest charge a card's books hold, the bank's own or the one worked out.

    Attributes:
        closes: The close it was charged at.
        amount: The charge, above zero.
        owed_from: The day the card owes it from: the close, or the bank's day for it
            where that is earlier.
        held_on: The day of the first balance typed for the card that holds it;
            ``None`` with none.
    """

    closes: date
    amount: Decimal
    owed_from: date
    held_on: "date | None"

    def on_top_at(self, day: date) -> bool:
        """Return whether the card owes it at the end of *day* and no balance typed holds it."""
        return _on_top_at(day, self.owed_from, self.held_on)


def _on_top_at(day: date, owed_from: date, held_on: "date | None") -> bool:
    """Return whether a charge owed from *owed_from* is on top of the last balance typed by *day*.

    From *held_on* on the card owes the figure typed then, the charge in it.
    """
    return owed_from <= day and (held_on is None or held_on > day)


def _interest_line(on: date, amount: Decimal) -> CardLine:
    """Return the line of a card's books an interest charge of *amount* on *on* is.

    Held by the first balance typed on or after its day, as a redemption the card
    makes by itself is: the figure on the card's site holds what it has charged.
    """
    return CardLine(
        day=on, net=-amount, counts_on_top=False, movement_id=None,
        name=WORKED_OUT_INTEREST_NAME, of=ItemlessMoneyEnum.CARD_INTEREST,
    )


@dataclass(frozen=True)
class _CardOwed:
    """What one card owes, by day, before its worked-out rows and with those priced so far.

    Attributes:
        walk: The card's walk: the running total's seed, and the days its
            balance was stated for.
        steps: Its running total's steps, before any worked-out row or interest, the
            redemptions it makes by itself among them as every other line of its
            books is (task#6167).
        others: Every credit into it that is not a worked-out row of the plan.  A
            redemption it makes by itself is one, no payment, held from and dated by
            the day it is made (:meth:`~._card_rewards.AutomaticRedemption.as_credit`):
            the rule counts one dated after its day, which the total on that day does
            not hold yet.
        corrections: Its true-ups' corrections, measured with no interest worked out
            (:func:`~._assertions.assertion_corrections`).  :attr:`steps` is reset to
            each balance typed already; what is left of a statement and what a
            statement says true-ups lowered the card by read them apart
            (:meth:`moved`).
        charges: The interest worked out for its closes, in date order: those priced
            so far while the walk prices them, and all of them after (the module
            docstring).
        recorded: The interest its records hold, each the charge of a close no
            interest is worked out for.
        without: The charges a reader asks what the card would owe without (the module
            docstring); none for the card as it is.
    """

    walk: CashLedgerWalk
    steps: "list[tuple[date, Decimal]]"
    others: "list[_Credit]"
    corrections: "list[CashAnchorCorrection]"
    charges: "tuple[InterestCharge, ...]"
    recorded: "tuple[CardCharge, ...]"
    without: "tuple[InterestOwed, ...]" = ()

    @property
    def interest(self) -> "tuple[InterestOwed, ...]":
        """Every interest charge in the card's books, by its close, whoever's figure it is."""
        return tuple(sorted(
            (
                *(
                    InterestOwed(charge.on, charge.amount, charge.on, charge.held_on)
                    for charge in self.charges
                ),
                *(
                    InterestOwed(
                        charge.interest_for, charge.owed, charge.counted_on, charge.held_on,
                    )
                    for charge in self.recorded
                ),
            ),
            key=lambda charge: charge.closes,
        ))

    def past_the_plan(
        self,
        money_in: "Sequence[_Credit]",
        money_out: "Iterable[tuple[date, Decimal]]",
    ) -> "_CardOwed":
        """Return the same card with the estimate's money on it (:mod:`._card_estimate`).

        Args:
            money_in: Money into the card past the last saved paycheck that is no
                worked-out payment: held from its landing day and counted by its
                date, as the plan's is.
            money_out: Money out of it there, each ``(the day it lands, its signed
                amount)``.

        Returns:
            The card, that money in its running total and *money_in* among what a
            payment may count.
        """
        return replace(
            self,
            steps=sorted(
                [
                    *self.steps,
                    *((credit.held_from, credit.amount) for credit in money_in),
                    *money_out,
                ],
                key=lambda step: step[0],
            ),
            others=[*self.others, *money_in],
        )

    def last_true_up(self, day: date) -> date:
        """Return the last day the card's balance was stated, by *day*.

        Args:
            day: The latest day it can be.

        Returns:
            That day, the account's first statement among them, on the day it
            was stated for (never ``budget.account_openings``' day, which a
            restated opening moves); ``date.min`` with none.
        """
        return max((typed for typed in self._stated_on if typed <= day), default=date.min)

    def first_typed_from(self, day: date) -> "date | None":
        """Return the first day from *day* on a balance was typed for; ``None`` with none."""
        return min((typed for typed in self._stated_on if typed >= day), default=None)

    @property
    def _stated_on(self) -> "list[date]":
        """The day of every balance typed for the card whose figure is read."""
        return [
            fact.observed_on.civil for fact in self.walk.anchor_facts
            if fact.anchor_id not in self.walk.unread
        ]

    def moved(self, closes: date, *, after: date, through: date) -> Decimal:
        """Return what the true-ups after *after*, by *through*, moved what is owed by.

        Asked about the statement closing on *closes*: each is measured against books
        holding the interest charged through that close, and none worked out here for a
        later one (the module docstring).  Added up (ruling#4178), so a typo a later one
        fixes moves nothing.  A correction's delta is in the held sign, so this is the one sign
        flip of their sum; and a charge a true-up holds was owed before it, so the
        same figure typed moved the card by that much less.

        Args:
            closes: The statement's close.
            after: The day before the first that counts, on or after *closes*.
            through: The last day that counts.

        Returns:
            Positive when together they raised what the card owes, negative when
            they lowered it, zero with none.
        """
        typed = owed(sum(
            (
                correction.delta for correction in self.corrections
                if after < correction.observed_on.civil <= through
            ),
            ZERO,
        ))
        return typed - sum(
            (
                charge.amount for charge in self.charges
                if charge.on <= closes
                and charge.held_on is not None
                and after < charge.held_on <= through
            ),
            ZERO,
        )

    def dropped(self, closes: date, *, through: date) -> "TrueUpDrop | None":
        """Return what the true-ups after *closes*, by *through*, lowered the card by.

        ruling#4159 and ruling#4178 (:class:`~._statements_due.TrueUpDrop`): the drop
        the statement closing on *closes* names, so what it says went and what is left
        of it (:meth:`left_of_statement`) read one figure (:meth:`moved`).

        Args:
            closes: The statement's close.
            through: The last day a true-up can be dated and be read.

        Returns:
            The drop, dated the latest true-up by *through*; ``None`` when there is
            none after the close, or together they did not lower the card.
        """
        moved = self.moved(closes, after=closes, through=through)
        if moved >= ZERO:
            return None
        return TrueUpDrop(on=self.last_true_up(through), by=-moved)

    def owed_without(
        self,
        own: ItemKey | None,
        day: date,
        priced: "list[_Credit]",
    ) -> Decimal:
        """Return what the card owes at the end of *day*, a payment's own money out.

        The running total before the worked-out rows (:attr:`steps`), then the
        rows already priced and the interest charged, a recorded charge from the
        close it is for, less what is left off (:attr:`without`).

        Args:
            own: The payment's :attr:`~._card_payment_rule._Payment.item_key`, whose recorded
                money is taken back out.
            day: The day.
            priced: The worked-out rows already priced.

        Returns:
            What is owed, negative for a card in credit.
        """
        before_the_rows = sample_cumulative(
            self.walk.opening_level, self.steps, [day],
        )[day]
        held = before_the_rows + sum(
            (
                credit.amount for credit in priced
                if credit.held_from <= day
            ),
            ZERO,
        )
        own_money_inside = sum(
            (
                credit.amount for credit in self.others
                if _is_own(credit, own) and credit.held_from <= day
            ),
            ZERO,
        )
        charged = sum(
            (charge.amount for charge in self.charges if charge.on_top_at(day)), ZERO,
        ) + sum(
            (
                charge.owed for charge in self.recorded
                if charge.owed_before_it_is_held(day)
            ),
            ZERO,
        ) - sum(
            (charge.amount for charge in self.without if charge.on_top_at(day)), ZERO,
        )
        return owed(held) + own_money_inside + charged

    def others_than(
        self, own: ItemKey | None, priced: "list[_Credit]",
    ) -> "list[_Credit]":
        """Return every credit a payment may count: all but its own money.

        Args:
            own: The payment's :attr:`~._card_payment_rule._Payment.item_key`.
            priced: The worked-out rows already priced.

        Returns:
            The credits.
        """
        return [
            credit for credit in self.others + priced
            if not _is_own(credit, own)
        ]

    def owed_by_date(
        self,
        own: ItemKey | None,
        day: date,
        others: "list[_Credit]",
        priced: "list[_Credit]",
    ) -> Decimal:
        """Return what the card owes on the rule's day, by date: A before its figure.

        What :meth:`owed_without` holds at the end of *day*, less the money
        dated by then that it does not hold yet (:mod:`._card_payment`'s A).

        Args:
            own: The payment's :attr:`~._card_payment_rule._Payment.item_key`.
            day: The rule's day.
            others: The credits the payment may count (:meth:`others_than`).
            priced: The worked-out rows already priced.

        Returns:
            What is owed, negative for a card in credit.
        """
        return self.owed_without(own, day, priced) - _money_coming(
            others, day, day,
        )

    def left_of_statement(
        self,
        held: Decimal,
        others: "list[_Credit]",
        closes: date,
        *,
        paid_through: date,
        stated_through: date,
    ) -> Decimal:
        """Return what is left of the statement closing on *closes*.

        ``held - money in since, dated by paid_through + min(0, moved)``, where
        ``moved`` is what the true-ups dated after the close, by
        *stated_through*, moved what is owed by, added up (:meth:`moved`).  **The one
        spelling of it** (step#6524): a payment of the statement, the ceiling of
        its minimum and the interest a cycle is charged read this.  A purchase
        recorded since the close is in none of its terms, being a later
        statement's to pay (ruling#2888); and a net rise by the true-ups is one
        nobody recorded, so it counts for nothing here.  A rise after a drop
        takes back as much of the drop, a typo put right and a purchase nobody
        recorded reading alike (:mod:`._card_payment`'s docstring).

        Args:
            held: What the statement held (:meth:`owed_by_date` on its close).
            others: The credits that can pay it.
            closes: Its close.
            paid_through: The last day a credit can carry and count.
            stated_through: The last day a true-up can be dated and count.

        Returns:
            What is left, negative where more than the statement has gone.
        """
        moved = self.moved(closes, after=closes, through=stated_through)
        return held - _counted_after(others, closes, paid_through) + min(ZERO, moved)
