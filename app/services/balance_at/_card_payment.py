"""Balance-at-T seam -- a card's worked-out payment, priced inside its balance.

Plan step ``credit_card:CC-6``, rulings **R-CC22** (the rule) and plan#2666 (the
three amounts).  A worked-out payment stores no figure (plan#2667); this module
works it out from the card's running total, so it is a balance producer and lives
in a private module of the seam (W9910).  Every reader reaches this one answer:
the amount model asks through :attr:`~app.services.cash_ledger.AmountBasis.card_payments`,
so checking's leg, the card's leg, the grid cell and the popover read one figure.

**The rule, stated once for all three amounts**:
``price = max(0, min(A - X, B - Y))``.

* **A** is what the card owes on the rule's day: at the end of the day before
  the row's day (:attr:`~app.enums.CardPaymentModeEnum.CARD_BALANCE`), or at the
  close of the statement the row pays, whose figure is the end of the day before
  that close (:attr:`~app.enums.CardPaymentModeEnum.STATEMENT_BALANCE`), or that
  statement's minimum (:attr:`~app.enums.CardPaymentModeEnum.MINIMUM_PAYMENT`).
  Money dated by the rule's day and not yet held is on that statement all the
  same (the date decides the statement, ruling plan#2910), so the minimum is
  worked out as if it were held.
* **X** is every other transfer or credit into the card that the row counts,
  dated after the rule's day and not yet inside A: placed and unpaid, or paid
  later.
* **B - Y is the ceiling, what is left now of what this row pays** (ruling
  plan#2887: "The scheduled payment always covers what the balance is now").
  **B** is what the card owes on the rule's day, or at the last true-up before
  the row lands if that is later, because a true-up restates the balance.
  **Y** is the money the row counts, or dated by the day before it lands, that is
  not yet inside B.

**A charge made after B's day is no part of the ceiling**: it is a later row's to
pay, because each purchase has its own due date (ruling plan#2888).  So a later
charge cannot lift a row back up to its statement.

**An unmarked row dated by that true-up is inside it, in the fold itself**, because
a balance read off the website already holds money sent and not yet marked
(:func:`~._cash_plan._day_it_counts_from`), so A and B read one figure and the rule
carries no exception for it.  A row this rule has priced stays outside: its figure
was worked out from that true-up, and the money is still to leave, so the next row
reads it.

**Which money a row counts follows its repeat, never its amount.**  An each-payday
row counts money dated anywhere in its own paycheck, because its date is only the
paycheck's: a one-off in that paycheck shrinks the row wherever in it the one-off
falls, and the paycheck's total stays what the card owes.  Every other row, a
due-date row above all, counts money dated on or before its own day, because that
day is a deadline: money dated Dec 18 does not count against a Dec 15 row (R-CC22),
whichever paycheck it is filed in.  So
a payment on the close day counts and one after the due date does not; an earlier
row paid late is not paid twice; and a purchase on the row's own day rolls to the
next row.  In the everything-on-the-card amount, that makes the next payday after
a purchase the one that pays it off (ruling plan#2910), whichever paycheck the
purchase's row sits in.

**Money dated by the day before an overdue row lands counts wherever its window
ends.**  Only an overdue row has such money, because only its landing day is later
than its date.  So with no true-up after its date, an unmarked one-off and a marked
one read one figure.  The cost: a row the bank really did take reads low once money
or a lower true-up follows it, $0.00 if that is all of it, and checking reads high
by the difference until the row is marked with the real figure.

**Which statement a row pays follows its repeat too.**  A row repeating on paydays
pays the last to close strictly before its day, its date being only the paycheck's.
Every other row is dated by a deadline, so it pays the statement falling due next on
that day, or one that closed later and has already fallen due, whose balance holds it
(:func:`app.services.card_statement.close_of_statement_paid_on`).  The two part only
where a change of terms moves a due date or cuts a cycle: close 5 due 27, then close
20 due 15 from Jan 10, and Jan 27's row pays the Jan 5 statement though Jan 20 has
closed since.  A due day equal to the close day makes the row's day itself a close,
and the row pays the statement before it.

**A row is priced in date order off the running total WITHOUT worked-out rows**,
and each priced row then joins what the next one reads.  That order is sound
because landing keeps it: a row dated earlier never lands later, so every
worked-out row landing by a row's valuation day or before its landing day is
dated earlier, and is already priced.  Two rows on one day, or landing on one day,
are ordered by date and then id, and the later sees the earlier as a credit.

**A credit's date is the earlier of its row's date and the day its money moved.**
A row paid late still counts from its own date, so it is not paid twice, and a
row paid early counts from the day the money arrived, for the same reason.  A
refund under an expense row is dated the day it was made, in flight or posted: the
row it came back to was budgeted for something else, so that row's date says nothing
about it.  In flight it joins the balance the day it was made, like any swipe on a
card; posted, the day it posted.  So a row reads differently only where a true-up
falls between the two: one in flight is inside that balance, and one posted after it
comes on top, as any movement dated after a true-up does (ruling R-FL).

**A card's statements still to fall due are the rule asked of their due dates**
(task plan#2681, rulings plan#4116, plan#4117 and plan#4118):
:meth:`CardPayments.statements_to_fall_due` prices, for each due date from the
pass's day on, the three amounts a payment dated that day would ask, by the rule
above and nothing else, so a warning and a scheduled payment read one figure.
That payment is no row (:class:`_Payment`): it repeats on no payday, has no money
of its own, and lands where ruling R-G lands a row dated that day
(:func:`~._cash_plan._landing_day`), so on a due date that is the pass's own day it
lands the next day and sees a true-up dated that day, as a scheduled row does.
**The saved horizon bounds them**
(:meth:`~app.services.pay_calendar.PayCalendar.horizon`): the plan holds no row
past it, so a statement falling due later would read unpaid whatever the plan
pays it with.  Close order is not date order under a change of terms, so each
date's statement is the one a payment on it pays
(:func:`app.services.card_statement.close_of_statement_paid_on`), the same as a
scheduled row's: close 20 due 19, then close 5 due 6 from Mar 1, and Mar 19 pays
the Mar 5 statement, which holds all of Feb 20's, so that statement is listed
under Mar 6 and Mar 19 both.

**A true-up after a statement's balance was taken leaves its minimum** (ruling
plan#4159): it restates what the card owes, which B reads, but not what the
statement held, which A reads, so a minimum stands until a payment is recorded,
for a scheduled minimum row and this answer alike.  A drop the records do not
explain could be a payment made on the card's website and not recorded, or a
statement entered too high, and the app cannot tell which.  So each statement
names what the true-ups the rule reads after its balance was taken lowered the
card by, added up (ruling plan#4178), as of the latest: the fold's own
corrections (:attr:`~._assertions.CashAnchorCorrection.delta`), never worked
out again.  Added up, a typo a later true-up fixes, or a charge that posts
after one, lowers nothing.  A payment recorded, or one planned at the owner's
own figure and dated by the true-up, is inside that correction, so it lowers
nothing.  A worked-out payment row is not, as above: money the bank took for
one still unmarked is named until the row is marked, and on a statement that
row has paid in full, though the page draws only a short one.  Close 5 due 27,
$800 bought Jan 3, nothing paid, the card trued up to $300 on Jan 20: the Jan
5 statement still asks its $25.00 minimum, and names $500.00 lowered by Jan
20.  Trued up to $300 on Jan 10 and back to $800 on Jan 20, it names nothing.

**A row outside the plan answers too**, because a budget figure is asked of every
status (:func:`~app.services.cash_ledger.amounts_by_key`): by the same rule, its
own money taken out of A, B, X and Y, so a settled row's plan is what the card
asked of it and not what is left after paying it.  It never lands, so its own
date stands in for the day it would land.

Nothing here reads or writes the stored ledger (plan#2516): the figures are the
fold's own.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property
from itertools import takewhile

from app import ref_cache
from app.enums import CardPaymentModeEnum, RecurrenceUnitEnum
from app.exceptions import AmountUnresolvable
from app.models.credit_card_params import CreditCardParams
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.card_statement import (
    close_of_statement_paid_on,
    cycle_containing,
    minimum_payment,
)
from app.services.card_terms import due_dates_of, load_card_term_versions
from app.services.cash_ledger import (
    CashLedgerWalk,
    CashSourceFact,
    InFlightMovement,
    sum_projected,
)
from app.services.liability_sign import owed
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_legs import TransferLeg
from app.utils.money import ZERO

from ._assertions import CashAnchorCorrection
from ._cash_plan import (
    _CashPlan,
    _landing_day,
    _PlanItem,
    _WorkedOutRow,
    _planned_day,
)
from ._fold import sample_cumulative
from ._statements_due import StatementToFallDue, TrueUpDrop

_ONE_DAY = timedelta(days=1)
_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class _Credit:
    """Money into the card, and the two days the rule reads of it.

    Attributes:
        dated_on: The day it counts from: by the last day a payment counts
            (:attr:`_Payment.counts_to`), it can shrink that payment.
        held_from: The day it joins the card's running total: after a day the
            rule reads, it is not yet inside that day's balance.  Before
            :attr:`dated_on` only for a transfer dated past its paycheck, whose legs
            land at that paycheck's clamp.
        amount: What it brings in, positive.
        transfer_id: The transfer it is a side of, ``None`` for a plan row's: a
            row's own money is never a credit against itself.
    """

    dated_on: date
    held_from: date
    amount: Decimal
    transfer_id: "int | None"


class _CardTerms:
    """A card's dated terms, read at most once and only if a mode asks."""

    def __init__(self, card_id: int) -> None:
        """Hold the card whose terms a statement's rule may ask for.

        Args:
            card_id: The card's account id.
        """
        self._card_id = card_id

    @cached_property
    def loaded(self) -> "list[CreditCardParams]":
        """The card's terms versions as stated, none for a dormant card."""
        return load_card_term_versions(self._card_id)

    @property
    def versions(self) -> "list[CreditCardParams]":
        """The card's terms versions, refusing a card that has none.

        Returns:
            The versions, non-empty.

        Raises:
            AmountUnresolvable: A dormant card has no statement to price from,
                a state the setup door refuses.
        """
        if not self.loaded:
            raise AmountUnresolvable(
                f"Card {self._card_id}'s payment is worked out from a statement "
                "and the card has no terms, so it has no statement. State the "
                "card's terms first."
            )
        return self.loaded


