"""Balance-at-T seam -- a card's worked-out payment, priced inside its balance.

Plan step ``credit_card:CC-6``, rulings **R-CC22** (the rule) and ruling#2666 (the
three amounts).  A worked-out payment stores no figure (ruling#2667); this module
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
  same (the date decides the statement, ruling#2910), so the minimum is
  worked out as if it were held.
* **X** is every other transfer or credit into the card that the row counts,
  dated after the rule's day and not yet inside A: placed and unpaid, or paid
  later.  For the minimum, payments alone (ruling#4258): a refund or a
  redemption lowers what is owed, so it is inside A dated by the close and in
  the ceiling after it, but it is no payment, and a minimum is met by a
  payment.  So $800 owed at the close, a $25.00 minimum and a $50 refund
  after it ask $25.00; a refund that clears the card asks nothing.
* **B - Y is the ceiling, what is left now of what this row pays**
  (ruling#2887: "The scheduled payment always covers what the balance is now").
  **B** is what the card owes on the rule's day, or at the last true-up before
  the row lands if that is later, because a true-up restates the balance.
  **Y** is the money the row counts, or dated by the day before it lands, that is
  not yet inside B.

**A charge made after B's day is no part of the ceiling**: it is a later row's to
pay, because each purchase has its own due date (ruling#2888).  So a later
charge cannot lift a row back up to its statement.

**An unmarked row dated by that true-up is inside it, in the fold itself**, because
a balance read off the website already holds money sent and not yet marked
(:func:`~._cash_plan._day_it_counts_from`), so A and B read one figure and the rule
carries no exception for it.  A purchase nobody has seen post, in flight or put on
the card by Credit and not ticked, is on top of it, in the
fold itself too (ruling#5060 and ruling#5061), so the row pays it: $250 trued up
Jan 20 and $55 bought by then ask $305.  A row this rule has priced stays outside: its figure
was worked out from that true-up, and the money is still to leave, so the next row
reads it.

**Past the last saved paycheck the walk goes on** (task#4526,
ruling#4547): each occurrence the payment's definition owes there, which no row
answers, is priced by this rule after the plan's rows, in date order, off the
running total extended by the card's estimated bills and credits
(:meth:`CardPayments.priced_after_the_plan`, :mod:`._card_estimate`).  A row
and an occurrence are one payment to the rule, built one way
(:func:`~._card_payment_rule._payment_of`).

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
a purchase the one that pays it off (ruling#2910), whichever paycheck the
purchase's row sits in.  An each-payday row dated after its paycheck ends, which a
scheduled payment moved there and kept through a switch to paydays is, counts money
dated by its own day as well (:func:`~._card_payment_rule._payment_of`).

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
row paid early counts from the day the money arrived, for the same reason.  Its
row's date is the one date the row carries, unclamped, planned or marked
(:func:`~._cash_plan.dated_on_a_card`, ruling#4823), and a planned row's
money never lands on the card before it, so a payment into the card dated outside
its paycheck pays the same statement unmarked, typed over and marked.  A
refund under an expense row is dated the day it was made, in flight or posted: the
row it came back to was budgeted for something else, so that row's date says nothing
about it.  In flight it joins the balance the day it was made, like any swipe on a
card, and comes on top of a balance typed since (ruling#5060); posted, it joins
the day it posted.  So a row reads it alike in flight and posted after a true-up,
and differently only once it has posted by one, which then holds it (ruling R-FL).
A refund planned as money coming in and Received into the card comes on top the same
way until it is ticked (ruling#5061).

**A card's statements still to fall due are the rule asked of their due dates**
(task#2681, ruling#4116, ruling#4117 and ruling#4118):
:meth:`CardPayments.statements_to_fall_due` prices, for each due date from the
pass's day on, the three amounts a payment dated that day would ask, by the rule
above and nothing else, so a warning and a scheduled payment read one figure.
That payment is no row (:class:`_Payment`): it repeats on no payday, has no money
of its own, and lands where ruling R-G lands a row dated that day
(:func:`app.utils.plan_landing.landing_day`), so on a due date that is the
pass's own day it lands the next day and sees a true-up dated that day, as a
scheduled row does.
**The saved horizon bounds them**
(:meth:`~app.services.pay_calendar.PayCalendar.horizon`), because each is a
warning offering a payment to plan (ruling#4116), and a payment can be
planned only into a saved paycheck (``card_statement_payment``): a statement
falling due later would offer nothing, and the list has no last day of its own
to read to (ruling#4036).  *The reason read "the plan holds no row past
it" until task#4526*, which the card's payments past the last saved
paycheck made untrue (:mod:`._card_estimate`).  Each names the first payment
into the card after its due date, saved or estimated (ruling#4546 and
ruling#4556): the plan's to the last saved paycheck, then the card's walk past
it, which the card's fold holds and hands in
(:meth:`~._card_estimate.CardEstimate.payments_after`).  Close order is not
date order under a change of terms, so each
date's statement is the one a payment on it pays
(:func:`app.services.card_statement.close_of_statement_paid_on`), the same as a
scheduled row's: close 20 due 19, then close 5 due 6 from Mar 1, and Mar 19 pays
the Mar 5 statement, which holds all of Feb 20's, so that statement is listed
under Mar 6 and Mar 19 both.

**What a statement offers to pay is what pays it in full** (task#4185,
ruling#4195): :meth:`CardPayments.choices_toward`.  A payment planned
toward a statement is money into the card like any other, so each worked-out
row that counts it drops by as much (R-CC22), and a figure still to pay would
plan less than its label says.  So each amount is offered at the least one-time
payment dated the due date that, once planned, leaves that amount's figure at
$0.00, the card's own rows priced again around it.  Close 5 due 27, $800 bought
Jan 3, the minimum scheduled on each due date: $775.00 of the statement is left,
the $25.00 row paying the rest, but planned, $775 drops that row to $0.00, so
the statement balance is offered at $800.00.  Payoff rows each payday and $500
sent dated Jan 28 in Jan 16's paycheck: Jan 16's row is $300.00 and $500.00 is
left, but a payment dated Jan 27 is in that paycheck too, so that row drops,
and the statement balance is offered at $800.00.  An offer above what is left
says by how much, which only the card's own rows paying less can make
(task#4189): $25.00 in the first example, $300.00 in the second.  And where
less of a statement is owed now than is left of its minimum (a true-up or a
refund after its close), the minimum's offer is what meets it.  **A second press cannot
plan twice**: two payments
dated one day count as one of their sum, so planning any amount lowers each
figure offered by as much, to $0.00 at the least, and a page
drawn before it is stale (:mod:`app.services.card_statement_payment`).  **A
due date whose balance is already stated offers nothing**: a payment dated by
the card's last true-up is inside that figure (ruling#2963,
:func:`~._cash_plan._held_by_a_true_up`), so one planned for a statement due on
the day of a true-up would pay none of it.

**A true-up after a statement's balance was taken leaves its minimum**
(ruling#4159): it restates what the card owes, which B reads, but not what the
statement held, which A reads, so a minimum stands until a payment is recorded,
for a scheduled minimum row and this answer alike.  A drop the records do not
explain could be a payment made on the card's website and not recorded, or a
statement entered too high, and the app cannot tell which.  So each statement
names what the true-ups the rule reads after its balance was taken lowered the
card by, added up (ruling#4178), as of the latest: the fold's own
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

Nothing here reads or writes the stored ledger (step#2516): the figures are the
fold's own.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property, partial
from itertools import takewhile

from app.enums import CardPaymentModeEnum
from app.models.transfer import Transfer
from app.services.card_statement import due_date_for
from app.services.card_terms import due_dates_of
from app.services.cash_ledger import CashLedgerWalk
from app.services.liability_sign import owed
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_legs import TransferLeg, transfer_side_leg
from app.utils.money import ZERO
from app.utils.plan_landing import landing_day

from ._assertions import CashAnchorCorrection
from ._card_credits import (
    _counted_after,
    _Credit,
    _first_day_of,
    _first_paid_after,
    _is_own,
    _money_coming,
    _payments_apart,
    _planned_credits,
    _recorded_credits,
)
from ._card_payment_rule import (
    _MODE_RULES,
    _asked_of,
    _CardTerms,
    _end_of_the_statement,
    _Payment,
    _payment_of,
)
from ._cash_plan import (
    _CashPlan,
    _held_by_a_true_up,
    _stated_through,
    _WorkedOutRow,
    dated_on_a_card,
)
from ._fold import sample_cumulative
from ._least_payment import _least_payment_paying_it
from ._statements_due import (
    _CHOICE_ORDER,
    NextCardPayment,
    PaidWith,
    StatementChoices,
    StatementToFallDue,
    TrueUpDrop,
)

_ONE_DAY = timedelta(days=1)
_ZERO_MONEY = Decimal("0.00")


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
        return self._rows_priced(self._ordered_rows, [])

    def _rows_priced(
        self, rows: "list[_WorkedOutRow]", planned: "list[_Credit]",
    ) -> "dict[int, _Credit]":
        """Return *rows* priced in date order, each joining what the next one reads.

        Args:
            rows: Worked-out rows, in :attr:`_ordered_rows`' order.
            planned: Money planned beside the plan, which every row reads as
                it reads the plan's own: held from its landing day, counted by
                its date (:meth:`_left_once_planned`).  None for the plan as
                it stands.

        Returns:
            Each row as the credit its price makes, by transfer id.
        """
        return {
            credit.transfer_id: credit
            for credit in self._in_date_order(
                [
                    self._row_payment(row.leg.transfer, row.dated_on, row.lands_on)
                    for row in rows
                ],
                planned,
            )
        }

    def priced_after_the_plan(
        self,
        payments: "list[_Payment]",
        beside: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]",
    ) -> "list[_Credit]":
        """Return *payments*, dated after every row of the plan, priced in date order.

        The card's payments past the last saved paycheck (task#4526,
        ruling#4547, :mod:`._card_estimate`): the one walk on the card's
        balance goes on from the plan's own rows, each priced row joining what
        the next one reads, by the loop that prices those rows.

        Args:
            payments: The occurrences no row answers, in date order, each
                dated after every worked-out row of the plan.
            beside: The money into the card the estimate brings, held from
                its landing day and counted by its date, as money planned
                beside the plan is (:meth:`_rows_priced`).
            debits: The estimate's money out of the card, each ``(the day it
                lands, its signed amount)``.

        Returns:
            Each payment as the credit its price makes, in *payments*' order.
        """
        return self._in_date_order(
            payments, [*self._priced.values(), *beside], debits,
        )

    def _in_date_order(
        self,
        payments: "list[_Payment]",
        beside: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]" = (),
    ) -> "list[_Credit]":
        """Return *payments* priced in their order, each joining what the next one reads.

        The one loop (the module docstring's date order) for the plan's rows
        (:meth:`_rows_priced`) and for the occurrences after them
        (:meth:`priced_after_the_plan`).

        Args:
            payments: The payments, in date order.
            beside: Money every payment reads besides the ones priced here:
                held from its landing day, counted by its date.
            debits: Money out of the card the running total does not hold,
                each ``(the day it lands, its signed amount)``.

        Returns:
            Each payment as the credit its price makes, in *payments*' order.
        """
        priced: "list[_Credit]" = []
        for payment in payments:
            priced.append(_Credit(
                dated_on=payment.dated_on,
                held_from=payment.lands_on,
                amount=self._price(payment, [*priced, *beside], debits),
                transfer_id=payment.transfer_id,
                is_payment=True,
            ))
        return priced

    def _row_payment(self, xfer: Transfer, dated_on: date, lands_on: date) -> _Payment:
        """Return the payment one worked-out row is, as the rule reads it.

        Args:
            xfer: The row, whose definition names the mode and the repeat.
            dated_on: The row's dated day.
            lands_on: The day it joins the card's running total.

        Returns:
            The :class:`_Payment` (:func:`_payment_of`), read off the row's
            definition and the paycheck it is filed in.

        Raises:
            RuntimeError: The row names a pay period the calendar does not
                hold.
        """
        return _payment_of(
            xfer.template,
            self.calendar.require_period(FiledRow.for_row(xfer)),
            dated_on=dated_on, lands_on=lands_on, transfer_id=xfer.id,
        )

    def _last_true_up(self, day: date) -> date:
        """Return the last day the card's balance was stated, by *day*.

        Args:
            day: The latest day it can be.

        Returns:
            That day, the account's first statement among them, on the day it
            was stated for (never ``budget.account_openings``' day, which a
            restated opening moves); ``date.min`` with none.
        """
        return max(
            (
                fact.observed_on for fact in self.walk.anchor_facts
                if fact.observed_on <= day
            ),
            default=date.min,
        )

    def _owed_without(
        self,
        own: "int | None",
        day: date,
        priced: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]",
    ) -> Decimal:
        """Return what the card owes at the end of *day*, a payment's own money out.

        Args:
            own: The payment's :attr:`_Payment.transfer_id`, whose recorded
                money is taken back out.
            day: The day.
            priced: The worked-out rows already priced.
            debits: Money out of the card the running total does not hold,
                each ``(the day it lands, its signed amount)``.

        Returns:
            What is owed, negative for a card in credit.
        """
        held = sample_cumulative(self.seed, self.steps, [day])[day] + sum(
            (credit.amount for credit in priced if credit.held_from <= day),
            ZERO,
        ) + sum((amount for lands_on, amount in debits if lands_on <= day), ZERO)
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
        debits: "Sequence[tuple[date, Decimal]]",
    ) -> Decimal:
        """Return what the card owes on the rule's day, by date: A before its figure.

        What :meth:`_owed_without` holds at the end of *day*, less the money
        dated by then that it does not hold yet (the module docstring's A).

        Args:
            own: The payment's :attr:`_Payment.transfer_id`.
            day: The rule's day.
            others: The credits the payment may count (:meth:`_others_than`).
            priced: The worked-out rows already priced.
            debits: See :meth:`_owed_without`.

        Returns:
            What is owed, negative for a card in credit.
        """
        return self._owed_without(own, day, priced, debits) - _money_coming(
            others, day, day,
        )

    def _price(
        self,
        payment: _Payment,
        priced: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]" = (),
    ) -> Decimal:
        """Return ``max(0, min(A - X, B - Y))`` for one payment (the module docstring).

        Args:
            payment: The payment.
            priced: The worked-out rows the rule may already count, and any
                money planned beside the plan (:meth:`_rows_priced`): each is
                held from its landing day and counted by its date.
            debits: Money out of the card the running total does not hold:
                past the last saved paycheck, the estimate's
                (:meth:`priced_after_the_plan`); none for the plan.

        Returns:
            The price, never negative.

        Raises:
            AmountUnresolvable: A mode that reads a statement, on a card with
                no terms.
        """
        rule = _MODE_RULES[payment.mode]
        valued_on = rule.valued_on(payment.on_paydays, payment.dated_on, self._terms)
        others = self._others_than(payment.transfer_id, priced)
        counted = _payments_apart(others)[0] if rule.payments_only else others
        asked = rule.figure(
            self._owed_by_date(
                payment.transfer_id, valued_on, others, priced, debits,
            ),
            valued_on, self._terms,
        ) - _counted_after(counted, valued_on, payment.counts_to)

        before_landing = payment.lands_on - _ONE_DAY
        restated_on = self._last_true_up(before_landing)
        left_from = max(valued_on, restated_on)
        left_now = self._owed_without(
            payment.transfer_id, left_from, priced, debits,
        ) - _money_coming(
            others, left_from, max(payment.counts_to, before_landing),
        )
        return max(_ZERO_MONEY, min(asked, left_now))

    def statements_to_fall_due(
        self, on: date, estimated_after: "Callable[[date], list[_Credit]]",
    ) -> "list[StatementToFallDue]":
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
            estimated_after: The card's payments past the last saved paycheck
                dated after a due date, as far as a statement's warning reads
                them (:meth:`~._card_estimate.CardEstimate.payments_after`,
                ruling#4546 and ruling#4556).  Handed in, because the
                walk that prices them is held by the card's fold and imports
                this module.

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
            self._statement_due_on(due_on, on, priced, estimated_after(due_on))
            for due_on in takewhile(
                lambda due_on: due_on <= horizon, schedule.on_or_after(on),
            )
        ]

    def statement_closed_on(
        self,
        closes: date,
        on: date,
        estimated_after: "Callable[[date], list[_Credit]]",
    ) -> StatementToFallDue:
        """Return the statement that closed on *closes*, asked of its own due date.

        The card's page states its latest statement, closed on or before the
        pass's day, until the next one closes (ruling#5543, step#1035), and
        :meth:`statements_to_fall_due` lists it only until its due date.  So
        this prices that one statement by the same body
        (:meth:`_statement_closing`), asked of its own due date
        (:func:`app.services.card_statement.due_date_for`), whether that date
        has passed or not: past, a payment asked of it lands tomorrow (ruling
        R-G), so what is still to pay of it is what the money in since its
        close has not paid, late payments included; and what was left at its
        due date's end says whether its minimum was met and grace kept
        (ruling#5785).

        **A statement is named by its close here, never by a due date**,
        because the two part under a change of terms that cuts a cycle: close
        20 due 15, then close 5 from Mar 1, and the Feb 20 and Mar 5
        statements both fall due Mar 15, where the listing names Mar 5 alone
        (:meth:`~app.services.card_statement.DueDateSchedule.on_or_after`).
        Its balance, minimum, payments and true-ups are then its own, and what
        is still to pay by Mar 15 is the rule's for a payment dated that day,
        which pays the Mar 5 statement holding it
        (:func:`app.services.card_statement.close_of_statement_paid_on`).

        Args:
            closes: A close date of the card's, on or before *on*.
            on: The pass's day.
            estimated_after: As for :meth:`statements_to_fall_due`.

        Returns:
            The :class:`StatementToFallDue`, its :attr:`~StatementToFallDue.due_on`
            the statement's own due date.

        Raises:
            AmountUnresolvable: The card has no terms, so no statement.
        """
        due_on = due_date_for(self._terms.versions, closes)
        return self._statement_closing(
            closes - _ONE_DAY, due_on, on,
            list(self._priced.values()), estimated_after(due_on),
        )

    def _statement_due_on(
        self,
        due_on: date,
        on: date,
        priced: "list[_Credit]",
        estimated: "list[_Credit]",
    ) -> StatementToFallDue:
        """Return the statement a payment dated *due_on* pays, against the plan.

        Args:
            due_on: One of the card's due dates, on or after *on*.
            on: The pass's day, which the asked payment lands after (ruling
                R-G).
            priced: Every worked-out row, priced.
            estimated: The card's payments past the last saved paycheck dated
                after *due_on*, as far as its warning reads them, which its
                next payment reads after the plan's.

        Returns:
            The :class:`StatementToFallDue`.
        """
        return self._statement_closing(
            _end_of_the_statement(False, due_on, self._terms),
            due_on, on, priced, estimated,
        )

    def _statement_closing(
        self,
        valued_on: date,
        due_on: date,
        on: date,
        priced: "list[_Credit]",
        estimated: "list[_Credit]",
    ) -> StatementToFallDue:
        """Return the statement whose balance is taken at the end of *valued_on*, by *due_on*.

        The one body both readers price a statement by: a due date's listing
        (:meth:`_statement_due_on`), whose statement is the one a payment dated
        it pays, and a statement named by its close
        (:meth:`statement_closed_on`).

        Args:
            valued_on: The day before the statement's close, whose end-of-day
                balance is its balance.
            due_on: The due date it is asked of.
            on: The pass's day, which the asked payment lands after (ruling
                R-G).
            priced: Every worked-out row, priced.
            estimated: The card's payments past the last saved paycheck dated
                after *due_on*, as far as its warning reads them, which its
                next payment reads after the plan's.

        Returns:
            The :class:`StatementToFallDue`.
        """
        lands_on = landing_day(due_on, on)
        others = self._others_than(None, priced)
        balance = self._owed_by_date(None, valued_on, others, priced, ())
        payments, rest = _payments_apart(others)
        still_to_pay = self._left_of(due_on, on, priced)
        return StatementToFallDue(
            closes=valued_on + _ONE_DAY,
            due_on=due_on,
            balance=balance,
            minimum=_MODE_RULES[CardPaymentModeEnum.MINIMUM_PAYMENT].figure(
                balance, valued_on, self._terms,
            ),
            paid_with=PaidWith(
                payments=_counted_after(payments, valued_on, due_on),
                credits=_counted_after(rest, valued_on, due_on),
                next_payment=_first_paid_after([*payments, *estimated], due_on),
            ),
            still_to_pay=still_to_pay,
            left_by_due_date=(
                still_to_pay if on <= due_on
                else self._left_of(due_on, due_on, priced)
            ),
            lowered_by_true_ups=self._lowered_between(valued_on, lands_on),
        )

    def _left_of(
        self, due_on: date, read_on: date, priced: "list[_Credit]",
    ) -> "dict[CardPaymentModeEnum, Decimal]":
        """Return what is left to pay by *due_on*, by amount, read on *read_on*.

        Each mode's figure for a payment dated *due_on* (:func:`_asked_of`),
        landing where ruling R-G lands it for a read on *read_on*: the
        statement's :attr:`~StatementToFallDue.still_to_pay` read on the
        pass's day, and its :attr:`~StatementToFallDue.left_by_due_date` read
        on its due date once that has passed (ruling#5785), where the
        payment lands the day after, so a true-up dated by then is read and
        money dated later is not.

        Args:
            due_on: The due date.
            read_on: The day it is read on.
            priced: Every worked-out row, priced.

        Returns:
            One figure per member, never negative.
        """
        return {
            mode: self._price(payment, priced)
            for mode, payment in _asked_of(due_on, read_on).items()
        }

    def choices_toward(
        self, statement: StatementToFallDue, on: date,
    ) -> StatementChoices:
        """Return what the owner can plan toward *statement*.

        task#4185, ruling#4195 (the module docstring): each amount
        left to pay is offered at the least one-time payment dated its due
        date that, once planned, leaves that amount's figure at ``0.00``
        (:func:`_least_payment_paying_it`), the card's own rows priced again
        around it (:meth:`_left_once_planned`).  What is left as the plan
        stands is the statement's own, read once
        (:meth:`statements_to_fall_due`), never worked out again here.

        Args:
            statement: One of the statements :meth:`statements_to_fall_due`
                listed for this pass.
            on: The pass's day, which a payment dated the due date lands after
                (ruling R-G).

        Returns:
            The :class:`StatementChoices`: nothing offered on a due date whose
            balance is already stated (ruling#2963, which no planned
            payment can pay any of), nor for a statement the plan pays in
            full.

        Raises:
            AmountUnresolvable: The card has no terms, so no statement.
        """
        if _held_by_a_true_up(statement.due_on, _stated_through(self.walk)):
            return StatementChoices(
                offered=(), due_date_stated=True, above_what_is_left={},
                enough_for_the_minimum=None,
            )
        if statement.shortfall is None:
            return StatementChoices(
                offered=(), due_date_stated=False, above_what_is_left={},
                enough_for_the_minimum=None,
            )
        asked = _asked_of(statement.due_on, on)
        offered = tuple(
            (
                mode,
                _least_payment_paying_it(
                    partial(self._left_once_planned, asked[mode]),
                ),
            )
            for mode in _CHOICE_ORDER
            if statement.still_to_pay[mode] > ZERO
        )
        figures = dict(offered)
        minimum = figures.get(CardPaymentModeEnum.MINIMUM_PAYMENT)
        return StatementChoices(
            offered=offered,
            due_date_stated=False,
            above_what_is_left={
                mode: figure - statement.still_to_pay[mode]
                for mode, figure in offered
                if figure > statement.still_to_pay[mode]
            },
            enough_for_the_minimum=(
                minimum
                if minimum is not None
                and minimum < statement.minimum - statement.paid_with.payments
                else None
            ),
        )

    def _left_once_planned(self, asked: _Payment, amount: Decimal) -> Decimal:
        """Return what *asked* prices at once *amount* is planned on its day.

        The payment the card's page plans (``card_statement_payment``) as the
        fold would read it: a transfer into the card dated *asked*'s due date,
        landing where *asked* does (ruling R-G, :func:`app.utils.plan_landing.landing_day`),
        and dated after the card's last true-up, which the caller has asked
        (:func:`~._cash_plan._held_by_a_true_up`), so it is no part of that
        figure.  Every worked-out row dated by that day is priced again around
        it, so a row that counts it drops as it would.  A row dated later
        cannot move *asked*'s figure: it is held after the last day the rule
        reads a balance for *asked* (the day before *asked* lands), and dated
        after the last day it counts money from (the due date), so it is left
        out rather than priced for nothing.

        Args:
            asked: A payment :func:`_asked_of` asks of a due date.
            amount: The one-time payment planned that day.

        Returns:
            What *asked* then prices at, never negative.
        """
        planned = [_Credit(
            dated_on=asked.dated_on, held_from=asked.lands_on, amount=amount,
            transfer_id=None, is_payment=True,
        )]
        priced = self._rows_priced(
            list(takewhile(
                lambda row: row.dated_on <= asked.dated_on, self._ordered_rows,
            )),
            planned,
        )
        return self._price(asked, [*priced.values(), *planned])

    def _lowered_between(
        self, valued_on: date, lands_on: date,
    ) -> "TrueUpDrop | None":
        """Return what the true-ups the rule reads after *valued_on* lowered the card, together.

        ruling#4159 and ruling#4178 (the module docstring).  The window is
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
        dated_on = dated_on_a_card(
            transfer_side_leg(xfer, is_income=True), self.calendar,
        )
        return self._price(
            self._row_payment(xfer, dated_on, dated_on),
            list(self._priced.values()),
        )

    def next_payment(self, template_id: int, on: date) -> NextCardPayment | None:
        """Return a definition's next payment: its first day on or after *on*.

        **The one answer the Recurring page reads for both its Next and Amount
        columns** (task#3700 and task#3894), so the two cannot name
        different rows: the first day one of the definition's rows still planned
        is dated on or after *on*, and what its rows dated that day ask together,
        each read as every reader reads it -- a worked-out row at the card's
        figure, a row typed over at its own.  Two rows on one day are one payment
        that day (two scheduled payments moved into one paycheck are each dated
        its first day, or today once it has started: ruling#4823).

        **A row dated before *on* and still unmarked is not next**, whatever it
        reads: its money is the grid's to show.  The earliest worked-out row in
        the plan answered here until task#3700, so an unmarked $0.00 row (none
        can be marked Paid) held the figure at $0.00 while the next one asked
        $800, and a row typed over was passed by.  A cancelled or settled row is
        not in the plan, so the next is the row after it.  The page's Next date
        came from the repeat's schedule until task#3894 and named the cancelled
        row's day beside the row after's figure.

        Args:
            template_id: The definition.
            on: The first day a row can be dated and be next: the pass's day.

        Returns:
            The :class:`NextCardPayment`, or ``None`` with no row dated then.
        """
        dated: "list[tuple[date, Decimal]]" = []
        for item in self.plan.rows:
            if not (
                isinstance(item, TransferLeg)
                and item.transfer.transfer_template_id == template_id
            ):
                continue
            dated_on = dated_on_a_card(item, self.calendar)
            if dated_on >= on:
                dated.append((dated_on, self._figure(item)))
        return _first_day_of(dated)

    def _figure(self, leg: TransferLeg) -> Decimal:
        """Return what one of the card's planned payment rows asks, as every reader reads it.

        Args:
            leg: The card's side of a planned transfer into it.

        Returns:
            The card's figure for a worked-out row; for a row typed over, its own,
            valued as :func:`~._card_credits._planned_credits` values one.
        """
        transfer_id = leg.transfer.id
        if transfer_id in self._priced:
            return self._priced[transfer_id].amount
        return self.plan.deltas[leg]
