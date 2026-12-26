"""
Shekel Budget App -- The forward occurrence engine (plan step R3)

Generation, stated forward.  :func:`occurrences` walks a rule's own cadence
from its first occurrence; :func:`place` carries one occurrence DATE onto the
pay period the row lives in; :func:`occurrence_placements` composes the two.

**This is what generation is.**  Plan step R3 built it parallel and unread;
plan step R4a made ``recurrence_engine.match_periods`` a thin adapter over it,
so every pay period the application generates a row into is selected here; and
plan step R4b-2 deleted that adapter, so every reader now takes the
``(occurrence, period)`` pairs themselves through
:func:`~app.services.recurrence.rule_occurrences`.

Why forward, and what that fixed
--------------------------------

Selection used to be a REVERSE mapping: it scanned every candidate pay
period and asked whether that period contained the rule's target day, through
five near-identical ``_match_*`` helpers.  Each of them inspected only the
months of a period's two ENDPOINTS, so a period spanning more than two months
could not match the interior ones -- and ``cadence_days`` is user-selectable
1..365 (``schemas/validation/pay_periods.py``), so that is reachable
configuration.  Measured on the R1 baseline's own 90-day schedule: a monthly
day-1 rule over three years matched 13 periods instead of 36 (and returned one
period TWICE, which the paycheck-keyed generation index of the day could not
store), and a quarterly rule matched 1
of its 12 occurrences.  That was plan defect **D3**.

Generating forward and then placing removes the defect structurally rather
than by widening the scan: every occurrence the cadence names is emitted, at
every cadence, and a date the schedule cannot host is an explicit "no period"
rather than an occurrence that was never looked for.

Why the schedule is threaded in (finding **D9**)
------------------------------------------------

The plan's stated signature was ``occurrences(rule, window)``.  It cannot
serve the ``PERIOD`` unit: those occurrences are PAYCHECKS, and which dates
are paydays is a property of the owner's schedule, not of the rule.  So the
calendar is an argument, and it is what makes the function total over
:class:`~app.enums.RecurrenceUnitEnum` rather than over three of its four
members.

What an occurrence IS, per unit
-------------------------------

* ``MONTH`` / ``YEAR`` -- the day ``starts_on`` names, in every
  *interval_n*-th month (or every *interval_n*-th YEAR, which is the same walk
  with a step of twelve), month-end clamped per month.  The day clamped from is
  :attr:`ResolvedStretch.nominal_day` when ``starts_on``'s own month was too
  short to hold it, and ``starts_on.day`` otherwise (ruling R-R3) -- which is
  what keeps a day-31 rule on the last day of every month instead of decaying
  to the 30th forever.  **Or the weekday ``starts_on`` names** -- "the third
  Tuesday", "the last Friday" -- when the rule reads its first date by its
  weekday (plan step R8-c).  All three are read through
  :attr:`ResolvedStretch.month_coordinate`, the one place that join is
  written, and walked by its shape's own day.
* ``WEEK`` -- ``starts_on`` plus multiples of ``7 * interval_n`` days, through
  :data:`~app.utils.dates.CALENDAR_DATE_MAX`.  It was correct and unreachable
  from plan step R3 until plan step **R8-b**: the offer set withheld the unit
  because ``recurrence.compute_due_date`` would have dated every weekly row on
  its funding payday, and R8-b dates a weekly row from its occurrence
  (``_row_day.date_row``) and offers the unit.  It was implemented rather than
  refused all along because a partial function over an enum is the defect this
  redesign exists to remove, and because a walk that silently ignored the unit
  would be a wrong answer rather than an error.
* ``DUE_DATE`` -- **each statement's due date on a credit card** (plan step
  credit_card:CC-6, ruling#2671), every one on or after ``starts_on``,
  which for this unit is the first day the repeat covers rather than an
  occurrence (``_resolution``'s module docstring says why).  Each day asks the
  card its payment goes to on that day (step#5218) for its
  :class:`~app.services.card_statement.DueDateSchedule`, which the read
  pass attaches to the resolved value; this pure walk never loads terms, and a
  value without them is refused rather than walked as empty.
* ``PERIOD`` -- **the qualifying paycheck's own payday**, over every payday the
  owner's calendar knows: below the record back to a history they stated,
  recorded, and projected (:func:`~app.services.pay_calendar.paydays_from`,
  step#1084).  A paycheck qualifies
  when it has not already ENDED before ``starts_on`` -- which is what the
  reverse matcher selected (``p.end_date >= effective_from``) -- and it is
  deliberate that a mid-period date bills in that period rather than the next:
  a loan whose first installment falls mid-period pays from that paycheck
  (plan step C9a).  **Since plan step R7c-b there is nothing to reconcile
  here**: ``resolve`` NORMALISES an authored date onto that paycheck's own
  payday before this walk ever sees it, so ``starts_on`` is this sequence's
  first element by construction -- and so is a day its owner typed as the one
  the first is due (**ruling#6630**), later in that paycheck: it alone is no
  payday, and every occurrence after it is one.  Plan ledger row **D6** recorded the
  asymmetry that produced -- one field meaning an occurrence for three units
  and a BOUND for the fourth -- and it is what ruling R-R16 removed.

**A consequence worth stating rather than discovering: placement is INERT
under the ``PERIOD`` unit.**  Every occurrence it emits but a typed first is a
paycheck's own ``start_date``, and both placements carry such a date back to that
same paycheck (the cadence is authorable with ``CONTAINING_DATE`` alone, which
carries the typed one back too) -- ``CONTAINING_DATE`` because the period
contains its own opening day, and ``PERIOD_STARTING_ON_OR_AFTER`` because no
earlier period starts later.  Outside the SAVED schedule both answer ``None``
instead, and they still agree: the walk names the paydays past its horizon (plan
step R16-b-1) and, for an owner who stated their history, the ones below the
record (step#1084), and neither is a row either search can return.  The
plan's section 3 says the opposite ("a mid-period bound places differently
under the two placements"); that claim reads the anchor as the emitted
occurrence, which the paragraph above is exactly the decision not to do.
Emitting the payday is what reproduced the reverse matcher's date as well as
its period: ``compute_due_date`` returns ``period.start_date`` for a
paycheck cadence, so a mid-period bound emitted verbatim would have moved the
first row's date.

The per-month CEILING (plan step salary:R15-a, ruling R-SAL29)
--------------------------------------------------------------

A repeat by paycheck may admit at most N occurrences in any calendar month
(:attr:`~app.services.recurrence.ResolvedStretch.max_per_month`): the month's
first N paydays on the owner's calendar, which :func:`_period_walk` numbers as it
goes, dropping the rest before the closing bound.  No other unit takes one
(ruling#6631).  It is how "every paycheck, at most 2 a month" says a payroll
benefit taken on a month's first two paychecks, the cadence ledger row **D59**
measured the two axes unable to state; that function's docstring carries what
the alternatives on those axes were measured to get wrong.

Bounds are OCCURRENCE bounds (ruling R-R6)
------------------------------------------

The closing (:class:`~app.services.recurrence.Closing`) is applied to
the occurrence, not to the period it lands in.  It holds the bound the owner
AUTHORED and, since plan step R7d-d, any stop DERIVED from the definition's
destination -- a recurring transfer into a loan stops when the debt does -- and
both are applied here because both bound an occurrence.  The reverse matcher bounded
PERIODS -- the end date was tested against a period's START -- so it generated
rows dated outside the window the user stated: measured on the R1 baseline, a
monthly-15th rule ending 2025-06-05 generated a row due 2025-06-15.  That was
plan defect **D5**, and it died here: an occurrence the bound does not admit is
simply never emitted.

A COUNT bound counts OCCURRENCES the cadence names, including any the schedule
does not reach and never places.  "Stop after twelve" is a property of the
rule, not of how many rows the schedule happened to host.

The window, and the ONE answer ``period=None`` now gives (finding **D7**)
-------------------------------------------------------------------------

**It used to be two answers, and plan step C2-b2 collapsed them to one by
making the second unconstructible.**  A pay period's last covered day is now
DERIVED -- it is the day before the next payday
(:func:`app.services.pay_calendar.derive_periods`) -- so consecutive paydays
define adjacent intervals and the schedule TILES
``[opening_bound(), horizon()]`` with no hole and no overlap.  A day inside the
covered span therefore always has a period, and the SCHEDULE GAP that ledger
row D7 described stopped being a state a READER can see.  What was
policing it went with it: the ``SCHEDULE_GAP`` outcome, ``GenerationPlan.gaps``
and ``_recurrence_common.report_schedule_gaps`` (plan steps **C2-b2** /
**C5a**, which is recurrence **R-F10**).

So ``period is None`` means exactly one thing: the SAVED schedule does not
reach this occurrence.  Below the record that is for good, unless the owner
adds the paycheck that funds it (``_placement._funded_from_the_record``); past
the horizon it is ordinary rather than alarming, and on a perfectly healthy
schedule it happens constantly -- under
``PERIOD_STARTING_ON_OR_AFTER`` an occurrence dated after the LAST PAYDAY has
no paycheck to defer onto even though
:meth:`~app.services.pay_calendar.PayCalendar.period_containing` finds the day
covered, which is roughly one biweekly schedule in three (measured: any
schedule whose last period straddles a month boundary).  The next schedule
extend places it.

**Where the DERIVED calendar and the STORED columns disagree, this engine now
believes the derivation** -- and that MOVES MONEY.  Stated here rather than
discovered, because it is the whole risk surface plan step C2-b2 opened
(adversarial review, 2026-08-11, which measured all three shapes).

**All three are now UNCONSTRUCTIBLE, and the paragraph is kept as the record of
what the cutover crossed rather than as a live warning** (plan step
``pay_calendar:C4-c``).  Each was a STORED column disagreeing with the payday
set, and that step dropped both columns; there is one span and one ordinal,
computed on every read, so nothing is left to disagree.  *Until then this
paragraph said the states were unreachable because ``pay_period_write``
re-materialised the derivation on every write and "the owner's next payday
write REPAIRS them" -- true at the time and false since C4-c, which deleted
that machinery along with its subject.  The writer repairs nothing now because
there is nothing to repair.*  The three, as they were:

* **A HOLE was absorbed** (plan ledger row **P27**).  A stored ``end_date``
  short of the next payday left days uncovered; the derivation runs the
  preceding paycheck to the day before that payday, so an occurrence there
  seats against a real period id and generates a row where it used to be
  logged and skipped.
* **The stored CADENCE moved the horizon** (row **P28**).  The last period's
  derived end is the day before the PROJECTED next payday, one cadence on
  (``pay_calendar._derive.projected_payday``, spelled ``payday +
  cadence_days - 1`` until plan step ``pay_calendar:C14-c`` made the two ends
  one rule), so a stored cadence that no longer matched the stored end moved
  the generation window -- SHORTER losing the occurrences past the new horizon,
  LONGER seating rows in a paycheck whose stored span ended before their date.
  **This one has a survivor**: the cadence is still an input to the last
  period's PROJECTED end, so changing it still moves the horizon.  What is gone
  is the DISAGREEMENT -- there is no stored end for it to come apart from.
* **A stored ORDINAL was re-derived** (row **P26**).  ``period_index`` is a
  period's position in payday order, so a stored ordinal that was not
  ``0..n-1`` re-phased every ``Every N Periods`` rule -- including one naming a
  start period, which the plan's first statement of P26 did not cover.

Two consequences ride on the first two.  Where the change puts a SECOND
occurrence of one template into one paycheck, both rows are now GENERATED and
stored -- plan step **R17** re-keyed the unique index onto the occurrence, and
the refusal a 30-day-or-longer cadence used to earn went with it.  Where it
does not repeat, the row was generated with a date ``compute_due_date`` read
off the paycheck's two ENDPOINT months rather than off the occurrence this
module found, so it could be dated in the wrong month entirely -- plan ledger
row **D18**, closed by recurrence plan step **R5-a**, which dates a row from
the occurrence it answers.  Both are measured and pinned by ``TestALegacyScheduleHole``
in ``test_recurrence_engine.test_legacy_schedule_hole``.  Of the three shapes only
the HOLE ever had a detector -- ``scripts/integrity_check.py`` **BA-07**, a
query over the stored column -- and it died with that column at plan step
C4-c, by which point it had no subject either.

:func:`occurrence_placements` generates through the schedule's HORIZON by
default, because that is the last day a placement can succeed at all.  A
caller that passes a later ``through`` gets those occurrences back explicitly,
each carrying ``period=None``.

Several occurrences in ONE paycheck, and why they are not collapsed
-------------------------------------------------------------------

**The condition is "a calendar month the schedule puts no payday in", which
begins at a 30-day cadence** -- not "a cadence longer than a month", which an
earlier draft of this docstring said and which is too narrow by a factor of
three.  It reaches both placements, differently:

* under ``CONTAINING_DATE`` a monthly bill at a 90-day cadence simply occurs
  three times inside one paycheck's span;
* under ``PERIOD_STARTING_ON_OR_AFTER`` -- today's ``Monthly First`` -- three
  months' occurrences DEFER onto the one paycheck that follows them.

Both are real obligations.  A monthly bill is owed monthly whatever the pay
cadence, and the reverse matcher walked PAYCHECKS instead of months, so it
emitted one row per paycheck and silently dropped the rest: 12 rows for 36
months of rent, measured on the R1 baseline's own 90-day schedule.  That was
defect D3, and for ``Monthly First`` it went unmeasured until plan step R3
added the missing oracle shapes.

``budget.transactions`` HOLDS them since plan step **R17**:
``idx_transactions_template_scenario_occurrence`` was made UNIQUE over
``(template, scenario, occurs_on)``, and since step#5216 a row with a place in
its line is keyed by that place instead (``..._place``, :func:`_numbered`),
which is the same occurrence under a name a re-dating does not change.  The
index before R17 was keyed on the wrong
column -- it is a generation-idempotency guard, and a generated row's identity
is its OCCURRENCE, not its paycheck -- which is what made a repeat unstorable
and what made a MOVED row vacate its own occurrence (ledger row **D57**).

**The rows stay separate; only the grid sums them** (developer ruling,
2026-08-07).  Summing at generation would fit today's index, and that is
exactly why it is tempting -- it buys the fit by destroying which month a
payment covers, by freezing an amount that may change mid-group, and by
putting one row in front of several events.  So the pairs are returned as
generated: this module answers "what does the cadence name", and presentation
is the display layer's.

**A bill funded IN ADVANCE is already expressible, and the claim that it was
not was measured false at plan step R8-a.**  This paragraph read "a third
placement -- the LAST paycheck on or before the occurrence -- is what a bill
funded in advance needs, and the axis does not have it: today's two values both
fund on or after" (plan ledger row **D20**).  Both halves are wrong.
``CONTAINING_DATE`` funds from the paycheck whose span COVERS the occurrence,
so its payday is on or before that date by construction -- measured over five
pay cadences, 0 of 305 seated occurrences funded after theirs.  And the remedy
it named is not a third rule: ``PayCalendar.period_starting_on_or_before``
disagreed with ``period_containing`` on 0 of 8,460 days of a tiling calendar,
because derived periods TILE, and past the horizon it answers the LAST saved
paycheck -- which would seat every future occurrence of every rule in one.

What the axis genuinely cannot say is a LEAD: fund from a paycheck EARLIER than
the one containing the occurrence, so rent due 1 August is paid from the 17
July paycheck rather than the 31 July one.  D20 closed on the measurement and
that capability carries its own ledger row.

Each occurrence's PLACE in its line (step#5216, ruling#5682)
------------------------------------------------------------

A schedule's line is its occurrences in order, 1st, 2nd, 3rd..., and the walk
names each date's place in it (:class:`Occurrence`), counted from the place
each set of the schedule's terms begins at
(:attr:`~._stretch.ResolvedStretch.from_place`, ruling#5685).
ruling#5682 is what the numbering is for: what the owner did to an
occurrence -- paid it, deleted it, gave it its own price or date -- belongs
to its place, so that a change of when bills fall due re-dates the same bills
rather than owing one twice or losing one.  This walk names the places; the
readers that match a row to its occurrence are what ask by them.

**One numbering for every unit, applied once**, between the per-month ceiling
and the bounds (:func:`_numbered`): an occurrence the ceiling drops is one the
rule does not name, so it takes no place, and a count bound stops at a place
(:meth:`~._bounds.EndsAfterOccurrences.admits`).  What the walk alone keeps,
unit by unit:

* ``MONTH`` / ``YEAR`` / ``WEEK`` -- the cadence's own dates, counted from
  ``starts_on``.
* ``PERIOD`` -- the owner's paydays (``paydays_from``) counted from
  ``starts_on``, so a payday a rebuild moves, with the paydays before it
  kept, keeps its place: the paycheck in the same position holds it.
* ``DUE_DATE`` -- the due dates of the card paid on each day, counted from
  ``starts_on``, so a corrected closing or due day keeps each
  due date's place while it moves no due date across ``starts_on``.  One that
  does shifts every later place by one: due the 1st rather than the 15th, a
  statement's Dec 1 falls before a repeat starting Dec 4, and the next
  statement's Jan 1 takes the place its Dec 15 held.

What a re-dating does beyond that -- which place its new dates start at, a
due date moved across ``starts_on``, and what a rebuild that drops paydays
before ``starts_on`` does to the count -- is the edit's to state on the
starting place, not this walk's to infer.

No Flask, no ORM, no clock, and no database read: what a unit's reference row
states comes from the reference cache, loaded once per process
(ruling#2748).
"""
from collections.abc import Iterator
from datetime import date
from itertools import chain, islice, takewhile, zip_longest
from typing import NamedTuple