@dataclass(frozen=True)
class _Payment:
    """A payment the rule prices: a worked-out row, or one asked of a due date.

    All the rule reads of a payment, so a payment that is no row can be asked
    too (:meth:`CardPayments.statements_to_fall_due`).

    Attributes:
        mode: The amount it pays.
        dated_on: Its dated day.
        lands_on: The day it joins the card's running total, or would: its
            dated day for a row outside the plan, which never does, and ruling
            R-G's landing for one asked of a due date.
        on_paydays: Whether it repeats on paydays, so that its date is only its
            paycheck's (the module docstring).
        counts_to: The latest date money can carry and still shrink it.
        transfer_id: Its row, whose own money is never a credit against it;
            ``None`` for one asked of a due date, which has no money of its own.
    """

    mode: CardPaymentModeEnum
    dated_on: date
    lands_on: date
    on_paydays: bool
    counts_to: date
    transfer_id: "int | None"


def _is_own(credit: _Credit, own: "int | None") -> bool:
    """Return whether *credit* is the priced payment's own money.

    A plan row's credit carries no transfer id either, so a payment with none
    owns nothing rather than every such credit.

    Args:
        credit: Money into the card.
        own: The priced payment's :attr:`_Payment.transfer_id`.

    Returns:
        ``True`` only for a side of the payment's own row.
    """
    return own is not None and credit.transfer_id == own


