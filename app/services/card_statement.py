"""
Shekel Budget App -- The Card Statement (pure)

A credit card's STATEMENT, derived from its terms and the balance seam's
figure -- never stored (ruling **R-CC2**; plan step **credit_card:CC-3**,
design ``docs/design/credit_card_from_scratch.md`` 3.4).  No Flask, no ``db``:
the caller loads the card's terms
(:func:`app.services.card_terms.load_card_term_versions`) and reads the fold
through the seam, and every function here takes plain values and returns
plain data -- the :mod:`app.services.rate_period_engine` discipline.

**The terms are a DATED SERIES** (step#2331, developer **ruling#2333**):
each :class:`~app.models.credit_card_params.CreditCardParams` version is in
force from its ``effective_date`` until the next one's, the card's starting terms,
which carry none, until the first (Decision 13), and before the
earliest the earliest (:func:`terms_in_effect`, the ONE walk every reader of
the terms takes -- here, because this pure module is the one every reader can
reach).  So every function below takes the card's SERIES, never a bare day or
rule, and picks the version itself:

* **A day is a CLOSE DATE when that day plus the version's days is the
  version's due day, clamped, for the version in force on that day** (below).
  A change of either fact therefore cuts one TRANSITIONAL cycle, from the last
  close under the old terms to the first under the new ones -- short or long by
  the date the owner enters, as Regulation Z allows (official interpretation
  comment 2(a)(4)-3 exempts it from the equal-cycle rule).  Due the 15th and
  closing 23 days before it through February, then due the 27th and closing 22
  days before it from Mar 1: Feb 20 closes (due Mar 15) and the next close is
  Mar 5 (due Mar 27), so one statement covers Feb 21 to Mar 5.  A month that
  holds a change can hold two closes, which is why nothing here is keyed by
  month.
* **A statement's due date and minimum read the version in force at its
  CLOSE** -- the statement the bank printed then -- never today's, and never
  one the caller picked: :func:`due_date_for` and :func:`minimum_payment` take
  the series and the close.
* **A version dated ON a close date governs the statement closing that day.**
  The close is the last day of its cycle (below), so a change effective on a
  date governs the billing cycle that contains it, the one closing on or
  after it, as an issuer applies it: a "statements closing on or after Mar 5"
  change entered as Mar 5 makes Mar 5 the first close on the new day.

So what a change of terms leaves standing is every statement that closes
BEFORE its date and every reward on a day before it.  The one exception is a
version dated before the card's earliest: the earliest held the days before
it flat (:func:`terms_in_effect`), and those days now take the new earliest's
terms, as the nearest terms anyone stated for them.

**The close is counted back from the due date** (step#6149, Decision 1).  The
issuer holds the due date to one day of the month, as 12 CFR 1026.7(b)(11)
requires, and closes each statement the same number of days before it, so the
close falls on a different day of the month after a short month.  Due the 7th,
25 days: the statement due Mar 7 closes Feb 10, the one due Apr 7 closes Mar 13
and the one due Jan 7 closes Dec 13, each as the issuer printed it.  The terms
hold those two facts, ``payment_due_day`` and ``days_from_close_to_due``.
*Until step#6149 they held one closing day of the month and worked the due date
out from it (ruling* **R-CC26** *), which put the February close on the wrong
day.*  An issuer that closes on one fixed day each month instead is not
modelled: this form is up to three days off for such a card, and no card here
is one.

**The days are 1 to 28** (Decision 3,
:data:`~app.utils.dates.DAYS_FROM_CLOSE_TO_DUE_MAX`): two due dates in a row
are never closer than 28 days, so within one version a statement has always
fallen due by the time the next closes.

**The owner copies two dates off a statement, never a count of days**
(**ruling#6321**).  :func:`terms_printed_on` turns them into the two facts and
:func:`statement_to_copy` turns a version back into two dates that say the same
facts (Decision 5); neither date is stored.  A due date on the last day of a
month shorter than 31 days is refused: Feb 28 can be "the 28th" or "the last
day" (Decision 6).

**The closing day is the LAST day of its cycle** (step#6149).  A statement
closing on the 20th holds every movement dated from the day after the close
before it through the 20th, as the issuer prints it: "Nov 13, 2026 - Dec 13,
2026 | 31 days in Billing Cycle", its balance as of Dec 13.  So the statement's
balance is the balance at the END of its close date -- the seam's
:func:`~app.services.balance_at.cash_balance_at` samples the end of a day
(:class:`~app.services.balance_at.CashDayFacts`) -- and the day it is taken
and the close are one date, with nothing to convert between them.  A purchase
posted on the closing day is on that statement, and a payment dated that day
lowers it rather than paying toward it.  Read on the closing day the cycle is
still open, and the last statement closed is the one before.  A cycle's
interest accrues over these same days
(:func:`app.services.card_interest.cycle_interest`).  *Until step#6149
the cycle left its close out, so a statement read its balance a day early and
missed what posted on its closing day.*

**The due day is NOMINAL and clamps through the ONE clamp**
(:func:`app.utils.dates.clamped_day`, ruling `pay_calendar:R-PC79` /
`recurrence:R-R3`): a due day of 31 is the 31st in January and the 28th in
February, and never decays to the 30th for good.  Which due date a day falls
before or after is the monthly-grid set beside that clamp
(:func:`app.utils.dates.grid_month_after` and its siblings), which the loan
calendar, the pay grid and the recurrence walk read too -- this module spelled
the comparisons itself until plan step ``recurrence:R25`` (ruling
``recurrence:R-R122``, finding ``recurrence:REC-547``).

**Every statement figure is an OWED amount** (developer ruling **R-CC29**,
2026-09-18): positive when the owner owes, negative when the card holds a
credit.  The seam reports a card's cash balance NEGATIVE when money is owed
(the card is a plain liability riding the cash fold, **R-CC14**), and the ONE
flip from that held balance to an owed figure is
:func:`app.services.liability_sign.owed` -- it lived here as ``owed`` until plan
step credit_card:CC-5-5a moved it into the balance seam (ruling **R-CC47**),
and plan step CC-5-5b moved it out again beside the balance doors that read
it, so the net-worth surfaces, the doors and the statement read ONE flip.  The statement
balance is the card payment rule's (**R-CC22**), stated by
:func:`app.services.balance_at.statements_to_fall_due` (task#2681): the flip
of the fold at the end of :attr:`CycleWindow.closes`, less any money
dated by then that the fold does not hold yet, since the date decides the
statement.  A payday row's base under R-CC22 is the same flip at the end of the
day before its day.  A consumer that flipped the sign itself would be a second
home for it.

**A payment that repeats on each statement's due date** (plan step CC-6,
ruling#2671) walks :class:`DueDateSchedule`: the slice of the dated terms
the due dates read, held as plain values so the recurrence walk that takes it
can key a memo on it, and its :meth:`DueDateSchedule.on_or_after`, every due
date in date order.  Close order is not date order: a short transitional cycle
can fall due before the long one ahead of it.  So the statement a payment on one
of those dates pays is asked by its due date
(:func:`close_of_statement_paid_on`, task#2879), never read off the last close.

All arithmetic is :class:`~decimal.Decimal`; :func:`~app.utils.money.round_money`
is applied at the one boundary where a fraction of a cent can arise (the
percentage of the balance), never in between (**R-CC8**'s convention).
"""

