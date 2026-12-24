"""Balance-at-T seam -- a card's worked-out payment, priced inside its balance.

Plan step ``credit_card:CC-6``, rulings **R-CC22** (the rule) and ruling#2666 (the
three amounts).  A worked-out payment stores no figure (ruling#2667); this module
works it out from the card's running total, so it is a balance producer and lives
in a private module of the seam (W9910).  Every reader reaches this one answer:
the amount model asks through :attr:`~app.services.cash_ledger.AmountBasis.card_payments`,
so checking's leg, the card's leg, the grid cell and the popover read one figure.

**The rule, stated once for all three amounts**:
``price = max(0, min(A - X, what is left now of what this row pays))``.

* **A** is what the card owes on the rule's day: at the end of the day before
  the row's day (:attr:`~app.enums.CardPaymentModeEnum.CARD_BALANCE`), or at the
  end of the day the statement the row pays closes on
  (:attr:`~app.enums.CardPaymentModeEnum.STATEMENT_BALANCE`), or that statement's
  minimum (:attr:`~app.enums.CardPaymentModeEnum.MINIMUM_PAYMENT`).
  Money dated by the rule's day and not yet held is on that statement all the
  same (the date decides the statement, ruling#2910), so the minimum is
  worked out as if it were held.
* **X** is every other transfer or credit into the card that the row counts,
  dated after the rule's day and not yet inside A: placed and unpaid, or paid
  later.  For the minimum, payments alone (ruling#4258): a refund or a
  redemption lowers what is owed, so it is inside A dated by the close and in
  the ceiling after it, but it is no payment, and a minimum is met by a
  payment.  So $800 owed at the close, a $25.00 minimum and a $50 refund
  after it ask $25.00; a refund that clears the card asks nothing.  A
  redemption the card makes by itself is such a credit too, worked out and
  never stored (ruling#5569, :attr:`CardPayments.redemptions`): $800 owed at the
  close and $25.00 redeemed by itself before the due date ask $775.00 of the
  statement balance, and still $25.00 of the minimum.
* **What is left now is the ceiling** (ruling#2887: "The scheduled payment always
  covers what the balance is now"), and it is asked of what the row pays:

  * *Everything on the card*: **B - Y**.  **B** is what the card owes on the
    rule's day, or at the last true-up before the row lands if that is later,
    because a true-up restates the balance.  **Y** is the money the row counts,
    or dated by the day before it lands, that is not yet inside B.
  * *A statement*, or its minimum: what the statement held, less Y since its
    close, less what the true-ups since, added up, have lowered the card by
    (:meth:`~._card_owed._CardOwed.left_of_statement`, step#6524).  $800 bought
    Jan 3 and $100 Jan 12, closed Jan 5: $600 typed Jan 20 is $300 less than the
    records, so $500 of the statement is left, and the $100 is not part of it.
    *It was B - Y for these too until then, and asked $600.*  For the statement
    balance this is never above A - X, so it is the price.

**A later charge is no part of the ceiling**: it is a later row's to pay, because
each purchase has its own due date (ruling#2888).  For everything on the card that
is a charge made after B's day, and for a statement one recorded after its close.
**One nobody recorded is known only by a true-up that raised the card**, and the
true-ups are added up (ruling#4178), since a rise can be a typo put right.  Alone it
is no part of the statement either; after a drop it takes back as much of it: $100
typed Jan 20 in the example above and $150 on Jan 25 leave $50 of the statement,
until the payment the drop was is recorded (step#6609).

**An unmarked row dated by that true-up is inside it, in the fold itself**, because
a balance read off the website already holds money sent and not yet marked
(:func:`~._cash_plan._day_it_counts_from`), so A and B read one figure and the rule
carries no exception for it.  A purchase nobody has seen post, in flight or put on
the card by Credit and not ticked, is on top of it, in the
fold itself too (ruling#5060 and ruling#5061), so a row for everything on the card
pays it: $250 trued up Jan 20 and $55 bought by then ask $305.  A row this rule has
priced stays outside: its figure was worked out from that true-up, and the money
is still to leave, so the next row reads it.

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
a payment dated the day after the close counts and one after the due date does not,
while one dated the closing day is inside the statement, which it lowers; an earlier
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
where a change of terms moves a due date or cuts a cycle: due the 27th, 22 days after
the close, then due the 15th, 26 days, from Jan 10, and Jan 27's row pays the Jan 5
statement though Jan 20 has closed since.  Due the 31st, 28 days, Jan 31 is itself a
close, and its row pays the statement before it, Jan 3's.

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

**Whether a statement was paid by a due date that has passed reads the day money
arrived instead** (finding#6106, ruling#5785): $800 dated Jan 27 and moved Jan 30
is off what is left now, but was not in by Jan 27, so its minimum was missed and
grace lost (:attr:`_Payment.by_arrival`).  A refund keeps the day it was made.
No price of a row reads it.  A worked-out row nobody has marked has no day it
arrived, and its price now reads the true-ups since, so it counts for what is known
to have gone by then (:mod:`._card_rows_known`, finding#6531).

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
scheduled row's: due the 19th, 27 days after the close, then due the 6th, 1 day,
from Mar 1, and Mar 19 pays the Mar 5 statement, which holds all of Feb 20's, so
that statement is listed under Mar 6 and Mar 19 both.

**What a statement offers to pay is what pays it in full** (task#4185,
ruling#4195): :meth:`CardPayments.choices_toward`.  A payment planned
toward a statement is money into the card like any other, so each worked-out
row that counts it drops by as much (R-CC22), and a figure still to pay would
plan less than its label says.  So each amount is offered at the least one-time
payment dated the due date that, once planned, leaves that amount's figure at
$0.00, the card's own rows priced again around it.  Closed Jan 5, due Jan 27, $800 bought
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
(ruling#4159): it restates what the card owes, which the ceiling reads, but not
what the statement held, which A reads, so a minimum stands until a payment is
recorded or less than it is left of the statement, for a scheduled minimum row
and this answer alike.  A drop the records do not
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
row has paid in full, though the page draws only a short one.  Closed Jan 5, due Jan 27,
$800 bought Jan 3, nothing paid, the card trued up to $300 on Jan 20: the Jan
5 statement still asks its $25.00 minimum, and names $500.00 lowered by Jan
20.  Trued up to $300 on Jan 10 and back to $800 on Jan 20, it names nothing.

**A row outside the plan answers too**, because a budget figure is asked of every
status (:func:`~app.services.cash_ledger.amounts_by_key`): by the same rule, its
own money taken out of A, X and the ceiling, so a settled row's plan is what the card
asked of it and not what is left after paying it.  It never lands, so its own
date stands in for the day it would land.

Nothing here reads or writes the stored ledger (step#2516): the figures are the
fold's own.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property, partial
from itertools import takewhile

from app.enums import CardPaymentModeEnum
from app.models.transfer import Transfer
from app.services.card_statement import due_date_for
from app.services.card_terms import due_dates_of
from app.services.cash_ledger import CashLedgerWalk
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_legs import transfer_side_leg
from app.utils.money import ZERO
from app.utils.plan_landing import landing_day

from ._assertions import CashAnchorCorrection
from ._card_credits import (
    _counted_after,
    _Credit,
    _first_paid_after,
    _money_coming,
    _payments_apart,
    _planned_credits,
    _recorded_credits,
)
from ._card_owed import _CardOwed
from ._card_payment_rows import rows_from
from ._card_payment_rule import (
    _MODE_RULES,
    _Answer,
    _asked_of,
    _CardTerms,
    _end_of_the_statement,
    _Payment,
    _payment_of,
    _PricedPayment,
)
from ._card_rewards import AutomaticRedemption
from ._card_rows_known import rows_known_by
from ._cash_plan import (
    _CashPlan,
    _held_by_a_true_up,
    _stated_through,
    _WorkedOutRow,
    dated_on_a_card,
)
from ._least_payment import _least_payment_paying_it
from ._statements_due import (
    _CHOICE_ORDER,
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

    **What the card holds before its worked-out rows** is the walk's opening
    equity (the running total's seed, read off :attr:`walk` rather than held
    twice) and :attr:`steps`, the card's automatic redemptions among them as every
    other line of its books is (task#6167).  :attr:`redemptions` names those
    again, as :attr:`walk` and :attr:`plan` name the other credits the steps
    hold: the rule counts a credit dated after its day, which the total on that day
    does not hold yet.

    Attributes:
        terms: The card's terms, read only if a mode asks, and shared with its
            cash back (:class:`~._card_payment_rule._CardTerms`).
        steps: Its running total's steps, before any worked-out row.
        walk: Its walk.
        plan: Its plan.
        calendar: The owner's pay calendar.
        corrections: Its true-ups' corrections, the fold's own
            (:func:`~._assertions.assertion_corrections`).  The running total
            is reset to each balance typed already, over the books with no
            automatic redemption too, whose own measure of them this is not
            (:func:`~._cash_fold._payments_unredeemed`); what is left of a
            statement reads them apart
            (:meth:`~._card_owed._CardOwed.left_of_statement`), and so does what
            a statement says true-ups lowered the card by
            (:class:`~._statements_due.TrueUpDrop`).
        redemptions: The automatic redemptions among :attr:`steps`
            (:meth:`~._card_rewards.RewardsWalk.in_the_books`), each a credit
            that is no payment, held from and dated by the day the card makes
            it (:meth:`~._card_rewards.AutomaticRedemption.as_credit`); none
            off a card and on a card redeemed by hand.
    """

    terms: _CardTerms
    steps: "list[tuple[date, Decimal]]"
    walk: CashLedgerWalk
    plan: _CashPlan
    calendar: PayCalendar
    corrections: "list[CashAnchorCorrection]"
    redemptions: "tuple[AutomaticRedemption, ...]"

    @cached_property
    def _ordered_rows(self) -> "list[_WorkedOutRow]":
        """The plan's worked-out rows in the order they are priced."""
        return sorted(
            self.plan.worked_out,
            key=lambda row: (row.dated_on, row.leg.transfer.id),
        )

    @cached_property
    def _others(self) -> "list[_Credit]":
        """Every credit that is not a worked-out row of the plan: the automatic redemptions too."""
        return (
            _recorded_credits(self.walk, self.calendar)
            + _planned_credits(self.plan, self.calendar)
            + [redemption.as_credit() for redemption in self.redemptions]
        )

    @cached_property
    def _owed(self) -> _CardOwed:
        """What the card owes by day, before its worked-out rows and with those priced so far."""
        return _CardOwed(
            walk=self.walk, steps=self.steps, others=self._others,
            corrections=self.corrections,
        )

    @cached_property
    def priced_rows(self) -> "list[_PricedPayment]":
        """The plan's worked-out rows priced in date order, each joining what the next reads."""
        return self._rows_priced(self._ordered_rows, [])

    @cached_property
    def _priced(self) -> "dict[int, _Credit]":
        """Each worked-out row as the credit its price makes, by transfer id."""
        return {row.credit.transfer_id: row.credit for row in self.priced_rows}

    def _rows_priced(
        self, rows: "list[_WorkedOutRow]", planned: "list[_Credit]",
    ) -> "list[_PricedPayment]":
        """Return *rows* priced in date order, each joining what the next one reads.

        Args:
            rows: Worked-out rows, in :attr:`_ordered_rows`' order.
            planned: Money planned beside the plan, which every row reads as
                it reads the plan's own: held from its landing day, counted by
                its date (:meth:`_left_once_planned`).  None for the plan as
                it stands.

        Returns:
            Each row priced, in *rows*' order.
        """
        return self._in_date_order(
            [
                self._row_payment(row.leg.transfer, row.dated_on, row.lands_on)
                for row in rows
            ],
            planned,
        )

    def _rows_dated_by(self, day: date) -> "list[_WorkedOutRow]":
        """Return the worked-out rows dated by *day*, in :attr:`_ordered_rows`' order."""
        return list(takewhile(lambda row: row.dated_on <= day, self._ordered_rows))

    def _rows_known_by(self, day: date) -> "list[_Credit]":
        """Return every worked-out row, those dated by *day* as the end of it knew them.

        What each counts for is :func:`~._card_rows_known.rows_known_by`'s to
        say; this prices them for it as *day* knew them.  Each lands the day
        after, so it reads no true-up and no money after *day*
        (:meth:`_payment_known_by`).

        Args:
            day: The day: a due date that has passed, or a day of a cycle.

        Returns:
            One credit per worked-out row.
        """
        return rows_known_by(
            day, list(self._priced.values()), self.corrections,
            lambda: [
                each.credit for each in self._in_date_order(
                    [self._payment_known_by(row, day) for row in self._rows_dated_by(day)],
                    [],
                )
            ],
        )

    def _payment_known_by(self, row: _WorkedOutRow, day: date) -> _Payment:
        """Return *row*'s payment as the end of *day* knew it: landing the day after.

        Args:
            row: A worked-out row dated by *day*.
            day: The day.

        Returns:
            The :class:`_Payment`, counting money dated by *day* alone.
        """
        payment = self._row_payment(row.leg.transfer, row.dated_on, day + _ONE_DAY)
        return replace(payment, counts_to=min(payment.counts_to, day))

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
        return [
            each.credit for each in self._in_date_order(
                payments, [*self._priced.values(), *beside], debits,
            )
        ]

    def _in_date_order(
        self,
        payments: "list[_Payment]",
        beside: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]" = (),
    ) -> "list[_PricedPayment]":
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
            Each payment priced, in *payments*' order.
        """
        priced: "list[_PricedPayment]" = []
        for payment in payments:
            answer = self._answer(
                payment, [*(each.credit for each in priced), *beside], debits,
            )
            priced.append(_PricedPayment(
                credit=_Credit(
                    dated_on=payment.dated_on,
                    held_from=payment.lands_on,
                    amount=answer.price,
                    transfer_id=payment.transfer_id,
                    is_payment=True,
                    recorded=False,
                ),
                credits_through=answer.credits_through,
                restated_on=self._owed.last_true_up(answer.balance_on),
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

    def _price(self, payment: _Payment, priced: "list[_Credit]") -> Decimal:
        """Return what one payment is priced at in the plan (:meth:`_answer`).

        Args:
            payment: The payment.
            priced: As for :meth:`_answer`.

        Returns:
            The price, never negative.

        Raises:
            AmountUnresolvable: See :meth:`_answer`.
        """
        return self._answer(payment, priced, ()).price

    def _answer(
        self,
        payment: _Payment,
        priced: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]",
    ) -> _Answer:
        """Return ``max(0, min(A - X, what is left))`` for one payment (the module docstring).

        Args:
            payment: The payment.
            priced: The worked-out rows the rule may already count, and any
                money planned beside the plan (:meth:`_rows_priced`): each is
                held from its landing day and counted by its date.
            debits: Money out of the card the running total does not hold:
                past the last saved paycheck, the estimate's
                (:meth:`priced_after_the_plan`); none for the plan.

        Returns:
            The :class:`_Answer`: the price, how far the side that set it
            counted the money that is no payment, and the day whose balance it read.

        Raises:
            AmountUnresolvable: A mode that reads a statement, on a card with
                no terms.
        """
        rule = _MODE_RULES[payment.mode]
        valued_on = rule.valued_on(payment.on_paydays, payment.dated_on, self.terms)
        others = self._owed.others_than(payment.transfer_id, priced)
        if payment.by_arrival:
            others = [credit.as_arrived() for credit in others]
        owed_then = self._owed.owed_by_date(
            payment.transfer_id, valued_on, others, priced, debits,
        )
        asked = rule.figure(owed_then, valued_on, self.terms) - _counted_after(
            _payments_apart(others)[0] if rule.payments_only else others,
            valued_on, payment.counts_to,
        )

        before_landing = payment.lands_on - _ONE_DAY
        left_through = max(payment.counts_to, before_landing)
        if rule.pays_a_statement:
            left_from = valued_on
            left_now = self._owed.left_of_statement(
                owed_then, others, valued_on,
                paid_through=left_through, stated_through=before_landing,
            )
        else:
            left_from = max(valued_on, self._owed.last_true_up(before_landing))
            left_now = self._owed.owed_without(
                payment.transfer_id, left_from, priced, debits,
            ) - _money_coming(others, left_from, left_through)
        if left_now < asked:
            return _Answer(max(_ZERO_MONEY, left_now), left_through, left_from)
        return _Answer(
            max(_ZERO_MONEY, asked),
            valued_on if rule.payments_only else payment.counts_to,
            valued_on,
        )

    def left_of_statement(self, closes: date, day: date) -> Decimal:
        """Return what is left at the end of *day* of the statement that closed on *closes*.

        What a cycle's interest accrues on (:mod:`._card_interest`), by the one
        spelling the payment rule reads
        (:meth:`~._card_owed._CardOwed.left_of_statement`), each payment counted
        as what was left at a due date that has passed counts it: from the day it
        arrived (:meth:`~._card_credits._Credit.as_arrived`), and one nobody has
        marked as *day* knew it (:meth:`_rows_known_by`).

        Args:
            closes: A close date of the card's.
            day: The day, on or after it and no later than the last saved
                paycheck's end.

        Returns:
            What is left, negative where more than the statement has gone, which
            is off what has been bought since.
        """
        priced = self._rows_known_by(day)
        others = [
            credit.as_arrived() for credit in self._owed.others_than(None, priced)
        ]
        return self._owed.left_of_statement(
            self._owed.owed_by_date(None, closes, others, priced, ()),
            others, closes, paid_through=day, stated_through=day,
        )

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
        schedule = due_dates_of(self.terms.loaded)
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

        The card's page states its latest statement, closed before the pass's
        day, until the next one has closed (ruling#5543, step#1035), and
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
        because the two part under a change of terms that cuts a cycle: due the
        15th, 23 days after the close, then 10 days from Mar 1, and the Feb 20 and
        Mar 5 statements both fall due Mar 15, where the listing names Mar 5 alone
        (:meth:`~app.services.card_statement.DueDateSchedule.on_or_after`).
        Its balance, minimum, payments and true-ups are then its own, and what
        is still to pay by Mar 15 is the rule's for a payment dated that day,
        which pays the Mar 5 statement holding it
        (:func:`app.services.card_statement.close_of_statement_paid_on`).

        Args:
            closes: A close date of the card's: before *on* for the card's page,
                and any for the interest a cycle is charged, one not closed yet
                read off the plan (:mod:`._card_interest`).
            on: The pass's day.
            estimated_after: As for :meth:`statements_to_fall_due`.

        Returns:
            The :class:`StatementToFallDue`, its :attr:`~StatementToFallDue.due_on`
            the statement's own due date.

        Raises:
            AmountUnresolvable: The card has no terms, so no statement.
        """
        due_on = due_date_for(self.terms.versions, closes)
        return self._statement_closing(
            closes, due_on, on,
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
            _end_of_the_statement(False, due_on, self.terms),
            due_on, on, priced, estimated,
        )

    def _statement_closing(
        self,
        closes: date,
        due_on: date,
        on: date,
        priced: "list[_Credit]",
        estimated: "list[_Credit]",
    ) -> StatementToFallDue:
        """Return the statement closing on *closes*, its balance that day's end, by *due_on*.

        The one body both readers price a statement by: a due date's listing
        (:meth:`_statement_due_on`), whose statement is the one a payment dated
        it pays, and a statement named by its close
        (:meth:`statement_closed_on`).

        Args:
            closes: The statement's close, whose end-of-day balance is its
                balance.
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
        others = self._owed.others_than(None, priced)
        balance = self._owed.owed_by_date(None, closes, others, priced, ())
        passed = on > due_on
        by_then = self._rows_known_by(due_on) if passed else priced
        payments, rest = _payments_apart(
            [
                credit.as_arrived()
                for credit in self._owed.others_than(None, by_then)
            ] if passed else others
        )
        still_to_pay = self._left_of(_asked_of(due_on, on), priced)
        return StatementToFallDue(
            closes=closes,
            due_on=due_on,
            balance=balance,
            minimum=_MODE_RULES[CardPaymentModeEnum.MINIMUM_PAYMENT].figure(
                balance, closes, self.terms,
            ),
            paid_with=PaidWith(
                payments=_counted_after(payments, closes, due_on),
                credits=_counted_after(rest, closes, due_on),
                next_payment=_first_paid_after([*payments, *estimated], due_on),
            ),
            still_to_pay=still_to_pay,
            left_by_due_date=(
                self._left_of(_asked_of(due_on, due_on, by_arrival=True), by_then)
                if passed else still_to_pay
            ),
            lowered_by_true_ups=TrueUpDrop.between(
                self.corrections, closes, lands_on,
            ),
        )

    def _left_of(
        self,
        asked: "dict[CardPaymentModeEnum, _Payment]",
        priced: "list[_Credit]",
    ) -> "dict[CardPaymentModeEnum, Decimal]":
        """Return what is left to pay of a statement, by amount: each of *asked*'s price.

        Asked of its due date on the pass's day it is the statement's
        :attr:`~StatementToFallDue.still_to_pay`.  Asked on the due date once
        that has passed it is its :attr:`~StatementToFallDue.left_by_due_date`
        (ruling#5785): the payment lands the day after, so a true-up dated by
        then is read, and money that arrived later is not.

        Args:
            asked: The payments a due date asks (:func:`_asked_of`).
            priced: Every worked-out row, priced; as that day knew it, asked
                of one that has passed (:meth:`_rows_known_by`).

        Returns:
            One figure per member, never negative.
        """
        return {
            mode: self._price(payment, priced)
            for mode, payment in asked.items()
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
            transfer_id=None, is_payment=True, recorded=False,
        )]
        priced = self._rows_priced(self._rows_dated_by(asked.dated_on), planned)
        return self._price(
            asked, [*(each.credit for each in priced), *planned],
        )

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

    def payment_rows(self, template_id: int, on: date) -> "list[_Credit]":
        """Return a definition's rows planned from *on* on, as the card takes each in.

        The fold's one listing of them (:func:`~._card_payment_rows.rows_from`):
        the Recurring page's next payment and the payments a figure on the
        card's page is already net of both read it
        (:mod:`._card_payment_doors`).

        Args:
            template_id: The definition.
            on: The first day a row can be dated and be listed: the pass's day.

        Returns:
            One :class:`~._card_credits._Credit` per row; empty with none.
        """
        return rows_from(self.plan, self.calendar, self._priced, template_id, on)