from app.enums import (
    BusinessDayShiftEnum,
    RecurrenceUnitEnum,
)
from app.exceptions import ShekelError
from app.services.card_statement import DueDateSchedule, due_dates_of_each_card
from app.services.pay_calendar import (
    PayCalendar,
    paydays_from,
    paydays_in_month_through,
)
from app.services.recurrence._closing import Closing
from app.services.recurrence._months import (
    month_ordinal,
    months_per_step,
    walk_months,
)
from app.services.recurrence._resolution import ResolvedRecurrence
from app.services.recurrence._stretch import ResolvedStretch
from app.utils.by_day import ByDay
from app.utils.dates import CALENDAR_DATE_MAX, DAYS_PER_WEEK


class RecurrenceGenerationError(ShekelError):
    """A resolved recurrence names something this engine cannot generate.

    A broken invariant rather than bad user input, and deliberately NOT
    :class:`~app.services.recurrence.RecurrenceResolutionError`: nothing
    failed to resolve.  The value is well-formed and its cadence is
    understood; what it asks for is a walk this step does not implement (a
    business-day shift, whose first author is plan step R8) or one that cannot
    terminate (a non-positive interval, which
    ``ck_recurrence_stretches_positive_interval`` and the write door both refuse,
    so only a hand-built value can carry it).

    Raised rather than ignored because both alternatives are worse than an
    error: silently dropping the shift would date a bill on a day the user
    said it does not fall on, and a zero interval would spin forever emitting
    the same date.
    """