import heapq
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import takewhile
from typing import TYPE_CHECKING

from app.exceptions import StatementDatesRefused
from app.utils.by_day import ByDay
from app.utils.dates import (
    CALENDAR_DATE_MAX,
    DAYS_FROM_CLOSE_TO_DUE_MAX,
    DAYS_FROM_CLOSE_TO_DUE_MIN,
    clamped_day,
    grid_month_after,
    grid_month_on_or_before,
)
from app.utils.effective_dated import (
    in_effect_or_earliest,
    span_in_effect_or_earliest,
    starts_on,
)
from app.utils.money import ZERO, round_money

if TYPE_CHECKING:
    from app.models.credit_card_params import CreditCardParams

# A cycle opens the day after the close before it, and the close walks step
# from a span's end to the day before it by one day.
_ONE_DAY = timedelta(days=1)

#: The furthest a statement's due date can fall after its close: the most days
#: a version may hold.  :meth:`DueDateSchedule.on_or_after` starts its walk
#: this far before the day it is asked from, so no statement falling due on or
#: after that day is missed, and :func:`close_of_statement_paid_on` looks back
#: this far for the same reason.
_LONGEST_DUE_AFTER_CLOSE = timedelta(days=DAYS_FROM_CLOSE_TO_DUE_MAX)