def _own_day(item: _PlanItem, calendar: PayCalendar) -> date:
    """Return the day a planned credit says it falls, its paycheck's clamp aside.

    Money dated Jan 28 does not count against a Jan 27 row whichever paycheck it
    is filed in, though the fold lands a transfer's legs at that paycheck's clamp.

    Args:
        item: A plan item.
        calendar: The owner's pay calendar.

    Returns:
        Its own date, or the day :func:`~._cash_plan._planned_day` gives one with
        none.
    """
    own = None if isinstance(item, InFlightMovement) else item.due_date
    return own if own is not None else _planned_day(item, calendar)


def _money_coming(
    money_in: "list[_Credit]", after: date, dated_by: date,
) -> Decimal:
    """Return the money not yet held at the end of *after*, and dated by *dated_by*.

    Args:
        money_in: The money to read.
        after: The day whose balance it is not yet inside.
        dated_by: The last day it can carry and count.

    Returns:
        The sum, never negative.
    """
    return sum(
        (
            credit.amount for credit in money_in
            if credit.held_from > after and credit.dated_on <= dated_by
        ),
        ZERO,
    )


def _counted_after(
    money_in: "list[_Credit]", valued_on: date, counts_to: date,
) -> Decimal:
    """Return X: money not yet held on the rule's day, dated after it and by *counts_to*.

    Money dated by the rule's day and not yet held is A's (the module
    docstring), so it is taken back out here.

    Args:
        money_in: The credits a payment may count.
        valued_on: The rule's day.
        counts_to: The latest date money can carry and still count.

    Returns:
        The sum, never negative.
    """
    return _money_coming(money_in, valued_on, counts_to) - _money_coming(
        money_in, valued_on, valued_on,
    )