class Occurrence(NamedTuple):
    """One occurrence a rule names: its place in the schedule's line, and its date.

    What :func:`occurrences` yields (step#5216, ruling#5682).  The place is
    the occurrence's identity -- the 1st, 2nd, 3rd... -- and the date is when
    it falls due under the schedule's current dates, so a change of dates
    moves the date and keeps the place.

    Attributes:
        place_in_line: Its place in the line, counted from
            :attr:`~._stretch.ResolvedStretch.from_place` over
            every date the walk names.
        day: The date the cadence names.  For the ``PERIOD`` unit the
            paycheck's own payday, or the day typed for the first; see the
            module docstring.
    """

    place_in_line: int
    day: date


def _week_walk(anchor: date, interval_n: int) -> Iterator[date]:
    """Yield *anchor*, then every ``7 * interval_n`` days, through the calendar.

    **Bounded at** :data:`~app.utils.dates.CALENDAR_DATE_MAX` **on day
    ORDINALS, exactly as** :func:`~._months.walk_months` **bounds the month
    walk on month ordinals** (plan step R8-b), so the three walks stop at one
    day and :func:`_of_terms` stays the only place a RULE's bound is applied.
    It was bounded by ``date`` itself until the unit became authorable, and
    that was two 500s waiting on the preview and on save: the stride was a
    ``timedelta``, which raises ``OverflowError`` for an interval the form's
    box admits (measured at 2,147,483,647, the column's own ceiling), and a
    stride that stepped past ``date.max`` raised at the next yield.  Integers
    carry any stride, and an ordinal past the bound is never turned into a
    ``date``, so neither can be reached.

    Args:
        anchor: The first occurrence.
        interval_n: Weeks between occurrences.  Must be positive.

    Yields:
        Occurrence dates, ascending, until the consumer stops pulling or the
        walk leaves the calendar.  A stride carrying the second occurrence
        past that point fires ONCE, the answer
        :func:`~._months.walk_months` gives a month stride that does.
    """
    for ordinal in range(
        anchor.toordinal(), CALENDAR_DATE_MAX.toordinal() + 1,
        DAYS_PER_WEEK * interval_n,
    ):
        yield date.fromordinal(ordinal)