#: How far a card company's own closing day can part from the one its terms work out:
#: how long before a close its interest can be dated (:func:`close_charged_on`), and how
#: far either side of one the bank's files must reach to show it charged none
#: (:func:`app.services.balance_at._card_interest.charge_at`).
DAYS_A_CLOSE_CAN_PART = timedelta(days=2)


@dataclass(frozen=True)
class CycleWindow:
    """One statement cycle: every day after one close, through the next.

    Held as the two closes that bound it, so two cycles in a row can neither
    share a day nor leave one out: one's :attr:`closes` is the next's
    :attr:`previous_close`.

    Attributes:
        previous_close: The close date of the statement before, the last day
            NOT in this cycle.
        closes: This statement's close date: the cycle's last day, whose
            end-of-day balance is the statement's.
    """

    previous_close: date
    closes: date

    def contains(self, day: date) -> bool:
        """Return True iff *day* falls inside this cycle.

        Args:
            day: Any date.

        Returns:
            ``previous_close < day <= closes``.
        """
        return self.previous_close < day <= self.closes

    @property
    def opens(self) -> date:
        """The cycle's first day as a statement prints it: the day after :attr:`previous_close`."""
        return self.previous_close + _ONE_DAY

    @property
    def days(self) -> "list[date]":
        """Every day :meth:`contains` answers, in order: :attr:`opens` through :attr:`closes`."""
        return [
            self.opens + timedelta(days=number)
            for number in range((self.closes - self.previous_close).days)
        ]


@dataclass(frozen=True)
class StatementDates:
    """The two dates one statement prints that say when a card's statements close.

    Attributes:
        closes: The last day of its billing cycle.
        due: Its payment due date.
    """

    closes: date
    due: date


def _could_mean_two_days(due: date) -> bool:
    """Return whether *due* is the last day of a month shorter than 31 days.

    Such a date does not say which day of the month payments are due: Apr 30 is
    where the 30th falls and where the 31st clamps to, and Feb 28 is where the
    28th, 29th, 30th and 31st all fall.
    """
    return due.day < 31 and (due + _ONE_DAY).day == 1


def terms_printed_on(
    statement_closes_on: date, payment_due_on: date,
) -> dict[str, int]:
    """Return the two facts a statement's two printed dates say (Decision 5).

    The due day is the due date's day of the month, and the days are the due
    date less the closing date: Dec 13, 2026 and Jan 7, 2027 say the 7th and 25
    days.  :func:`statement_to_copy` is the way back.

    Each refusal names the control at fault by this function's own argument
    names, which are the terms form's, and says which date to look for.

    Args:
        statement_closes_on: The last day of the statement's billing cycle.
        payment_due_on: The same statement's payment due date.

    Returns:
        ``payment_due_day`` and ``days_from_close_to_due``, the two columns of
        :class:`~app.models.credit_card_params.CreditCardParams` they are.

    Raises:
        StatementDatesRefused: When the dates are not one statement's, by the
            days between them (Decision 8), or when the due date is the last
            day of a month shorter than 31 days (Decision 6).
    """
    closed, due = (
        day.strftime("%b %-d, %Y") for day in (statement_closes_on, payment_due_on)
    )
    days = (payment_due_on - statement_closes_on).days
    if days < DAYS_FROM_CLOSE_TO_DUE_MIN:
        raise StatementDatesRefused(
            "statement_closes_on",
            f"The last day of the billing cycle, {closed}, has to be before "
            f"the payment due date, {due}. If your statement shows "
            f"\"Nov 13 - Dec 13\", copy the second date, not the next closing "
            f"date, and check the year on both dates.",
        )
    if days > DAYS_FROM_CLOSE_TO_DUE_MAX:
        raise StatementDatesRefused(
            "statement_closes_on",
            f"The last day of the billing cycle, {closed}, is {days} days "
            f"before the payment due date, {due}, and it can be at most "
            f"{DAYS_FROM_CLOSE_TO_DUE_MAX}. If your statement shows "
            f"\"Nov 13 - Dec 13\", copy the second date, not the first, and "
            f"check the year on both dates.",
        )
    if _could_mean_two_days(payment_due_on):
        raise StatementDatesRefused(
            "payment_due_on",
            f"{due} is the last day of its month, so it doesn't show whether "
            f"your payments are due on day {payment_due_on.day} or on the last "
            f"day of every month. Copy both dates from the statement before or "
            f"after this one instead.",
        )
    return {
        "payment_due_day": payment_due_on.day,
        "days_from_close_to_due": days,
    }