def _repeats_on_paydays(xfer: Transfer) -> bool:
    """Return whether *xfer*'s definition repeats on paydays, each or every few.

    Such a row's date is only its paycheck's, where any other row's is a
    deadline (the module docstring), so the money a row counts and the statement
    it pays both ask this.

    Args:
        xfer: The row, whose definition names its repeat.

    Returns:
        ``True`` for a repeat counted in paydays.
    """
    repeat = xfer.template.recurrence_rule
    return (
        repeat is not None
        and repeat.unit_id == ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)
    )


def _day_before_the_row(_on_paydays: bool, dated_on: date, _terms: _CardTerms) -> date:
    """Return the rule's day for the balance: the end of the day before the row."""
    return dated_on - _ONE_DAY


def _end_of_the_statement(on_paydays: bool, dated_on: date, terms: _CardTerms) -> date:
    """Return the rule's day for a statement: the end of the day before its close.

    A row repeating on paydays pays the last statement to close STRICTLY before
    its day: the cycle holding the day before the row opened on that close.  Any
    other row's day is a deadline (the module docstring).
    """
    if on_paydays:
        closes = cycle_containing(terms.versions, dated_on - _ONE_DAY).opens
    else:
        closes = close_of_statement_paid_on(terms.versions, dated_on)
    return closes - _ONE_DAY


def _what_is_owed(owed_then: Decimal, _valued_on: date, _terms: _CardTerms) -> Decimal:
    """Return the balance or the statement balance: what was owed on the rule's day."""
    return owed_then


def _the_statement_minimum(
    owed_then: Decimal, valued_on: date, terms: _CardTerms,
) -> Decimal:
    """Return the minimum of the statement whose balance is *owed_then*."""
    return minimum_payment(terms.versions, valued_on + _ONE_DAY, owed_then)


@dataclass(frozen=True)
class _ModeRule:
    """What one mode reads: the rule's day, and A from what was owed on it.

    Attributes:
        valued_on: Whether the payment repeats on paydays, its dated day and
            the card's terms to the rule's day.
        figure: What was owed on that day, that day and the terms, to A.
    """

    valued_on: "Callable[[bool, date, _CardTerms], date]"
    figure: "Callable[[Decimal, date, _CardTerms], Decimal]"


# One entry per amount, keyed by the member.  A member added to the enum raises
# at this lookup instead of pricing as whichever arm happened to be last.
_MODE_RULES = {
    CardPaymentModeEnum.CARD_BALANCE: _ModeRule(_day_before_the_row, _what_is_owed),
    CardPaymentModeEnum.STATEMENT_BALANCE: _ModeRule(
        _end_of_the_statement, _what_is_owed,
    ),
    CardPaymentModeEnum.MINIMUM_PAYMENT: _ModeRule(
        _end_of_the_statement, _the_statement_minimum,
    ),
}