def _period_walk(
    terms: ResolvedStretch, calendar: PayCalendar,
) -> Iterator[date]:
    """Yield the payday of every paycheck this rule fires in.

    The ``PERIOD`` unit's occurrences, before :func:`_opened` gives the first the
    day it is due where that is not its payday, and the reason
    :func:`occurrences` takes a calendar at all (finding D9): every
    ``interval_n``-th payday the calendar knows
    (:func:`~app.services.pay_calendar.paydays_from`), counted from the paycheck
    ``starts_on`` falls in.

    **The first occurrence IS the phase** (step#1084).  An index modulo the
    interval stood for it until then, derived from the same date and read here
    alone; a payday below the record has no index, and a rule that starts on a
    payday is in phase there by construction.

    **``starts_on`` falls in the paycheck this walk yields first**, and that is
    structural rather than checked: ``_resolution._first_occurrence`` asks this
    same sequence for its first payday, and answers that payday or, where its
    owner typed another day of that paycheck, the day typed (**ruling#6630**).

    **It names paydays on both sides of the saved schedule.**  Past the
    horizon since plan step R16-b-1: the horizon is a MATERIALISATION boundary,
    not a fact about the cadence, and a walk that stopped there answered an
    every-paycheck rule 62 dates where that owner is paid 255 (measured on a
    production clone, 2026-08-27), with nothing to say it had.  Below the
    record since step#1084, for an owner who has stated when their paychecks
    began (ruling#446): the paycheck engine prices those paydays, so a rule has
    to be able to name them.  A payday no saved paycheck holds is a fact about
    PLACEMENT, and no row is written for it.

    **The per-month ceiling is applied here**, because "the Nth payday of its
    month" counts every payday the calendar knows, the ones this rule's phase
    skips included, and only this walk sees those (:func:`_numbered_in_month`).
    So "every paycheck, at most 2 a month" is a month's first two paychecks
    whatever paycheck the rule started on, which is what an employer taking a
    benefit premium on the first two paychecks of each month does.

    **That is the developer's amendment to R-SAL29** (2026-09-13), and an
    adversarial review of plan step salary:R15-a is why: the ceiling first
    counted the rule's own occurrences, which agrees with the calendar from a
    rule's second month on and disagrees in its FIRST month whenever the rule
    starts on a month's second or later payday -- a ``$100.00`` allowance
    started 2026-07-16 would have been paid on 2026-07-30 too, July's third
    payday, which is ledger row **D59**'s defect for one month.  The cost the
    amendment accepts: "every 2 paychecks, at most 1 a month" admits an
    in-phase paycheck only when it is also its month's first, so a month whose
    first payday is out of phase gets none.  No consumer composes the two.

    **Before :func:`_numbered` and :func:`_of_terms`, and the order is the
    semantics.**  A count bound counts occurrences the cadence NAMES (ruling
    R-R6), and an occurrence the ceiling drops is one the rule does not name
    -- so it takes no place in the line (step#5216), and "at most 2 a month,
    for 12 occurrences" runs six months, not five and a third.

    Why a ceiling rather than a new unit or placement: the cadence a payroll
    benefit is taken on has no spelling on the two axes (ledger row **D59**),
    and the candidates that stayed on them were measured wrong: a semi-monthly
    unit placed on the first paycheck on or after the 1st and the 16th agrees
    with the developer's 2026 paydays and then skips the WRONG paycheck in a
    month whose paydays fall on the 1st, 15th and 29th (his July 2027), and a
    set-valued placement would make one occurrence two rows.

    Args:
        terms: The terms, repeating by paycheck.
        calendar: The owner's pay-period schedule.

    Yields:
        Qualifying paydays, ascending, through
        :data:`~app.utils.dates.CALENDAR_DATE_MAX`, where the other walks stop.
    """
    ceiling = terms.max_per_month
    numbered = _numbered_in_month(calendar, terms.starts_on)
    for payday, position in islice(numbered, 0, None, terms.interval_n):
        if ceiling is None or position <= ceiling:
            yield payday