def refuse_a_statement_to_come(statement_closes_on: date, today: date) -> None:
    """Refuse a card's starting terms copied off a statement that has not closed.

    They are copied off a statement the owner holds (**ruling#6321**), so a
    closing date after today is the next statement's or a wrong year.  A wrong
    year on BOTH dates is what the days between them cannot always show: Feb 10
    and Mar 7 are 25 days apart in 2026 and 26 in 2028.  Terms saved from a named
    day are not asked this: a bank's notice gives the first dates of terms still
    to come.

    Args:
        statement_closes_on: The closing date typed.
        today: The owner's today.

    Raises:
        StatementDatesRefused: When *statement_closes_on* is after *today*.
    """
    if statement_closes_on > today:
        raise StatementDatesRefused(
            "statement_closes_on",
            f"The last day of the billing cycle, "
            f"{statement_closes_on.strftime('%b %-d, %Y')}, hasn't come yet. "
            f"Copy both dates from your latest statement, not the next one, and "
            f"check the year on both dates.",
        )


def statement_to_copy(
    versions: "list[CreditCardParams]", terms: "CreditCardParams", today: date,
) -> StatementDates:
    """Return two dates that say *terms*, as the form shows them (Decision 6).

    The latest statement *terms* closed by *today* whose due date names one day
    of the month, so :func:`terms_printed_on` gives back exactly these terms
    and saving an untouched form changes nothing.  For a version a later one has
    replaced it is the latest closed while it was in force.

    Read from *terms* alone, held flat backwards: a version so new that none of
    its statements has closed yet still has two dates that say it.

    Args:
        versions: The card's terms versions, *terms* among them, in any order.
        terms: The version the form is filled from.
        today: The day the form is drawn.

    Returns:
        The :class:`StatementDates`.
    """
    _terms, _start, end = _in_force(versions, starts_on(terms))
    alone = [terms]
    closes = last_close_before(alone, today if end is None else min(today, end))
    # The month before a month shorter than 31 days always has 31.
    if _could_mean_two_days(due_date_for(alone, closes)):
        closes = last_close_before(alone, closes)
    return StatementDates(closes=closes, due=due_date_for(alone, closes))