def _filed(fact: CashSourceFact) -> FiledRow:
    """Return the row a recorded movement's parent is filed as."""
    if fact.transfer_id is not None:
        return FiledRow(
            table=Transfer.__table__.fullname,
            row_id=fact.transfer_id,
            period_id=fact.pay_period_id,
        )
    return FiledRow(
        table=Transaction.__table__.fullname,
        row_id=fact.transaction_id,
        period_id=fact.pay_period_id,
    )


def _recorded_credit_date(fact: CashSourceFact, calendar: PayCalendar) -> date:
    """Return the day a recorded credit counts from (the module docstring)."""
    if not fact.is_income:
        return fact.purchased_on
    period = calendar.require_period(_filed(fact))
    return min(period.attribution_day(fact.parent_due_date), fact.settled_on)


def _recorded_credits(
    walk: CashLedgerWalk, calendar: PayCalendar,
) -> "list[_Credit]":
    """Return the money the card has been recorded taking in.

    Args:
        walk: The card's walk.
        calendar: The owner's pay calendar.

    Returns:
        One :class:`_Credit` per dated movement worth more than zero.
    """
    return [
        _Credit(
            dated_on=_recorded_credit_date(fact, calendar),
            held_from=fact.settled_on,
            amount=fact.delta,
            transfer_id=fact.transfer_id,
        )
        for fact in walk.source_facts
        if fact.delta > ZERO
    ]


def _planned_credits(plan: _CashPlan, calendar: PayCalendar) -> "list[_Credit]":
    """Return the money the card's plan brings in, its worked-out rows aside.

    Valued by the reduction every plan item is (``sum_projected``), one item at
    a time, because the rule reads each credit's own two days.

    Args:
        plan: The card's plan.
        calendar: The owner's pay calendar.

    Returns:
        One :class:`_Credit` per planned item worth more than zero.
    """
    dated = [
        (item, _own_day(item, calendar), lands_on)
        for lands_on, items in plan.by_day.items()
        for item in items
    ]
    dated.extend(
        (item, day, day)
        for day, items in plan.on_their_dates.items()
        for item in items
    )
    money_in: "list[_Credit]" = []
    for item, dated_on, held_from in dated:
        income, expense = sum_projected([item], plan.basis)
        if income - expense > ZERO:
            money_in.append(_Credit(
                dated_on=dated_on,
                held_from=held_from,
                amount=income - expense,
                transfer_id=(
                    item.transfer.id if isinstance(item, TransferLeg)
                    else None
                ),
            ))
    return money_in


@dataclass(frozen=True)
class NextCardPayment:
    """A card payment definition's next payment: its day and what it asks.

    Attributes:
        dated_on: The first day one of its rows still planned is dated on or
            after the pass's day.
        amount: What its rows dated that day ask together.
    """

    dated_on: date
    amount: Decimal