def _numbered_in_month(
    calendar: PayCalendar, starts_on: date,
) -> Iterator[tuple[date, int]]:
    """Yield each payday from *starts_on* on beside its position in its month.

    The position is a running tally, so numbering a payday costs one addition
    where asking the calendar again cost a month's search each (finding#1492).
    It is seeded from the calendar, because the walk may open on a month's
    second payday, and that one is the month's second whatever this rule names.

    Args:
        calendar: The owner's pay-period schedule.
        starts_on: The rule's first occurrence.

    Yields:
        ``(payday, position)``, ascending, the position counted from 1 over
        every payday the calendar knows
        (:func:`~app.services.pay_calendar.paydays_in_month_through`).
    """
    month: tuple[int, int] | None = None
    position = 0
    for payday in paydays_from(calendar, starts_on):
        if month is None:
            position = len(paydays_in_month_through(calendar, payday))
        elif month == (payday.year, payday.month):
            position += 1
        else:
            position = 1
        month = (payday.year, payday.month)
        yield payday, position


def _due_date_walk(
    terms: ResolvedStretch, due_dates: ByDay[DueDateSchedule | None],
) -> Iterator[date]:
    """Yield every statement due date on or after ``starts_on``, ascending.

    The ``DUE_DATE`` unit's occurrences (plan step credit_card:CC-6): the
    card's :class:`~app.services.card_statement.DueDateSchedule`, which
    yields in date order with no date twice and stops at
    :data:`~app.utils.dates.CALENDAR_DATE_MAX`, as the three siblings do.  A payment moved
    from one card to another falls due on each one's dates while it is on it
    (:func:`~app.services.card_statement.due_dates_of_each_card`).

    Args:
        terms: A due-date repeat's terms.
        due_dates: The schedule of the card it pays, by the day.

    Returns:
        The due dates on or after ``terms.starts_on``.

    Raises:
        RecurrenceGenerationError: When the schedule is not attached.  The
            read pass attaches it (``BalanceContext.resolved_for``); a value
            without it came round that door, and walking it as empty would
            read as a card payment that never falls due.
    """
    if all(schedule is None for schedule in due_dates.answers):
        raise RecurrenceGenerationError(
            f"a repeat on each statement's due date starting "
            f"{terms.starts_on} was walked without its card's due dates.  "
            f"The read pass attaches them (BalanceContext.resolved_for); a "
            f"value resolved round it has no dates to walk, and walking none "
            f"would read as a card payment that never falls due."
        )
    return due_dates_of_each_card(due_dates, terms.starts_on)