def next_statement(
    versions: "Sequence[CreditCardParams | DueDateTerms]", today: date,
) -> StatementDates:
    """Return when the card's open statement closes and falls due.

    What the owner can check against the upcoming closing date their latest
    statement prints.  On a closing day it is the statement closing that day,
    which is still open (the module docstring).

    Args:
        versions: The card's terms versions (non-empty), in any order, or
            :attr:`DueDateSchedule.terms`, the slice of them this reads.
        today: The day asked from.

    Returns:
        The :class:`StatementDates`.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    closes = cycle_containing(versions, today).closes
    return StatementDates(closes=closes, due=due_date_for(versions, closes))


def terms_in_effect(
    versions: "list[CreditCardParams]", day: date,
) -> "CreditCardParams | None":
    """Return the version of the card's terms that governs *day*.

    The ONE walk (:func:`app.utils.effective_dated.in_effect_or_earliest`):
    the version with the greatest ``effective_date <= day``, one with no date
    before every dated one, and the earliest
    version for a day before every version -- the series holds flat
    backwards, ruling **R-I**'s shape for a stated figure, which a recurring
    definition's price series already takes
    (:func:`app.services.template_amount_service.amount_as_of`).  So a card
    with one version derives exactly as the undated row did, and the date the
    owner first saves terms can never make a statement before it vanish.  The
    APR series answers ``None`` before its first row instead
    (:func:`app.services.card_apr.apr_in_effect`): that is one rate a finance
    charge multiplies, and ``None`` refuses to price interest at a rate
    nobody stated for those days.

    Every reader of the terms takes this walk: the statement's close, due date
    and minimum below, the cash detail page's terms in force, and a reward at
    its purchase's day.  It lives in this module, not beside the loader in
    :mod:`app.services.card_terms`, because this module is pure and so is
    the one every reader can import.

    Args:
        versions: The card's versions
            (:func:`app.services.card_terms.load_card_term_versions`), in any
            order.
        day: The day to resolve.

    Returns:
        The governing version; ``None`` only for an empty series (a dormant
        card).
    """
    return in_effect_or_earliest(versions, day)


def _in_force(
    versions: "list[CreditCardParams]", day: date,
) -> "tuple[CreditCardParams, date | None, date | None]":
    """Return the version in force on *day* and the span ``[start, end)`` it governs.

    :func:`terms_in_effect`'s version and the days that walk gives it, both
    from the leaf (:func:`app.utils.effective_dated.span_in_effect_or_earliest`).
    The close walks below jump from span to span, because within one span the
    due day and the days are one version's and the monthly-grid set answers its
    next or last due date directly.

    A dormant card has no terms and so no statement; every card feature gates
    on a version existing (design 3.4), and a caller that reaches here
    without one is told so rather than meeting an ``AttributeError`` or a
    ``TypeError``.

    Args:
        versions: The card's versions, in any order.
        day: The day whose governing version to resolve.

    Returns:
        ``(terms, start, end)``: ``start`` is ``None`` for the earliest
        version and ``end`` is ``None`` for the latest.

    Raises:
        ValueError: When *versions* is empty.
    """
    span = span_in_effect_or_earliest(versions, day)
    if span is None:
        raise ValueError(
            f"The card has no terms version, so no statement exists on {day}: "
            f"gate on app.services.card_terms.load_card_term_versions first."
        )
    return span


def _governing(versions: "list[CreditCardParams]", day: date) -> "CreditCardParams":
    """Return :func:`terms_in_effect`'s version for *day*, refusing an empty series.

    :func:`_in_force`'s version, so the refusal of a dormant card has one home.

    Raises:
        ValueError: When *versions* is empty.
    """
    terms, _start, _end = _in_force(versions, day)
    return terms


def _days_before_due(terms: "CreditCardParams | DueDateTerms") -> timedelta:
    """Return how long before its due date *terms* closes a statement."""
    return timedelta(days=terms.days_from_close_to_due)


def _first_close_after(versions: "list[CreditCardParams]", day: date) -> date:
    """Return the card's first close date strictly after *day*.

    The version in force on the next day governs every day up to its span's
    end, and every statement of one version falls due the same days after its
    close, so the first due date more than those days past *day* is the first
    close's.  It is the answer when it falls before the span's end; when it does
    not, no day of the span is a close, and the walk resumes from the span's end
    under the next version.  Each step moves to a later span and the latest span
    is unbounded, so the walk ends.

    Args:
        versions: The card's versions (non-empty).
        day: The date to search after.

    Returns:
        The first close date after *day*, by the version in force on it.
    """
    while True:
        terms, _start, end = _in_force(versions, day + _ONE_DAY)
        due_day, lead = terms.payment_due_day, _days_before_due(terms)
        close = clamped_day(grid_month_after(day + lead, due_day), due_day) - lead
        if end is None or close < end:
            return close
        day = end - _ONE_DAY


def last_close_before(versions: "list[CreditCardParams]", day: date) -> date:
    """Return the card's latest close date strictly before *day*.

    The last statement closed as *day* begins: on a closing day the statement
    closing then is still open (the module docstring), so this is the one
    before it.  :func:`_first_close_after`'s mirror: the version in force on
    the day before *day* governs back to its span's start, so the close of its
    last statement due within its days of then is the answer when it falls
    inside the span; when it does not, the walk resumes from the span's start
    under the version before.  The earliest span is unbounded backwards, so the
    walk ends.

    Args:
        versions: The card's versions (non-empty).
        day: The date to search before.

    Returns:
        The latest close date before *day*, by the version in force on it.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    while True:
        eve = day - _ONE_DAY
        terms, start, _end = _in_force(versions, eve)
        due_day, lead = terms.payment_due_day, _days_before_due(terms)
        close = (
            clamped_day(grid_month_on_or_before(eve + lead, due_day), due_day) - lead
        )
        if start is None or close >= start:
            return close
        day = start