@dataclass(frozen=True)
class CardPayments:
    """What one account's worked-out card payments are priced at.

    Built for every account and costing nothing until asked: an account whose
    plan holds no worked-out row is asked only by a row outside the plan, and an
    account that is not a card never is.

    Attributes:
        card_id: The account.
        seed: Its running total's seed, before any worked-out row.
        steps: Its running total's steps, before any worked-out row.
        walk: Its walk.
        plan: Its plan.
        calendar: The owner's pay calendar.
        corrections: Its true-ups' corrections, the fold's own
            (:func:`~._assertions.assertion_corrections`).  No price reads
            them, the running total holding them already; the statements
            still to fall due read them for what a true-up lowered
            (:class:`~._statements_due.TrueUpDrop`).
    """

    card_id: int
    seed: Decimal
    steps: "list[tuple[date, Decimal]]"
    walk: CashLedgerWalk
    plan: _CashPlan
    calendar: PayCalendar
    corrections: "list[CashAnchorCorrection]"

    @cached_property
    def _terms(self) -> _CardTerms:
        """The card's terms, read only if a mode asks."""
        return _CardTerms(self.card_id)

    @cached_property
    def _ordered_rows(self) -> "list[_WorkedOutRow]":
        """The plan's worked-out rows in the order they are priced."""
        return sorted(
            self.plan.worked_out,
            key=lambda row: (row.dated_on, row.leg.transfer.id),
        )

    @cached_property
    def _others(self) -> "list[_Credit]":
        """Every credit that is not a worked-out row of the plan."""
        return (
            _recorded_credits(self.walk, self.calendar)
            + _planned_credits(self.plan, self.calendar)
        )

    @cached_property
    def _priced(self) -> "dict[int, _Credit]":
        """Each worked-out row as the credit its price makes, by transfer id.

        In date order, each row joining what the next one reads.
        """
        priced: "dict[int, _Credit]" = {}
        for row in self._ordered_rows:
            transfer = row.leg.transfer
            priced[transfer.id] = _Credit(
                dated_on=row.dated_on,
                held_from=row.lands_on,
                amount=self._price(
                    self._row_payment(transfer, row.dated_on, row.lands_on),
                    list(priced.values()),
                ),
                transfer_id=transfer.id,
            )
        return priced

    def _row_payment(self, xfer: Transfer, dated_on: date, lands_on: date) -> _Payment:
        """Return the payment one worked-out row is, as the rule reads it.

        Args:
            xfer: The row, whose definition names the mode and the repeat.
            dated_on: The row's dated day.
            lands_on: The day it joins the card's running total.

        Returns:
            The :class:`_Payment`.  The latest date money can carry and still
            shrink it is the last day of its paycheck for an each-payday row,
            and *dated_on* for any other (the module docstring).

        Raises:
            RuntimeError: An each-payday row names a pay period the calendar
                does not hold.
        """
        on_paydays = _repeats_on_paydays(xfer)
        return _Payment(
            mode=ref_cache.card_payment_mode_member(
                xfer.template.card_payment_settings.mode_id,
            ),
            dated_on=dated_on,
            lands_on=lands_on,
            on_paydays=on_paydays,
            counts_to=(
                self.calendar.require_period(FiledRow.for_row(xfer)).end_date
                if on_paydays else dated_on
            ),
            transfer_id=xfer.id,
        )

    def _last_true_up(self, day: date) -> date:
        """Return the last day the card's balance was stated, by *day*.

        Args:
            day: The latest day it can be.

        Returns:
            That day, the books' opening among them; ``date.min`` with none.
        """
        return max(
            (
                fact.observed_on for fact in self.walk.anchor_facts
                if fact.observed_on <= day
            ),
            default=date.min,
        )

    def _owed_without(
        self, own: "int | None", day: date, priced: "list[_Credit]",
    ) -> Decimal:
        """Return what the card owes at the end of *day*, a payment's own money out.

        Args:
            own: The payment's :attr:`_Payment.transfer_id`, whose recorded
                money is taken back out.
            day: The day.
            priced: The worked-out rows already priced.

        Returns:
            What is owed, negative for a card in credit.
        """
        held = sample_cumulative(self.seed, self.steps, [day])[day] + sum(
            (credit.amount for credit in priced if credit.held_from <= day),
            ZERO,
        )
        own_money_inside = sum(
            (
                credit.amount for credit in self._others
                if _is_own(credit, own) and credit.held_from <= day
            ),
            ZERO,
        )
        return owed(held) + own_money_inside

    def _others_than(
        self, own: "int | None", priced: "list[_Credit]",
    ) -> "list[_Credit]":
        """Return every credit a payment may count: all but its own money.

        Args:
            own: The payment's :attr:`_Payment.transfer_id`.
            priced: The worked-out rows already priced.

        Returns:
            The credits.
        """
        return [
            credit for credit in self._others + priced
            if not _is_own(credit, own)
        ]

    def _owed_by_date(
        self,
        own: "int | None",
        day: date,
        others: "list[_Credit]",
        priced: "list[_Credit]",
    ) -> Decimal:
        """Return what the card owes on the rule's day, by date: A before its figure.

        What :meth:`_owed_without` holds at the end of *day*, less the money
        dated by then that it does not hold yet (the module docstring's A).

        Args:
            own: The payment's :attr:`_Payment.transfer_id`.
            day: The rule's day.
            others: The credits the payment may count (:meth:`_others_than`).
            priced: The worked-out rows already priced.

        Returns:
            What is owed, negative for a card in credit.
        """
        return self._owed_without(own, day, priced) - _money_coming(others, day, day)

    def _price(self, payment: _Payment, priced: "list[_Credit]") -> Decimal:
        """Return ``max(0, min(A - X, B - Y))`` for one payment (the module docstring).

        Args:
            payment: The payment.
            priced: The worked-out rows the rule may already count.

        Returns:
            The price, never negative.

        Raises:
            AmountUnresolvable: A mode that reads a statement, on a card with
                no terms.
        """
        rule = _MODE_RULES[payment.mode]
        valued_on = rule.valued_on(payment.on_paydays, payment.dated_on, self._terms)
        others = self._others_than(payment.transfer_id, priced)
        asked = rule.figure(
            self._owed_by_date(payment.transfer_id, valued_on, others, priced),
            valued_on, self._terms,
        ) - _counted_after(others, valued_on, payment.counts_to)

        before_landing = payment.lands_on - _ONE_DAY
        restated_on = self._last_true_up(before_landing)
        left_from = max(valued_on, restated_on)
        left_now = self._owed_without(
            payment.transfer_id, left_from, priced,
        ) - _money_coming(
            others, left_from, max(payment.counts_to, before_landing),
        )
        return max(_ZERO_MONEY, min(asked, left_now))

    def statements_to_fall_due(self, on: date) -> "list[StatementToFallDue]":
        """Return the card's statements falling due from *on* to the horizon.

        In due-date order, each its due date's (the module docstring): two
        statements due on one day are one, the later holding the earlier's
        balance (:meth:`~app.services.card_statement.DueDateSchedule.on_or_after`).
        What is still to pay of each is the rule's for a payment dated its due
        date, so a scheduled payment on that date and this answer cannot
        disagree.

        Args:
            on: The first day a statement can fall due and be listed: the
                pass's day.

        Returns:
            The :class:`StatementToFallDue` list; empty for a dormant card,
            which has no statements, and for an owner with no saved paycheck,
            whose plan holds no row.
        """
        schedule = due_dates_of(self._terms.loaded)
        horizon = self.calendar.horizon()
        if schedule is None or horizon is None:
            return []
        priced = list(self._priced.values())
        return [
            self._statement_due_on(due_on, on, priced)
            for due_on in takewhile(
                lambda due_on: due_on <= horizon, schedule.on_or_after(on),
            )
        ]

    def _statement_due_on(
        self, due_on: date, on: date, priced: "list[_Credit]",
    ) -> StatementToFallDue:
        """Return the statement a payment dated *due_on* pays, against the plan.

        Args:
            due_on: One of the card's due dates, on or after *on*.
            on: The pass's day, which the asked payment lands after (ruling
                R-G).
            priced: Every worked-out row, priced.

        Returns:
            The :class:`StatementToFallDue`.
        """
        valued_on = _end_of_the_statement(False, due_on, self._terms)
        lands_on = _landing_day(due_on, on)
        others = self._others_than(None, priced)
        balance = self._owed_by_date(None, valued_on, others, priced)
        return StatementToFallDue(
            closes=valued_on + _ONE_DAY,
            due_on=due_on,
            balance=balance,
            minimum=_MODE_RULES[CardPaymentModeEnum.MINIMUM_PAYMENT].figure(
                balance, valued_on, self._terms,
            ),
            paid_by_due_date=_counted_after(others, valued_on, due_on),
            still_to_pay={
                mode: self._price(
                    _Payment(
                        mode=mode, dated_on=due_on, lands_on=lands_on,
                        on_paydays=False, counts_to=due_on, transfer_id=None,
                    ),
                    priced,
                )
                for mode in CardPaymentModeEnum
            },
            lowered_by_true_ups=self._lowered_between(valued_on, lands_on),
        )

    def _lowered_between(
        self, valued_on: date, lands_on: date,
    ) -> "TrueUpDrop | None":
        """Return what the true-ups the rule reads after *valued_on* lowered the card, together.

        Rulings plan#4159 and plan#4178 (the module docstring).  The window is
        the rule's own: after the statement's balance was taken, and by the day
        before the asked payment lands, the last day ``_price`` reads a true-up
        for it.  The corrections in it are added up, so a typo a later true-up
        fixes, or a charge that posts after one, lowers nothing.  A
        correction's delta is in the held sign, so what the card owes moved by
        ``owed`` of their sum, the one sign flip; together they lowered it when
        that is negative.

        Args:
            valued_on: The day the statement's balance is taken at.
            lands_on: The day a payment asked of its due date lands (ruling
                R-G).

        Returns:
            The :class:`~._statements_due.TrueUpDrop`, dated the latest
            true-up in the window; ``None`` when there is none, or together
            they did not lower the card.
        """
        window = [
            correction for correction in self.corrections
            if valued_on < correction.observed_on <= lands_on - _ONE_DAY
        ]
        moved = owed(sum((correction.delta for correction in window), ZERO))
        if not window or moved >= ZERO:
            return None
        return TrueUpDrop(on=window[-1].observed_on, by=-moved)

    def with_prices(self, day_nets: "dict[date, Decimal]") -> "dict[date, Decimal]":
        """Return *day_nets* with each worked-out row's price on its landing day.

        Args:
            day_nets: The plan's nets without worked-out rows.

        Returns:
            A new mapping; *day_nets* is left as it was.
        """
        merged = dict(day_nets)
        for credit in self._priced.values():
            merged[credit.held_from] = (
                merged.get(credit.held_from, _ZERO_MONEY) + credit.amount
            )
        return merged

    def price_of(self, xfer: Transfer) -> Decimal:
        """Return what the worked-out payment *xfer* is priced at.

        Args:
            xfer: The row, on any status and deleted or not.

        Returns:
            The price.

        Raises:
            AmountUnresolvable: A mode that reads a statement, on a card with
                no terms.
            RuntimeError: A row outside the plan names a pay period the
                calendar does not hold.
        """
        if xfer.id in self._priced:
            return self._priced[xfer.id].amount
        period = self.calendar.require_period(FiledRow.for_row(xfer))
        dated_on = period.attribution_day(xfer.due_date)
        return self._price(
            self._row_payment(xfer, dated_on, dated_on),
            list(self._priced.values()),
        )

    def next_payment(self, template_id: int, on: date) -> "NextCardPayment | None":
        """Return a definition's next payment: its first day on or after *on*.

        **The one answer the Recurring page reads for both its Next and Amount
        columns** (plan tasks plan#3700 and plan#3894), so the two cannot name
        different rows: the first day one of the definition's rows still planned
        is dated on or after *on*, and what its rows dated that day ask together,
        each read as every reader reads it -- a worked-out row at the card's
        figure, a row typed over at its own.  Two rows on one day are one payment
        that day (a row carried into a paycheck that holds another, plan#3734).

        **A row dated before *on* and still unmarked is not next**, whatever it
        reads: its money is the grid's to show.  The earliest worked-out row in
        the plan answered here until plan#3700, so an unmarked $0.00 row (none
        can be marked Paid) held the figure at $0.00 while the next one asked
        $800, and a row typed over was passed by.  A cancelled or settled row is
        not in the plan, so the next is the row after it.  The page's Next date
        came from the repeat's schedule until plan#3894 and named the cancelled
        row's day beside the row after's figure.

        Args:
            template_id: The definition.
            on: The first day a row can be dated and be next: the pass's day.

        Returns:
            The :class:`NextCardPayment`, or ``None`` with no row dated then.
        """
        by_day: "dict[date, Decimal]" = {}
        for item in self.plan.rows:
            if not (
                isinstance(item, TransferLeg)
                and item.transfer.transfer_template_id == template_id
            ):
                continue
            dated_on = _planned_day(item, self.calendar)
            if dated_on >= on:
                by_day[dated_on] = by_day.get(dated_on, _ZERO_MONEY) + self._figure(item)
        if not by_day:
            return None
        first = min(by_day)
        return NextCardPayment(dated_on=first, amount=by_day[first])

    def _figure(self, leg: TransferLeg) -> Decimal:
        """Return what one of the card's planned payment rows asks, as every reader reads it.

        Args:
            leg: The card's side of a planned transfer into it.

        Returns:
            The card's figure for a worked-out row; for a row typed over, its own,
            valued as :func:`_planned_credits` values one.
        """
        transfer_id = leg.transfer.id
        if transfer_id in self._priced:
            return self._priced[transfer_id].amount
        income, expense = sum_projected([leg], self.plan.basis)
        return income - expense
