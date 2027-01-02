"""Money that moved, as values: how much, for which plan, through which account.

The words are ``docs/design/event_model.md``'s.  An *event* is one real thing
that happened, a purchase or a payment; a *side* is one account its money moved
through; a *share* is how much of it was for one plan.

**No value stands for the event itself**, because no reader takes one: each
works at "this much, for this plan, on this account".  What a reader does ask of
the event, the day it happened and what it is called, is on the share.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from app.services.pay_calendar import DerivedPeriod, FiledRow, PayCalendar
from app.services.transfer_legs import PlanItem, parent_of
from app.utils.kinds_of_day import MovedOn


class DayKnown(Enum):
    """How the day an event happened is known."""

    #: Its event records it: the day a purchase was made, or the day he says he paid.
    OWN = "its own"
    #: The day its bank line says the money was spent, where he gave a payment none or a later
    #: one; else the day the bank took it.
    BY_THE_BANK = "by the bank's day"


class MoneyKind(Enum):
    """What kind of money a share is."""

    #: Something bought, recorded against an envelope.
    PURCHASE = "a purchase"
    #: A plan's own payment: a bill's, a transfer's, or money that came in and is not pay.
    PAYMENT = "a payment"
    #: The owner's pay: money that came in for an item a salary profile names, in use or not.
    PAY = "pay"


@dataclass(frozen=True)
class HappenedDay:
    """The day an event happened, and how that is known.

    Attributes:
        day: The civil day.
        known: How it is known.
    """

    day: date
    known: DayKnown


@dataclass(frozen=True)
class Side:
    """One account an event's money moved through.

    Attributes:
        id: The side's own id, which a balance's tick, a match and a what-if
            name it by.
        account_id: The account.  Never the plan's: a Groceries envelope on
            checking holds a purchase made on the card (ruling **R-BAL75**).
        bank_day: The day the bank took the money here and how that day is
            known, or ``None`` while it has not been seen to.  A transfer's side nobody
            gave a day has one worked out as it is read (:mod:`._worked_out`), known no
            way.  A type of its own, which no operator puts against a typed balance's day
            (finding#1338).
        balance_id: The balance typed for the account that it was marked as in
            (ruling **R-FL**), or ``None``.  Beside :attr:`bank_day` and not
            instead of it: one says when it moved and the other which balance
            showed it, and a balance shows money that moved days earlier.
        after_balance_id: The last balance typed for the account that the money
            is known not to be in, for a payment into a card marked paid after
            it, and on the paying account for one its bank had yet to take
            (:attr:`app.services.transfer_legs.TransferLeg.after_balance_id`);
            ``None`` for every other side.
        sent_on: The day the card's own bank line says a payment into it was sent
            (step#6768); ``None`` for a payment no line of the card's
            shows, and for every other side.
        recorded_at: The moment its record was made, aware-UTC.  It dates no money: what a
            balance typed on checking is compared with is all that asks it
            (``balance_at._checked``), of stored records.  ``None``, as :attr:`id` is, for one
            the save in progress has made and not stored: the database gives it both.
    """

    id: int
    account_id: int
    bank_day: MovedOn | None
    balance_id: int | None
    after_balance_id: int | None
    sent_on: date | None
    recorded_at: datetime | None

    @property
    def in_balances_from(self) -> date | None:
        """Return the first day a balance typed for the account has the money.

        Where nobody said which does.  The day the bank took it, but for a payment into a
        card that its line shows: the day it was sent, since the card's website drops then
        and the line posts later (ruling#6700).  ``None`` exactly where :attr:`bank_day` is.
        """
        if self.sent_on is not None:
            return self.sent_on
        return None if self.bank_day is None else self.bank_day.civil


@dataclass(frozen=True)
class Share:
    """How much of an event was for one plan, on one account.

    Attributes:
        side: The account it moved through, and when.
        plan: What it was for: a row of the budget, or one leg of a transfer.
            Handed over as itself, so its direction, category and due date are read
            where they are stored (ruling **R-BAL35**), and the paycheck it is planned
            for.  Which paycheck the MONEY counts in is :meth:`counted_in`.
        amount: What it moves the account by: positive in, negative out.  The
            sign follows the plan's type, and a refund is an expense that came
            back, so its amount is positive under an expense plan.
        kind: Whether it is a purchase, a payment or pay.
        happened: The day it happened, and how that is known.
        name: What it is called: what the owner called a purchase, or the plan's
            name as it read when it was paid.
        version: How many times it has been saved, which a form posts back so a
            change made meanwhile in another tab is not written over.
    """

    side: Side
    plan: PlanItem
    amount: Decimal
    kind: MoneyKind
    happened: HappenedDay
    name: str
    version: int

    @property
    def is_purchase(self) -> bool:
        """Whether it is a purchase recorded against the plan, and not the plan's own payment."""
        return self.kind is MoneyKind.PURCHASE

    def counted_in(self, calendar: PayCalendar) -> DerivedPeriod:
        """Return the paycheck this money counts in, whose totals and cells hold it.

        **The one rule for it** (step#6533, step#6537).  The paycheck holding the day it was
        paid or bought (:attr:`happened`), wherever its plan is planned or moved to (rulings
        ruling#7991 and ruling#8016).  Of Electric's $120.00, the $70.00 paid in one paycheck
        stays there when the rest is moved to the next.  Money from before the first saved
        paycheck counts in the first, and from past the last in the last
        (:meth:`~app.services.pay_calendar.PayCalendar.filing_period`).

        **Pay counts in the paycheck it is for**, its plan's, whatever day it lands
        (ruling#8018).

        Worked out on each read and stored nowhere, so a corrected day, a bank line matched or
        a payday changed needs no second write.  A transfer's two sides count in one paycheck:
        each says the day the money left the account it came from.

        :func:`~._counted.may_count_in` finds in the database what this could put in a
        paycheck.

        Args:
            calendar: The plan's owner's pay calendar.

        Raises:
            RuntimeError: Of pay, as
                :meth:`~app.services.pay_calendar.PayCalendar.require_period`.
            PayCalendarError: The owner has no saved paycheck.
        """
        if self.kind is MoneyKind.PAY:
            return calendar.require_period(FiledRow.for_row(parent_of(self.plan)))
        return calendar.filing_period(self.happened.day)