def _unbounded(
    terms: ResolvedStretch, calendar: PayCalendar,
    due_dates: ByDay[DueDateSchedule | None],
) -> Iterator[date]:
    """Return every date one set of terms names, before any closing bound.

    Total over :class:`~app.enums.RecurrenceUnitEnum`: every member has a
    walk, and an unrecognised value raises rather than returning an empty
    sequence that would read as "this rule never fires".  The per-month ceiling
    is part of what a rule names, and the paycheck walk applies it itself.

    Args:
        terms: The terms.
        calendar: The owner's pay-period schedule.
        due_dates: The due dates of the card it pays, by the day, for a repeat on them.

    Returns:
        An ascending iterator of occurrence dates, unbounded for every unit in
        the sense that nothing about the SCHEDULE stops one -- plan step
        R16-b-1 removed the ``PERIOD`` unit's exception, which was a SILENT
        truncation at the saved horizon rather than a bound anything had
        chosen.  Every walk finally runs out at
        :data:`~app.utils.dates.CALENDAR_DATE_MAX` (the ``WEEK`` walk since
        plan step R8-b).

    Raises:
        RecurrenceGenerationError: When *terms* name a unit this engine
            does not walk.
    """
    if terms.unit is RecurrenceUnitEnum.PERIOD:
        return _period_walk(terms, calendar)
    return _dated_walk(terms, due_dates)


def _dated_walk(
    terms: ResolvedStretch, due_dates: ByDay[DueDateSchedule | None],
) -> Iterator[date]:
    """Return the raw dates of a unit whose occurrences are not paydays.

    Args:
        terms: The terms, their unit any but ``PERIOD``.
        due_dates: See :func:`_unbounded`.

    Returns:
        The dates its cadence names, ascending, before any bound.

    Raises:
        RecurrenceGenerationError: See :func:`_unbounded`.
    """
    unit = terms.unit
    if unit is RecurrenceUnitEnum.WEEK:
        return _week_walk(terms.starts_on, terms.interval_n)
    if unit is RecurrenceUnitEnum.DUE_DATE:
        return _due_date_walk(terms, due_dates)
    # The day of each month the rule MEANS, read through the ONE accessor that
    # joins ``starts_on`` to ``nominal_day`` and the weekday reading (plan
    # steps R7a and R8-c).  It was open-coded here until the display describer
    # needed the same join: two copies of "which of these fields holds the
    # day" is how a rule comes to fire on the 31st and read as the 30th -- or,
    # until R8-c, on the 17th while meaning the third Tuesday (plan ledger row
    # D29).  It answers ``None`` for a unit with no month coordinate, which
    # after the two returns above means a unit this engine has no walk for
    # -- so ONE refusal covers both, and ``walk_months`` is never handed a
    # ``None`` to fail on three frames down with a bare ``TypeError``.
    coordinate = terms.month_coordinate
    if coordinate is None:
        raise RecurrenceGenerationError(
            f"recurrence unit {unit!r} has no occurrence walk: it is not "
            f"PERIOD, WEEK or DUE_DATE and it names no day of a month.  Every "
            f"member of RecurrenceUnitEnum must have a walk -- returning nothing "
            f"would read as a rule that never fires -- and walking a "
            f"month-measured cadence without its coordinate would fire it on "
            f"a fabricated day."
        )
    # Seeded at ``starts_on``'s own month, so the first date this yields IS the
    # authored first occurrence -- by construction rather than by two
    # implementations agreeing.  **Until plan step R7c-b there WAS a second
    # implementation**: ``_resolution._calendar_anchor`` walked these same month
    # ordinals to derive the anchor on every read, and the two agreed because
    # they shared ``_months``.  The date is authored now, so the derivation is
    # deleted and there is nothing left to share it with.  **The STRIDE** was a
    # second copy of its own: this function computed ``interval_n *
    # MONTHS_PER_YEAR`` for a YEAR cadence while the anchor took one off the
    # pattern table, so ``months_per_step`` states it once.  A YEAR cadence is
    # that walk with a twelve-month stride; there is no separate year
    # arithmetic, so leap-day clamping is the month clamp and cannot diverge
    # from it.
    #
    # ``months_per_step`` is partial over the enum and is NOT guarded here,
    # because reaching this line already proves membership: ``month_coordinate``
    # answers non-``None`` only for ``_frequency.has_day_of_month_coordinate``,
    # which reads the unit's ``ref.recurrence_units.has_day_of_month`` -- a
    # column the database GENERATES from the same ``months_per_unit`` that
    # function reads (ruling#2748; until step#2302 both read one
    # code tuple, ``_months.MONTH_SPANNING_UNITS``).  A guard whose only
    # reachability condition is "two hand-written sets disagree" is the fence
    # this project removes rather than tests, and an adversarial review of plan
    # step R7b-1 named it: the fact has one home, so the state is
    # unconstructible rather than merely unreached.
    start = month_ordinal(terms.starts_on)
    return walk_months(
        start, coordinate.date_in, months_per_step(unit, terms.interval_n),
    )


def _opened(
    admitted: Iterator[date], terms: ResolvedStretch,
) -> Iterator[date]:
    """Yield each of *admitted*, none before the day the first is due.

    **Only a repeat by paycheck has a date to move**: its walk names paydays, and its
    first can be due on a later day of its paycheck, the one its owner typed
    (**ruling#6630**).  Every other walk begins on ``starts_on`` or after it.

    After :func:`_period_walk`'s ceiling, which counts a month's PAYDAYS: one due Mar 2 in the
    paycheck of Feb 27 is among February's, not March's.  Every payday after the first is
    past that paycheck, so the dates stay in order.

    Args:
        admitted: The dates of *terms* after their ceiling, ascending.
        terms: The terms, read for the day they start.

    Yields:
        The days its occurrences are due, ascending.
    """
    for day in admitted:
        yield max(day, terms.starts_on)