def cycle_containing(versions: "list[CreditCardParams]", day: date) -> CycleWindow:
    """Return the cycle *day* belongs to.

    From the card's latest close strictly before *day* to its first close on
    or after it: a close date is the last day of the cycle it ends.  Each
    close is worked out by the version in force on that date (the module
    docstring), so the cycle open when the terms' dates change is the
    transitional one.

    Args:
        versions: The card's terms versions (non-empty), in any order.
        day: The date to place.

    Returns:
        The :class:`CycleWindow` with ``window.contains(day)``.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    return CycleWindow(
        previous_close=last_close_before(versions, day),
        closes=_first_close_after(versions, day - _ONE_DAY),
    )


def close_charged_on(versions: "list[CreditCardParams]", day: date) -> date:
    """Return the close an interest charge dated *day* is for (step#1247's Decision).

    The last one on or before the day, or one in the
    :data:`DAYS_A_CLOSE_CAN_PART` days after it.  A card charges interest when a
    statement closes, so a charge dated between two closes is the earlier one's,
    however late it was written down; and a bank whose closing day parts from the one
    worked out here can date it a day or two before.

    Args:
        versions: The card's terms versions (non-empty), in any order.
        day: The day.

    Returns:
        The close date.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    return last_close_before(versions, day + DAYS_A_CLOSE_CAN_PART + _ONE_DAY)


def statement_sequence(
    versions: "list[CreditCardParams]", first: date, last: date,
) -> list[CycleWindow]:
    """Return every cycle whose CLOSE date falls within ``[first, last]``.

    Ascending, each opening the day after the close before it; empty when no close date
    lies in the inclusive span (a span shorter than a month can hold zero or
    one, and a month holding a change of the terms' dates can hold two).

    Args:
        versions: The card's terms versions (non-empty), in any order.
        first: The earliest close date to include.
        last: The latest close date to include.

    Returns:
        The :class:`CycleWindow` list, oldest first.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    windows: list[CycleWindow] = []
    closes = _first_close_after(versions, first - _ONE_DAY)
    while closes <= last:
        previous_close = (
            windows[-1].closes if windows else last_close_before(versions, closes)
        )
        windows.append(CycleWindow(previous_close=previous_close, closes=closes))
        closes = _first_close_after(versions, closes)
    return windows


def due_date_for(versions: "list[CreditCardParams]", closes: date) -> date:
    """Return the payment due date of the statement that closed on *closes*.

    The close plus the days of the version in force AT THE CLOSE (the module
    docstring), which is that version's due day, clamped, because *closes* is a
    close: the close was counted back from it.  A change of the terms that takes
    effect after a close does not move the payment that statement printed.

    Args:
        versions: The card's terms versions (non-empty), in any order.
        closes: The statement's close date (:attr:`CycleWindow.closes`).  A day
            that is no close has no statement and so no due date; every caller
            hands one of the walks' closes.

    Returns:
        The due date.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    return closes + _days_before_due(_governing(versions, closes))


def close_of_statement_paid_on(
    versions: "list[CreditCardParams]", day: date,
) -> date:
    """Return the close date of the statement a payment dated *day* is due to pay.

    Of the statements closed strictly before *day*, the one falling due next on
    it, or one that closed later and has fallen due by then: a later balance holds
    every earlier one's unpaid balance, so nothing it holds waits for the next
    deadline (:meth:`DueDateSchedule.on_or_after` makes the same reading of two
    statements due on one day).  With every statement past due, that is the last to
    close.

    **It is not the last close before the day, nor the earliest statement still
    open**, because close order is not date order.  Due the 27th, 22 days, then due
    the 15th, 26 days, from Jan 10: Jan 27 pays Jan 5 though Jan 20 has closed
    since, as Jan 20 is not due until Feb 15.  Due the 19th, 27 days, then due the
    6th, 1 day, from Mar 1: Mar 6 pays Mar 5 though Feb 20 is still open, and so do
    Mar 7 and Mar 19, as Mar 5 holds all of Feb 20's.  With one terms version it is
    always the last close.

    Args:
        versions: The card's terms versions (non-empty), in any order.
        day: The payment's date.

    Returns:
        The statement's close date (:attr:`CycleWindow.closes`), before *day*.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    # Newest first.  A close further back than the longest due date is past due
    # on *day*, so it cannot be the next to fall due, and the answer closes no
    # earlier than the one that is.
    closes = [last_close_before(versions, day)]
    while closes[-1] + _LONGEST_DUE_AFTER_CLOSE >= day:
        closes.append(last_close_before(versions, closes[-1]))
    due_on = {close: due_date_for(versions, close) for close in closes}
    next_due = min(
        (due for due in due_on.values() if due >= day),
        default=CALENDAR_DATE_MAX,
    )
    return next(close for close, due in due_on.items() if due <= next_due)


def minimum_payment(
    versions: "list[CreditCardParams]", closes: date, balance: Decimal,
) -> Decimal:
    """Return the issuer's minimum payment on the statement closing on *closes*.

    ``max(floor, round_money(percent x balance))``, clamped to the balance
    and never below zero (design 3.4; **R-CC29**): a balance smaller than
    the floor is due whole, and a zero or credit balance has nothing due.
    The percent and the floor are the version in force AT THE CLOSE's
    (:attr:`~app.models.credit_card_params.CreditCardParams.min_payment_percent`,
    ``Decimal("0.0250")`` for 2.5%, and
    :attr:`~app.models.credit_card_params.CreditCardParams.min_payment_floor`).

    Args:
        versions: The card's terms versions (non-empty), in any order.
        closes: The statement's close date (:attr:`CycleWindow.closes`).
        balance: The statement balance as an OWED figure
            (:func:`app.services.liability_sign.owed`).

    Returns:
        The minimum, cent-quantized on every arm: ``0.00`` for a zero or
        credit balance, else ``min(max(floor, round_money(percent x
        balance)), balance)``.

    Raises:
        ValueError: When *versions* is empty (a dormant card).
    """
    terms = _governing(versions, closes)
    if balance <= ZERO:
        return round_money(ZERO)
    return min(
        max(terms.min_payment_floor,
            round_money(terms.min_payment_percent * balance)),
        balance,
    )


@dataclass(frozen=True)
class DueDateTerms:
    """The slice of one terms version a statement's due date reads.

    The three columns :func:`due_date_for` and the close walks ask of a
    :class:`~app.models.credit_card_params.CreditCardParams` version, held as
    a plain value: the version is a mutable ORM row compared by identity, and
    a same-date save rewrites it in place (:func:`app.services.card_terms.set_terms`),
    so a memo keyed on the row would serve dates the card no longer has.

    Attributes:
        effective_date: The first day the version governs, ``None`` for the
            card's starting terms.
        payment_due_day: Its nominal due day, 1-31.
        days_from_close_to_due: How many days before its due date a statement
            closes, 1-28.
    """

    effective_date: date | None
    payment_due_day: int
    days_from_close_to_due: int


@dataclass(frozen=True)
class DueDateSchedule:
    """A card's statement due dates, as the dated terms that decide them.

    What a repeat on each statement's due date walks (plan step CC-6,
    ruling#2671): the read pass builds one from the card's versions
    (:meth:`of`) and hands it to the recurrence walk, which never loads terms
    itself.  Hashable and compared by value, so two reads of unchanged terms
    are equal and a change of terms is a different value.

    Attributes:
        terms: The card's versions as :class:`DueDateTerms`, earliest
            effective date first; never empty (a dormant card has no
            statements, so it has no schedule).
    """

    terms: tuple[DueDateTerms, ...]

    def __post_init__(self) -> None:
        """Refuse an empty schedule: a dormant card has no statement to fall due.

        Raises:
            ValueError: When *terms* is empty.
        """
        if not self.terms:
            raise ValueError(
                "A due-date schedule needs at least one terms version: a card "
                "with none is dormant and has no statement to fall due. Gate "
                "on app.services.card_terms.load_card_term_versions first."
            )

    @classmethod
    def of(cls, versions: "Iterable[CreditCardParams]") -> "DueDateSchedule":
        """Return the schedule *versions* decide.

        Args:
            versions: The card's versions
                (:func:`app.services.card_terms.load_card_term_versions`), in
                any order; at least one.

        Returns:
            The :class:`DueDateSchedule`, its terms earliest first.

        Raises:
            ValueError: When *versions* is empty.
        """
        return cls(terms=tuple(sorted(
            (
                DueDateTerms(
                    effective_date=version.effective_date,
                    payment_due_day=version.payment_due_day,
                    days_from_close_to_due=version.days_from_close_to_due,
                )
                for version in versions
            ),
            key=starts_on,
        )))

    def on_or_after(self, day: date) -> Iterator[date]:
        """Yield every statement due date on or after *day*, ascending, each once.

        Each statement's due date is :func:`due_date_for`'s, under the version
        in force at its close, so a change of terms moves the due dates of the
        statements closing from its day and leaves the rest.

        **In date order, which is not close order.**  A short transitional
        cycle can fall due before the long one ahead of it: due the 19th and
        closing 27 days before, then due the 6th and closing the day before from
        Mar 1, closes Feb 20 (due Mar 19) and then Mar 5 (due Mar 6).  So the
        statements are walked
        in close order and their due dates held until no statement still to
        come can fall due before them: every later statement closes after the
        current close and falls due after its own close, so a held date on or
        before the current close is final.  **Two statements due on one day
        are one date**: the later statement's balance holds the earlier one's
        unpaid balance, so one payment answers both.

        Bounded at :data:`~app.utils.dates.CALENDAR_DATE_MAX`, as every
        recurrence walk is.

        Args:
            day: The first day to yield from.

        Yields:
            The due dates, ascending, none repeated, none after the calendar's
            last day.
        """
        held: list[date] = []
        last: date | None = None
        closes = _first_close_after(
            self.terms, day - _LONGEST_DUE_AFTER_CLOSE - _ONE_DAY,
        )
        while closes <= CALENDAR_DATE_MAX:
            heapq.heappush(held, due_date_for(self.terms, closes))
            while held and held[0] <= closes:
                due = heapq.heappop(held)
                if due >= day and due != last:
                    last = due
                    yield due
            closes = _first_close_after(self.terms, closes)
        while held and held[0] <= CALENDAR_DATE_MAX:
            due = heapq.heappop(held)
            if due >= day and due != last:
                last = due
                yield due


def due_dates_of_each_card(
    due_dates: ByDay[DueDateSchedule | None], day: date,
) -> Iterator[date]:
    """Yield the due dates from *day* on of a payment sent to one card and then another.

    **Each date is of the card the payment is on that day** (step#5218, **ruling#5374**), so
    no date of one card is ever paid to the other.  On a Visa due the 27th until Mar 31 and on
    an Amex due the 10th since, it falls due Feb 27, Mar 27, Apr 10, May 10.

    Args:
        due_dates: The schedule of the card it is on, by the day; ``None`` for the days it is
            on no card.
        day: The first day to yield from.

    Yields:
        The due dates, ascending; none for the days it is on no card.
    """
    begins = day
    for until_day, schedule in due_dates.ended:
        if until_day < begins:
            continue
        if schedule is not None:
            yield from takewhile(until_day.__ge__, schedule.on_or_after(begins))
        begins = until_day + _ONE_DAY
    if due_dates.newest is not None:
        yield from due_dates.newest.on_or_after(begins)
