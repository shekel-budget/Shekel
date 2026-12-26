"""Balance-at-T seam -- the interest a card charges for one cycle, read off its balance.

Step#1246, developer ruling#6125 (the card's agreement decides).  What the card
company adds when a cycle closes: which part of the card's balance accrues on
each day of it, handed to the one walk of those days
(:func:`app.services.card_interest.cycle_interest`).

**It is asked of the card as it stands at the close** (step#1247): its payments dated by
then and the interest of every earlier close, never of the finished balance, which holds
this charge too.  The walk that prices the two in date order asks it once for each
close (:mod:`._card_walk`), and the charge is a line of the card's books on its closing
day, inside the statement that closes (:class:`~._card_owed.InterestCharge`), so a
later cycle's ``old`` holds it.  $800.00 unpaid from Jan 5 at 29% is charged $19.94 on
Feb 5, and Mar 5's cycle accrues $819.94.

**Two statements decide it**, each by whether it was paid in full by its due
date (:meth:`~._card_pricing._CardPricing.left_by_the_due_date`, which the card's page
reads too, :attr:`~._statements_due.StatementToFallDue.grace_kept`): the one the cycle
opened on, and the last to fall due by the day it opened, which says whether
grace was already lost.  **The one the cycle opened on is asked by the close
where that comes before its due date** (finding#6671): the card company works the
charge out at the close, from what it knows then, so nothing paid later moves it.

With ``old`` what is left at a day's end of what the cycle opened on, worked out as
that answer works it out (:meth:`~._card_pricing._CardPricing.left_of_statement`),
and ``new`` what has been charged since (step#1246's Decisions 10 and 12).  The two
part only where a change of terms makes two statements fall due on one day, as that
answer is asked by the due date and this by the close (step#6611):

* **both paid**: nothing accrues, and the charge is ``0.00``;
* **the first missed**: ``new``, and ``old`` as it stood at the end of the missed
  due date, from the cycle's first day.  What was repaid by then never accrues
  (12 CFR 1026.54(a)(1)(ii)); after it, ``old`` as it stands;
* **missed before, and this one paid**: ``old`` until it is paid off, and no
  purchase;
* **both missed**: all of it, ``old`` and ``new``.

$800.00 on the Jan 5 statement, due Jan 27, $500 paid Jan 20, at 29%: with the one
before it paid, $300.00 accrues on all 31 days, Jan 6 to Feb 5, $7.48.

**A payment counts from the day it arrived, and a refund from the day it was
made** (:attr:`~._card_credits._Credit.arrived_on`), as the due date's own answer
counts them, so a payment not yet marked paid, which the balance takes in
tomorrow, counts here from its own day, one the app works out for what is known to
have gone by each day (:mod:`._card_rows_known`).  A refund comes off ``old`` even when it
returns a newer purchase, because the due date counts it toward the statement
(step#1246's Decision 11).  **A purchase counts from the day it was bought**, and
never before the cycle opened: the day its card's balance takes it in decides only
which cycle holds it (:class:`~._card_charges.CardCharge`).

**A balance update is read by what those since the cycle opened moved the card by
together** (ruling#4178), measured against the books of the statement it opened on
(:meth:`~._card_owed._CardOwed.moved`).  A net drop comes off ``old``, so on a first miss, by the
missed due date, off every day: a payment was in time, and a statement entered
too high was never owed.  A net rise joins ``new`` on the day of the update: an
update never moves what a statement held (ruling#4159), so it is a purchase
nobody recorded.  **A rise first shown on the closing day accrues nothing for that
close** (step#1247's Decision): a balance typed that day holds the interest charged at
the close, and the charge cannot be among what it is worked out from.  $800.00 missed
and $819.94 typed on Feb 5 is charged $19.94 there, not $19.96.

**What the bank shows takes the worked-out charge's place** (step#1247's Decisions,
:func:`charge_at`).  A recorded interest charge does, at the last close on or before its
day, or one within two days after it (:class:`InterestRecorded`); and where the card's
files cover every day from two before a close to two after, with every charge on them
recorded and none of them this close's interest, the bank charged none: ``0.00``.  A line
still to be explained, or skipped, proves nothing, so the worked-out charge stays.  A fee
and money given back take no charge's place: neither is for a close.

**A statement from before the card's books open is not known**, so a charge that
rests on one is not worked out (:class:`StatementNotKnown`), but for a card whose
books opened owing nothing, which had paid it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from app.enums import CardPaymentModeEnum
from app.services.card_interest import AprNotStated, cycle_interest
from app.services.card_statement import (
    DAYS_A_CLOSE_CAN_PART,
    CycleWindow,
    due_date_for,
    last_close_before,
)
from app.services.liability_sign import owed
from app.utils.money import ZERO

from ._card_charges import CardCharge
from ._card_credits import _Credit
from ._card_pricing import _CardPricing

if TYPE_CHECKING:
    from app.models.credit_card_params import CreditCardParams

_ZERO_MONEY = Decimal("0.00")
_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class StatementNotKnown:
    """A cycle's interest cannot be worked out: it rests on a statement before the books.

    An answer rather than an error, as
    :class:`~app.services.card_interest.AprNotStated` is: every card opened
    owing something has such a cycle.  Never ``0.00``, which would say the
    statement was paid, and never the opening balance read as unpaid, which would
    charge for a card always paid in full.

    Attributes:
        closes: The close of that statement.
    """

    closes: date


@dataclass(frozen=True)
class InterestRecorded:
    """A close's interest is the bank's own, in the card's records, so none is worked out.

    Attributes:
        amount: What the entries for this close come to: a bank may charge purchases
            and cash advances apart.
    """

    amount: Decimal


#: What a close charges, whose figure it is, or why it cannot be worked out.
InterestAnswer = Decimal | InterestRecorded | AprNotStated | StatementNotKnown


@dataclass(frozen=True)
class _AtTheClose:
    """A card at one of its closes: what its interest is worked out from.

    Attributes:
        pricing: The card's books, with the interest of every earlier close.
        priced: Its worked-out payments dated by the close, priced.
        as_of: The read pass's day.
    """

    pricing: _CardPricing
    priced: "list[_Credit]"
    as_of: date

    def paid_in_full(self, closes: date) -> bool:
        """Return whether the statement closing on *closes* was paid in full by its due date.

        Args:
            closes: A close of the card's, its due date by this close.

        Returns:
            Whether none of its balance was left then (ruling#5785); ``True`` for one
            that closed before the books opened, which its caller asks of a card
            that opened owing nothing alone.
        """
        if closes < self.pricing.owed.walk.opening.opened_on:
            return True
        due_on = due_date_for(self.pricing.terms.versions, closes)
        return self.pricing.left_by_the_due_date(
            CardPaymentModeEnum.STATEMENT_BALANCE, due_on, self.as_of,
            self.pricing.rows_by_the_due_date(due_on, self.as_of, self.priced),
        ) <= ZERO

    def paid_by_the_close(self, cycle: CycleWindow, due_on: date) -> bool:
        """Return whether the statement *cycle* opened on was paid in full, as its close knows it.

        By its due date (:meth:`paid_in_full`), or by the cycle's last day where a
        change of terms puts the due date after it.

        Args:
            cycle: The cycle closing.
            due_on: The due date of the statement it opened on.

        Returns:
            Whether nothing was left of it by then.
        """
        opened_on = cycle.previous_close
        if due_on <= cycle.closes or opened_on < self.pricing.owed.walk.opening.opened_on:
            return self.paid_in_full(opened_on)
        return self.left_of(cycle, cycle.closes, stated_through=cycle.closes) <= ZERO

    def left_of(
        self, cycle: CycleWindow, day: date, *, stated_through: date,
    ) -> Decimal:
        """Return what is left at the end of *day* of the statement *cycle* opened on.

        Args:
            cycle: The cycle closing.
            day: One of its days.
            stated_through: The last day a balance update can be dated and count.

        Returns:
            What is left, negative where more than the statement has gone.
        """
        return self.pricing.left_of_statement(
            cycle.previous_close, day, self.priced, stated_through=stated_through,
        )

    def updates_read_through(self, cycle: CycleWindow, day: date) -> date:
        """Return the last day whose balance updates *day* of *cycle* accrues on.

        The day itself, but for a closing day whose own updates raised what is owed:
        those can be the interest charged at the close, which cannot be among what it
        is worked out from (step#1247's Decision), so that day reads the day before's.
        One that lowered it is a payment by the close and counts.

        Args:
            cycle: The cycle closing.
            day: One of its days.

        Returns:
            *day*, or the day before it.
        """
        eve = day - _ONE_DAY
        if day == cycle.closes and self.pricing.owed.moved(
            cycle.previous_close, after=eve, through=day,
        ) > ZERO:
            return eve
        return day


def charge_at(
    cycle: CycleWindow, pricing: _CardPricing, priced: "list[_Credit]", as_of: date,
) -> InterestAnswer:
    """Return the interest charged when *cycle* closes: the bank's, else the one worked out.

    The files are read only where the close would charge, or cannot be worked out.

    Args:
        cycle: As for :func:`interest_at`.
        pricing: As there.
        priced: As there.
        as_of: As there.

    Returns:
        :class:`InterestRecorded` where the card's records hold it; ``0.00`` where its
        bank's files show none; else :func:`interest_at`'s answer.
    """
    closes = cycle.closes
    recorded = [
        charge.owed for charge in pricing.owed.recorded if charge.interest_for == closes
    ]
    if recorded:
        return InterestRecorded(sum(recorded, ZERO))
    worked_out = interest_at(cycle, pricing, priced, as_of)
    if worked_out != _ZERO_MONEY and pricing.terms.charges_shown.all_recorded(
        closes - DAYS_A_CLOSE_CAN_PART, closes + DAYS_A_CLOSE_CAN_PART,
    ):
        return _ZERO_MONEY
    return worked_out


def interest_at(
    cycle: CycleWindow, pricing: _CardPricing, priced: "list[_Credit]", as_of: date,
) -> InterestAnswer:
    """Return the interest a card charges when *cycle* closes (the module docstring).

    Its APRs are read only if something accrues, so a card in grace reads none.

    Args:
        cycle: One of the card's cycles, closing after its books opened, by the last
            day *pricing* holds its payments and purchases through.
        pricing: The card's books, with the interest of every earlier close.
        priced: Its worked-out payments dated by the close, priced.
        as_of: The read pass's day.

    Returns:
        The charge in cents, ``0.00`` in grace; or what it could not be worked
        out for: the statement before the books, or the first day a balance
        accrued with no APR stated.
    """
    versions = pricing.terms.versions
    opening = pricing.owed.walk.opening
    earlier = _last_to_fall_due_by(versions, cycle.previous_close)
    if earlier < opening.opened_on and owed(opening.opening_equity) > ZERO:
        return StatementNotKnown(closes=earlier)
    card = _AtTheClose(pricing, priced, as_of)
    before = card.paid_in_full(earlier)
    due_on = due_date_for(versions, cycle.previous_close)
    if before and due_on >= cycle.closes:
        return _ZERO_MONEY
    opened_on = card.paid_by_the_close(cycle, due_on)
    if before and opened_on:
        return _ZERO_MONEY
    return cycle_interest(
        cycle,
        _accruing(
            cycle,
            _owing(card, cycle),
            repaid_by=due_on if before else cycle.opens,
            purchases_accrue=not opened_on,
        ),
        pricing.terms.aprs,
    )


def _last_to_fall_due_by(
    versions: "Sequence[CreditCardParams]", opened_on: date,
) -> date:
    """Return the close of the last statement before *opened_on*'s that was due by then.

    The one before it, but where a change of terms cut a cycle so short that it
    was not due yet when the next one closed: that one has lost no grace, and the
    one before it may have.

    Args:
        versions: The card's terms versions.
        opened_on: The close the cycle opened on.

    Returns:
        The close.
    """
    closes = last_close_before(versions, opened_on)
    while due_date_for(versions, closes) > opened_on:
        closes = last_close_before(versions, closes)
    return closes


@dataclass(frozen=True)
class _Owing:
    """What a card owes over one cycle, by day, split as its interest reads it.

    Attributes:
        old_on: What is left at the end of each day of the statement the cycle
            opened on (:meth:`~._card_pricing._CardPricing.left_of_statement`):
            negative once more than it has gone, which comes off what is new.
        moved_on: What the balance updates since the cycle opened have moved
            what is owed by, by the end of each day
            (:meth:`~._card_owed._CardOwed.moved`,
            :meth:`_AtTheClose.updates_read_through`).
        charges: The charges its balance took in during the cycle.
    """

    old_on: "dict[date, Decimal]"
    moved_on: "dict[date, Decimal]"
    charges: "list[CardCharge]"

    def new(self, day: date, known_by: date) -> Decimal:
        """Return what has been charged since the cycle opened, by *day*.

        Every charge bought by then, and the net rise by balance updates, but
        for what a later one took back by *known_by*, which was a typo.
        """
        return sum(
            (charge.owed for charge in self.charges if charge.bought_on <= day), ZERO,
        ) + max(ZERO, min(self.moved_on[day], self.moved_on[known_by]))


def _owing(card: _AtTheClose, cycle: CycleWindow) -> _Owing:
    """Return what the card owes over *cycle*, what it opened on apart from what is new.

    Args:
        card: The card at the close.
        cycle: The cycle.

    Returns:
        The :class:`_Owing`.
    """
    opened_on = cycle.previous_close
    updated = {day: card.updates_read_through(cycle, day) for day in cycle.days}
    return _Owing(
        old_on={
            day: card.left_of(cycle, day, stated_through=through)
            for day, through in updated.items()
        },
        moved_on={
            day: card.pricing.owed.moved(opened_on, after=opened_on, through=through)
            for day, through in updated.items()
        },
        charges=[
            charge for charge in card.pricing.bought
            if cycle.contains(charge.counted_on)
        ],
    )


def _accruing(
    cycle: CycleWindow, owing: _Owing, *, repaid_by: date, purchases_accrue: bool,
) -> "dict[date, Decimal]":
    """Return what accrues on each day of *cycle* (the module docstring's ``old`` and ``new``).

    Args:
        cycle: The cycle.
        owing: What the card owes over it.
        repaid_by: The day ``old`` is read on for every day up to it: the
            missed due date for a first miss, so what was repaid by then never
            accrues; the cycle's first day otherwise, which reads each day's own.
        purchases_accrue: Whether ``new`` joins it.

    Returns:
        One figure per day, negative where the card is in credit.
    """
    accruing = {}
    for day in cycle.days:
        read_on = max(day, repaid_by)
        new = owing.new(day, known_by=read_on) if purchases_accrue else ZERO
        accruing[day] = owing.old_on[read_on] + new
    return accruing


__all__ = [
    "InterestAnswer",
    "InterestRecorded",
    "StatementNotKnown",
    "charge_at",
    "interest_at",
]