def _numbered(
    admitted: Iterator[date], terms: ResolvedStretch,
) -> Iterator[Occurrence]:
    """Yield each of *admitted* with its place in the schedule's line.

    **The one place a place is given** (step#5216), for every unit alike:
    the first date *terms* name holds
    :attr:`~._stretch.ResolvedStretch.from_place` and each after
    it the next place.  After the walk's ceiling, so an occurrence the
    per-month ceiling drops takes no place, as it takes none of a count;
    before :func:`_of_terms` asks the closing, so a count bound stops at a place.

    Args:
        admitted: The days the terms' occurrences are due (:func:`_opened`), ascending.
        terms: The terms, carrying their first place.

    Yields:
        One :class:`Occurrence` per date, places consecutive and ascending.
    """
    for place_in_line, day in enumerate(admitted, start=terms.from_place):
        yield Occurrence(place_in_line=place_in_line, day=day)


def _of_terms(
    terms: ResolvedStretch, walk: Iterator[date], closing: Closing, through: date,
) -> Iterator[Occurrence]:
    """Yield the occurrences of one set of *resolved*'s terms, stopped by any bound.

    The ONE place a bound is applied, so the four walks cannot come to
    disagree about what a closing bound means.

    **What stops one set of terms stops the rest of THAT set, and never the line's**
    (step#5218).  Within a set, dates and places rise together, so the first occurrence
    past *through*, past the set's last place or refused by the closing is the last one
    worth asking about.  Across sets the dates can fall as the places rise: rent of
    $1,200.00 due Feb 25, still unpaid, then the 10th from Mar 10, then a next due typed as
    Feb 20 for the 3rd, puts the 3rd before the 2nd.

    **It asks the whole CLOSING since plan step R7d-d, and gained no
    parameter doing it.**  A definition can be stopped by something it did not
    author -- a recurring transfer into a loan stops when the debt does -- and
    that stop is carried by the value this function already reads
    (:class:`~app.services.recurrence.Closing`) rather than threaded past it.
    The alternative considered and refused was an optional ``narrowed_by=``
    argument here: it would have left every walking caller one forgotten
    keyword away from a plausible answer that admits occurrences the loan does
    not, with nothing to raise on.  A value cannot be forgotten.

    **A count bound stops at a place** (step#5216): a line whose current dates start
    later has spent the places before it, so "after 12 times" re-dated from
    the 6th place walks seven more, not twelve.

    Args:
        terms: The set of terms.
        walk: Every date they name, ascending (:func:`_unbounded`).
        closing: What stops the line.
        through: The last day the caller asked about.

    Yields:
        The occurrences, ascending by place and by date.
    """
    for occurrence in _numbered(_opened(walk, terms), terms):
        if occurrence.day > through or not terms.names(occurrence.place_in_line):
            return
        if not closing.admits(
            place_in_line=occurrence.place_in_line, occurrence=occurrence.day,
        ):
            return
        yield occurrence


def _require_generable(resolved: ResolvedRecurrence) -> None:
    """Refuse a resolved value this engine cannot honour, before any walking.

    The refusals every entry point makes FIRST, in one place so the
    composition cannot answer where :func:`occurrences` would raise -- which
    it did until a neutral review measured it: an empty schedule short-circuits
    to ``()`` before any occurrence is generated, so a business-day shift or a
    zero interval was silently accepted there and refused everywhere else.

    **A THIRD refusal left at plan step R7c-b, and it left by becoming
    UNCONSTRUCTIBLE rather than by being dropped.**  It checked that
    ``nominal_day`` clamped to the day ``starts_on`` carries -- a pair that says
    one thing twice, which the schema could not fully express and so a guard
    stood in for.  That step completes ``ck_recurrence_stretches_nominal_day`` with
    the clamp equality and moves the in-memory half into
    :meth:`~._stretch.ResolvedStretch.__post_init__`, so the value cannot
    exist and there is no state for a walk-time fence to catch.  A guard whose
    only reachability condition is "somebody built the pair by hand" is the
    fence this project removes rather than tests.

    Args:
        resolved: The recurrence's two-axis meaning.

    Raises:
        RecurrenceGenerationError: When any of its terms ask for a business-day
            shift (plan step R8 is its first author), or hold an interval that is
            not positive.
    """
    for terms in resolved.stretches:
        _require_walkable(terms)


def _require_walkable(terms: ResolvedStretch) -> None:
    """Refuse one set of terms this engine cannot honour (:func:`_require_generable`).

    Args:
        terms: The terms.

    Raises:
        RecurrenceGenerationError: See :func:`_require_generable`.
    """
    if terms.shift is not BusinessDayShiftEnum.NONE:
        raise RecurrenceGenerationError(
            f"business-day shift {terms.shift!r} is not implemented: plan "
            f"step R8 adds the weekend/holiday adjustment, and it needs a "
            f"holiday source this step does not have.  Generating the "
            f"unshifted dates instead would silently date every occurrence "
            f"on a day the rule says it does not fall on."
        )
    if terms.interval_n < 1:
        raise RecurrenceGenerationError(
            f"recurrence interval_n must be positive, got "
            f"{terms.interval_n}.  A non-positive interval emits the same "
            f"date forever, so this is refused rather than allowed to spin; "
            f"ck_recurrence_stretches_positive_interval and "
            f"app.services.recurrence.resolve both refuse it upstream, so "
            f"only a hand-built value reaches here."
        )


def _short_of(
    following: ResolvedStretch | None, terms: ResolvedStretch, walk: Iterator[date],
) -> Iterator[date]:
    """Return *walk*, of *terms*, up to where *following* takes over a card's due dates.

    **A due date is one payment's** (step#5218).  Two sets of terms on due dates walk the
    same dates, each day's own card's, and which date a place has moves when a card's terms
    are corrected.  A payment sent to the Visa until Mar 13 and to the Amex since: the
    Visa's Mar 10 corrected to the 20th is a day the Amex is paid on, and read on to its
    next date it would be the Amex's Mar 27, which is the next set's first.

    Args:
        following: The set after *terms*, or ``None`` for the newest.
        terms: The set *walk* is of.
        walk: The dates it names, ascending.

    Returns:
        The dates; every one of them unless both sets repeat on due dates.
    """
    if following is None or not (
        terms.unit is following.unit is RecurrenceUnitEnum.DUE_DATE
    ):
        return walk
    return takewhile(following.starts_on.__gt__, walk)


def occurrences(
    resolved: ResolvedRecurrence,
    calendar: PayCalendar,
    *,
    through: date,
) -> Iterator[Occurrence]:
    """Return the occurrences this line names through *through*, in the order of their places.

    The forward half of the redesign's generation model.  Walks each set of the line's
    terms in turn (step#5218, ruling#5374): its own
    cadence from its :attr:`~._stretch.ResolvedStretch.starts_on` under its
    per-month ceiling (:func:`_unbounded`, plan step salary:R15-a), its
    first given the day it is due (:func:`_opened`) and each date its place in the
    schedule's line (:func:`_numbered`, step#5216), through the last place it governs; then
    the line's whole
    :attr:`~ResolvedRecurrence.closing` -- the bound its owner authored AND any
    stop derived from its destination -- and the caller's window (:func:`_of_terms`).  See
    the module docstring for what an occurrence IS under each unit, and for what
    its place keeps.

    **Ascending by PLACE, and by date only within one set of terms**: a bill still unpaid
    from before a change of day can be due after the next one.  A reader that wants the
    next by date asks for the least date.

    **"Nothing before ``starts_on``" holds for EVERY unit, since plan step
    R7c-b.**  It held for the calendar units only while the ``PERIOD`` unit
    anchored on a BOUND (ruling R-R8) whose paycheck's payday could be earlier
    -- one field with two meanings, plan ledger row **D6**.  ``resolve``
    normalises that date onto the paycheck's own payday now, so ruling R-R6's
    "occurrence-bounded" holds on both sides for all four units and the
    asymmetry is gone rather than documented.

    **There is no LOWER window argument, and each CALLER that has one applies
    it.**  The production paths that state a lower bound narrow generation to a
    window the RULE does not state: both unarchive paths, both regenerate
    paths, ``period_population``'s batch boundary, the preview's display
    choice, and ``recurring_view``'s ``as_of``.  The paths that state NOTHING
    pass ``None`` since plan step R4b-1 -- the template create path,
    ``generate_transfers_for_all_periods`` and ``rows_to_generate_in_period`` --
    because the two defaults ``resolve_generation_plan`` used to apply were
    already inside the anchor.  That is a per-call display / regeneration
    boundary rather than a property of the recurrence, and conflating the two
    is how defect D2 happened -- so it stays out of here.  Plan step R4a's
    adapter applied it for its callers; plan step R4b-2 deleted the adapter,
    and each caller now filters on the placed period's ``end_date``, which is
    the same predicate the reverse matcher applied to its candidate list.

    Refuses its impossible-to-honour inputs EAGERLY rather than on the first
    ``next()``: a caller that builds the iterator and passes it on would
    otherwise see the failure surface somewhere else entirely.

    Args:
        resolved: The recurrence's two-axis meaning, from
            :func:`app.services.recurrence.resolve`.
        calendar: The owner's pay-period schedule.  Required for the
            ``PERIOD`` unit, whose occurrences are paydays (finding D9), and
            unread by the other four.
        through: The last day to generate through.  Required, and there is
            deliberately no default: an unbounded walk over a calendar unit
            does not terminate.

    Returns:
        An iterator of :class:`Occurrence` values, each date with
        its place in the line, ascending by place, consecutive within a set of terms from
        its :attr:`~._stretch.ResolvedStretch.from_place`.  Empty when *through*
        precedes every set's first date, when the value's closing admits none of
        them, or -- for the ``PERIOD`` unit -- when the owner has no payday at
        all.  **It is COMPLETE through *through* since plan step R16-b-1**, up to
        :data:`~app.utils.dates.CALENDAR_DATE_MAX`, past which this application
        names no date: the ``PERIOD`` walk used to stop at the SAVED schedule's
        horizon and say nothing, so a caller asking past it was answered short
        (62 dates against 255, measured on a production clone 2026-08-27).  The
        schedule having "not got there yet" is a fact about PLACEMENT
        (:func:`place` answering ``None``), never about whether the cadence
        fires.

    Raises:
        RecurrenceGenerationError: See :func:`_require_generable`, plus a unit
            with no walk (:func:`_unbounded`).
    """
    _require_generable(resolved)
    # A list, so that a set with no walk is refused here and not at its first date.
    walks = [
        (terms, _short_of(following, terms, _unbounded(
            terms, calendar, resolved.due_dates,
        )))
        for terms, following in zip_longest(resolved.stretches, resolved.stretches[1:])
    ]
    return chain.from_iterable(
        _of_terms(terms, walk, resolved.closing, through) for terms, walk in walks
    )


__all__ = [
    "Occurrence",
    "RecurrenceGenerationError",
    "occurrences",
]
# The placement half -- ``OccurrencePlacement``, ``place`` and the two
# compositions -- lives in ``_placement`` since plan step salary:R15-a (a pure
# move; see that module's docstring).
