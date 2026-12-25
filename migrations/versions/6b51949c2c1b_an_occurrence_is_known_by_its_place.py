"""an occurrence is known by its place in its schedule's line

Revision ID: 6b51949c2c1b
Revises: e5a91c7d3f28
Create Date: 2026-12-22

Step#5216, task#5687 (ruling#5682, ruling#5685).  A recurring definition's
occurrence is known by its PLACE in its schedule's line (the 1st, 2nd, 3rd...),
not by its date, so a change of when the bills fall due re-dates the same bills:
none is owed twice and none is lost.  Keyed on the date, a day change left the
old row answering a date nobody asked about (finding#1565, finding#5196).

Review: Josh, 2026-12-22 -- APPROVED (8:25 AM EST, in step#5216's session):
presented as the place key replacing the date key on both row tables, with two
corrections to the card's plan measured on that morning's production copy --
the three paid rows dated before their schedule's start take no place (the
count of an "ends after N" bill still starts at its start, as it does today),
and a one-off definition's rows keep the date key, narrowed rather than
dropped.  Offered beside it and not picked: giving those three rows the line's
first three places.  Destructive under the migration rules (a unique index
dropped and re-created narrower on each table), and approved as such.
Review: Josh, 2026-12-22 -- APPROVED (ruling#5996, 3:26 PM EST): the transfers'
date key is dropped, not narrowed; the bills' stays narrowed.  It narrowed both
until task#5915 found that clearing a transfer's schedule can leave two real
payments on one date, which the narrowed key refuses.
Review: Josh, 2026-12-23 -- APPROVED (ruling#6442): the bills' date key covers
one-off rows alone, those no repeat wrote (``first_due_on`` NULL), and a row with
a place says the day it was first due (a CHECK on each table).  It covered every
dated row with no place until task#6406 found that a change of how often a bill
repeats can take two rows on one date out of its schedule, which that key
refuses.  Approved to be run up and down on a copy of production first, and to
stop if any figure moved.

What it does
------------

1. ``budget.recurrence_rules.starts_at_place``: where the schedule's current
   dates start in its line.  ``NOT NULL``, 1 for every rule (the database
   default, which a new schedule's line takes too): no rule has been re-dated
   under the place model yet, and nothing is inferred for one re-dated before
   it (below).
2. ``budget.transactions.place_in_line`` and ``budget.transfers.place_in_line``:
   which place each row answers, backfilled below.
3. Per table, ``idx_<table>_template_scenario_place``, unique on
   ``(template, scenario, place)`` over live rows with a place.  The date key
   ``idx_transactions_template_scenario_occurrence`` is narrowed to one-off rows
   (dated, with no place, and ``first_due_on`` NULL: no repeat wrote them,
   ruling#6442), and its transfer twin is dropped (ruling#5996): once a
   transfer's schedule is cleared its transfers hold no place, and a re-dating
   can have left two of them on one date, each a real payment.  No door clears
   a bill's schedule (ruling **R-BAL23**).  The undated key is unchanged.
4. The CHECKs: a place is at least 1, only a dated row of a definition has
   one, and a row with one has a ``first_due_on``; a starting place is at least
   1.  A row given a place that holds no ``first_due_on`` takes its
   ``due_date``, which every reader reads for it already
   (``GenerationSchedule.is_left_over``), so no answer changes.

Which place each row takes
--------------------------

**A row's place is the place the walk gives its own date** (``occurs_on``), and
nothing else decides it, so this translates today's identity exactly: a row
that answers an occurrence today answers that occurrence's place, and one that
answers none answers no place.  No figure moves, and two live rows cannot take
one place: the date key held one live row per date, and the walk gives each
date one place.  Every kind, with what the 2026-12-22 production dump held
(every row of every definition, live or deleted, any scenario):

* **A row on a date its schedule's walk names takes that date's place.**  807
  live rows: every one of them.
* **An undated row takes none**, and keeps the paycheck key it had.  12 live, 51
  deleted (the deleted ones all of one archived definition).
* **A row on a date the walk does not name takes none**, and is off the
  schedule.  4 live, all of one monthly rule and all dated before its start: the
  rule's day moved from the 7th to the 12th, leaving three paid months on the
  7th and a cancelled 7th beside the paid 12th in the month of the change.
  Placing the three paid months as the line's earlier places would guess the
  line's old rhythm from its current one; the schedule's older versions are
  step#5218's, and the owner ruled they take none.  No row on an unnamed date
  sits after its rule's start, so no occurrence the walk names is left with a
  row on another day of its month and none on its own.
* **Every row of a definition with no rule takes none**: a one-off, a one-time
  transfer, a cleared cadence's survivor.  Its identity is the day somebody gave
  it (ruling **R-BAL25**, **R-BAL94**), which the narrowed date key keeps to one
  live row on ``transactions`` where no repeat wrote it, or its paycheck where
  nobody did (``e5a91c7d3f28``, which runs first and clears most of these days).
  125 dated live rows then (8 of their definitions hold 2 to 8), 2 undated.

**Counted before any bound**: a row past an end date or a count, or on a date a
loan's payoff stops, takes the place the line numbers it, so a later change of
the bound cannot strand it.  The per-month ceiling is applied first, as the
walk applies it: an occurrence it drops takes no place in the line.

The walk, frozen
----------------

The backfill reads raw SQL and walks THIS module's copy of the walk's date
arithmetic as it stands at this revision (``app/services/recurrence/
_occurrence.py`` at step#5216's task#5686), never the live walk: an import here
would change this migration's meaning the day the walk changes, and replaying a
dump stamped before this revision would then compute different places or fail
outright, the defect ``48e2c7ee593d`` records.  Every unit is walked:

* **month and year**: one date per stepped month from ``starts_on``'s month,
  the stride its unit's ``months_per_unit`` times ``interval_n``, each month's
  date its day clamped, its nth weekday or its last weekday;
* **week**: ``starts_on`` and every ``7 * interval_n`` days;
* **every paycheck**: the owner's saved paydays from the paycheck holding
  ``starts_on`` (the first one, below the schedule's opening), every
  ``interval_n``-th by position;
* **a card's due dates**: each statement's due date on or after ``starts_on``,
  from the card's dated terms.

A per-month ceiling admits a month's first N paydays on the owner's calendar, and
goes with a paycheck rule alone.

**Five shapes are refused rather than guessed**, each named, with nothing
changed.  The first three turn on paydays the schedule's era grid works out, which
this module does not copy:

* a paycheck rule whose start falls after its owner's last saved payday without
  being one, holding a row dated on that payday: whether its line starts there or
  at the next projected payday depends on where the last saved paycheck ends;
* a paycheck rule that starts before its owner's first saved payday, holding a
  dated row, where the owner has said their paychecks began before it: the live
  walk starts on one of those earlier paydays (step#1084), so its first place is
  there and the first saved payday's is a later one (step#5216, its task#6943);
* a paycheck rule with a per-month ceiling, holding a dated row, whose line names
  a payday in the month of its owner's first saved one, where the owner has said
  their paychecks began before it (``budget.pay_schedule.history_opens_on``): the
  live walk counts that month's earlier paydays too, back to the day stated, so
  the saved ones alone can admit a payday it drops and put every later place one
  too high (step#5216's review);
* a due-date repeat whose card has no terms, holding a dated row: the live walk
  refuses it too;
* a per-month ceiling on any repeat but one by paycheck, whether it owns a row or
  not (ruling#6631, step#5216's task#6623): no page of this revision reads one,
  and clearing it here would plan every week of a bill its owner limited.

None on the 2026-12-22 dump, whose 13 rules with a ceiling are all payroll lines
taken by paycheck, which own no row.

Downgrade
---------

Restores the date key over every dated live row, after refusing when two live
rows of one definition share a date (a re-dating can now leave them, and the
old key cannot hold them), and drops the columns.  A ``first_due_on`` the upgrade
filled stays: it is the ``due_date`` the older code reads in its place.

**It undoes the upgrade only until a schedule is first re-dated.**  Until then each
place is this revision's reading of its row's date, and nothing is lost.  A
re-dating leaves an unpaid bill whose new day has passed on its old one
(ruling#5204), a date its schedule no longer names: the place alone says which
occurrence it answers, so the older code can delete it or plan that occurrence
again.  From then on the way back is the backup taken before this revision.
"""
import calendar
import heapq
from collections import defaultdict
from datetime import date, timedelta

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "6b51949c2c1b"
down_revision = "e5a91c7d3f28"
branch_labels = None
depends_on = None

#: The place a line's first occurrence holds (``recurrence.FIRST_PLACE_IN_LINE``
#: at this revision).
_FIRST_PLACE = 1
_DAYS_PER_WEEK = 7
_MONTHS_PER_YEAR = 12
_ONE_DAY = timedelta(days=1)
#: ``card_statement._LONGEST_DUE_AFTER_CLOSE`` at this revision: no statement
#: falls due more than 28 days after it closes.
_LONGEST_DUE_AFTER_CLOSE = timedelta(days=28)
#: ``utils.dates.CALENDAR_DATE_MAX`` at this revision, where every walk stops.
_CALENDAR_DATE_MAX = date(2100, 12, 31)

# (table, its template column, the template table)
_TABLES = (
    ("transactions", "template_id", "transaction_templates"),
    ("transfers", "transfer_template_id", "transfer_templates"),
)


class _Rule:  # pylint: disable=too-few-public-methods,too-many-instance-attributes
    """One recurrence rule's columns, as this revision stores them.

    Pylint: ``too-few-public-methods`` (0/2), ``too-many-instance-attributes``
    (13/7) -- a record of one SELECT's row, read flat by the walks below.
    """

    def __init__(self, row: sa.Row) -> None:
        """Take one row of :func:`_read_rules`' SELECT.

        Args:
            row: The row.
        """
        self.rule_id = row.id
        self.table = (
            "transactions" if row.transaction_template_id is not None
            else "transfers"
        )
        self.template_id = (
            row.transaction_template_id if self.table == "transactions"
            else row.transfer_template_id
        )
        self.user_id = row.user_id
        self.unit = row.unit_name
        self.months_per_unit = row.months_per_unit
        self.interval_n = row.interval_n
        self.starts_on = row.starts_on
        self.nominal_day = row.nominal_day
        self.weekday_reading = row.weekday_reading
        self.max_per_month = row.max_per_month
        self.history_opens_on = row.history_opens_on
        self.card_id = row.to_account_id


# ---- the calendar arithmetic, as ``app.utils.dates`` states it here ----------

def _month_ordinal(day: date) -> int:
    """Return *day*'s absolute month ordinal (``utils.dates.month_ordinal``).

    Args:
        day: The date.

    Returns:
        ``year * 12 + month - 1``.
    """
    return day.year * _MONTHS_PER_YEAR + (day.month - 1)


def _year_month(ordinal: int) -> tuple[int, int]:
    """Return the ``(year, month)`` an ordinal names (``month_of_ordinal``).

    Args:
        ordinal: A month ordinal.

    Returns:
        The year and the 1-based month.
    """
    return ordinal // _MONTHS_PER_YEAR, ordinal % _MONTHS_PER_YEAR + 1


def _clamped_day(ordinal: int, nominal_day: int) -> date:
    """Return *nominal_day* in the ordinal's month, clamped to its length.

    Args:
        ordinal: A month ordinal.
        nominal_day: The day meant, 1-31.

    Returns:
        The date (``utils.dates.clamped_day``).
    """
    year, month = _year_month(ordinal)
    return date(year, month, min(nominal_day, calendar.monthrange(year, month)[1]))


def _grid_month_after(day: date, nominal_day: int) -> int:
    """Return the first month whose clamped *nominal_day* falls after *day*.

    ``utils.dates.grid_month_after``: the month on or before *day*'s grid day,
    plus one.

    Args:
        day: The date to place.
        nominal_day: The day the grid means, 1-31.

    Returns:
        A month ordinal.
    """
    ordinal = _month_ordinal(day)
    if _clamped_day(ordinal, nominal_day) > day:
        ordinal -= 1
    return ordinal + 1


# ---- each unit's walk: the dates it names, in order, before any bound --------

def _month_day_in(rule: _Rule):
    """Return the function giving the rule's date in a month ordinal.

    ``recurrence._month_coordinate.month_coordinate`` at this revision: the
    day of the month (``nominal_day`` where the first month clamped it), the
    nth weekday counted from the month's start, or the month's last such
    weekday, each read off ``starts_on``.

    Args:
        rule: A month-measured rule.

    Returns:
        ``ordinal -> date``.

    Raises:
        RuntimeError: When the weekday reading is one this revision does not
            store (``ck_recurrence_rules_weekday_reading`` refuses it).
    """
    start = rule.starts_on
    if rule.weekday_reading is None:
        day = start.day if rule.nominal_day is None else rule.nominal_day
        return lambda ordinal: _clamped_day(ordinal, day)
    weekday = start.weekday()
    if rule.weekday_reading == "from_start":
        nth = (start.day - 1) // _DAYS_PER_WEEK + 1

        def nth_weekday(ordinal: int) -> date:
            year, month = _year_month(ordinal)
            opens = date(year, month, 1)
            lead = (weekday - opens.weekday()) % _DAYS_PER_WEEK
            return opens + timedelta(days=lead + _DAYS_PER_WEEK * (nth - 1))
        return nth_weekday
    if rule.weekday_reading == "from_end":
        def last_weekday(ordinal: int) -> date:
            year, month = _year_month(ordinal)
            closes = date(year, month, calendar.monthrange(year, month)[1])
            return closes - timedelta(
                days=(closes.weekday() - weekday) % _DAYS_PER_WEEK,
            )
        return last_weekday
    raise RuntimeError(
        f"recurrence rule {rule.rule_id} reads its first occurrence as "
        f"{rule.weekday_reading!r}, which this revision does not store "
        f"(ck_recurrence_rules_weekday_reading admits 'from_start' and "
        f"'from_end'): its occurrences cannot be numbered."
    )


def _month_walk(rule: _Rule):
    """Yield a month-measured rule's dates from ``starts_on``, one per stride.

    Args:
        rule: A rule whose unit has ``months_per_unit``.

    Yields:
        Its dates, ascending, through the calendar's last day.
    """
    day_in = _month_day_in(rule)
    stride = rule.months_per_unit * rule.interval_n
    ordinal = _month_ordinal(rule.starts_on)
    while True:
        day = day_in(ordinal)
        if day > _CALENDAR_DATE_MAX:
            return
        yield day
        ordinal += stride


def _week_walk(rule: _Rule):
    """Yield ``starts_on`` and every ``7 * interval_n`` days after it.

    Args:
        rule: A weekly rule.

    Yields:
        Its dates, ascending, through the calendar's last day.
    """
    step = timedelta(days=_DAYS_PER_WEEK * rule.interval_n)
    day = rule.starts_on
    while day <= _CALENDAR_DATE_MAX:
        yield day
        day += step


class _Refused(Exception):
    """A rule whose places this module cannot work out; the message names it."""


#: What to do about a rule refused for the paydays before the first saved one.
_CLEAR_THE_DAY = (
    "Clear the day under \"When did these paychecks start?\" in Settings, run the "
    "upgrade again, and save the day once more afterwards."
)


def _paycheck_walk(rule: _Rule, paydays: list[date], held: set[date]):
    """Yield a paycheck rule's paydays: the first from its start, then every Nth.

    ``recurrence._occurrence._period_walk`` over the SAVED paydays, which are
    the only ones a row can sit on.  Its first payday is that of the paycheck
    holding ``max(starts_on, opening payday)``
    (``_resolution._first_occurrence``), and a paycheck runs to the day before
    the next payday (``pay_calendar._derive``).

    Args:
        rule: A paycheck rule.
        paydays: Its owner's saved paydays, ascending.
        held: The dates the rule's rows hold.

    Yields:
        Its paydays, ascending, every ``interval_n``-th by position.

    Raises:
        _Refused: When the start falls after the last saved payday without
            being one and a row holds that payday: the last paycheck's end is
            the era grid's, which this module does not copy.  When it falls
            before the first saved payday of an owner whose paychecks are said
            to have begun before it: so are the paydays from there to it.
    """
    if not paydays:
        return
    began = rule.history_opens_on
    if began is not None and max(began, rule.starts_on) < paydays[0]:
        raise _Refused(
            f"recurrence rule {rule.rule_id} starts {rule.starts_on}, and its "
            f"owner's paychecks are said to have begun {began}, both before their "
            f"first saved payday {paydays[0]}.  Which place that payday has in its "
            f"line depends on the ones before it, which the pay schedule's grid "
            f"decides and this migration does not copy.  {_CLEAR_THE_DAY}"
        )
    anchor = max(rule.starts_on, paydays[0])
    first = None
    for position, payday in enumerate(paydays):
        if payday > anchor:
            break
        first = position
    if paydays[first] != anchor and first == len(paydays) - 1:
        if paydays[first] in held:
            raise _Refused(
                f"recurrence rule {rule.rule_id} starts {rule.starts_on}, after "
                f"its owner's last saved payday {paydays[first]} without being "
                f"one, and a row of it answers that payday.  Whether its line "
                f"starts on that payday or on the next one depends on where the "
                f"last saved paycheck ends, which the pay schedule's grid "
                f"decides and this migration does not copy.  Save the next "
                f"paycheck (or re-save the rule's start onto a payday) and run "
                f"the upgrade again."
            )
        return
    yield from paydays[first::rule.interval_n]


def _terms_in_force(terms: list[tuple], day: date) -> tuple[tuple, date | None]:
    """Return the terms version governing *day*, and the day its span ends.

    ``card_statement._in_force``: the latest version effective on or before
    *day*, the earliest for a day before every version; its span ends where
    the next version starts.

    Args:
        terms: ``(effective_date, days, due_day)``, earliest first: *days* is how
            many days before its due date the version closes a statement.
        day: The day asked about.

    Returns:
        The version and its span's end, ``None`` for the latest.
    """
    chosen = 0
    for index, version in enumerate(terms):
        if version[0] <= day:
            chosen = index
    end = terms[chosen + 1][0] if chosen + 1 < len(terms) else None
    return terms[chosen], end


def _first_close_after(terms: list[tuple], day: date) -> date:
    """Return the card's first close strictly after *day* (``_first_close_after``).

    Every statement of one version closes the same days before its due date, so
    the first due date more than those days past *day* is the first close's.

    Args:
        terms: The card's versions, earliest first.
        day: The day to search after.

    Returns:
        The close date.
    """
    while True:
        version, end = _terms_in_force(terms, day + _ONE_DAY)
        lead, due_day = timedelta(days=version[1]), version[2]
        close = _clamped_day(_grid_month_after(day + lead, due_day), due_day) - lead
        if end is None or close < end:
            return close
        day = end - _ONE_DAY


def _due_date_for(terms: list[tuple], closes: date) -> date:
    """Return the due date of the statement closing on *closes* (``due_date_for``).

    Args:
        terms: The card's versions, earliest first.
        closes: The close date.

    Returns:
        The close plus the days of the version in force at the close.
    """
    return closes + timedelta(days=_terms_in_force(terms, closes)[0][1])


def _due_date_walk(rule: _Rule, terms: list[tuple]):
    """Yield the card's due dates on or after ``starts_on``, each once.

    ``card_statement.DueDateSchedule.on_or_after``: statements walked in close
    order, each due date held until no later statement can fall due before it.

    Args:
        rule: A due-date repeat.
        terms: Its card's versions, earliest first; at least one.

    Yields:
        The due dates, ascending, none repeated.
    """
    start = rule.starts_on
    held: list[date] = []
    last = None
    closes = _first_close_after(terms, start - _LONGEST_DUE_AFTER_CLOSE - _ONE_DAY)
    while closes <= _CALENDAR_DATE_MAX:
        heapq.heappush(held, _due_date_for(terms, closes))
        while held and held[0] <= closes:
            due = heapq.heappop(held)
            if due >= start and due != last:
                last = due
                yield due
        closes = _first_close_after(terms, closes)
    while held and held[0] <= _CALENDAR_DATE_MAX:
        due = heapq.heappop(held)
        if due >= start and due != last:
            last = due
            yield due


def _counts_unsaved_paydays(rule: _Rule, day: date, first_saved: date) -> bool:
    """Return whether the live count of *day*'s month can reach below the record.

    ``pay_calendar._rhythm._backdated_paydays`` at this revision: the paydays from
    the day the owner's paychecks began to the one before the first saved payday,
    of which only those in *day*'s own month are counted.

    Args:
        rule: A paycheck rule with a per-month ceiling.
        day: One of its dates.
        first_saved: Its owner's first saved payday.

    Returns:
        ``True`` when *day* is in *first_saved*'s month and a day of that month
        falls before *first_saved*, on or after the day stated.
    """
    if rule.history_opens_on is None:
        return False
    month_opens = first_saved.replace(day=1)
    return (
        day.replace(day=1) == month_opens
        and max(rule.history_opens_on, month_opens) < first_saved
    )


def _ceilinged(rule: _Rule, walk, paydays: list[date]):
    """Drop every payday past the Nth in its month (``_occurrence._period_walk``).

    A date is admitted while it is among its month's first N paydays on the
    owner's calendar.

    Args:
        rule: A paycheck rule.
        walk: Its dates, ascending.
        paydays: Its owner's saved paydays, ascending.

    Yields:
        The admitted dates, ascending.

    Raises:
        _Refused: When a date falls in the month of the first
            saved payday and the owner's paychecks are said to have begun before
            that payday: the live walk counts that month's earlier paydays too,
            which are the era grid's, and this module does not copy it.
    """
    ceiling = rule.max_per_month
    if ceiling is None:
        yield from walk
        return
    for day in walk:
        if _counts_unsaved_paydays(rule, day, paydays[0]):
            raise _Refused(
                f"recurrence rule {rule.rule_id} repeats every paycheck, at "
                f"most {ceiling} a month, and its owner's paychecks are said "
                f"to have begun {rule.history_opens_on}, before their first "
                f"saved payday {paydays[0]}.  Which paydays of that month it "
                f"takes depends on the ones before the first saved, which the "
                f"pay schedule's grid decides and this migration does not "
                f"copy.  {_CLEAR_THE_DAY}"
            )
        in_month = sum(
            1 for payday in paydays
            if (payday.year, payday.month) == (day.year, day.month)
            and payday <= day
        )
        if in_month <= ceiling:
            yield day


def _walk(rule: _Rule, paydays: list[date], terms: list[tuple], held: set[date]):
    """Return the rule's dates, ascending, before any bound and after its ceiling.

    Args:
        rule: The rule.
        paydays: Its owner's saved paydays, ascending.
        terms: Its card's versions, for a due-date repeat.
        held: The dates its rows hold.

    Returns:
        An iterator of its dates.

    Raises:
        _Refused: See :func:`_paycheck_walk` and :func:`_ceilinged`, or a
            due-date repeat whose card has no terms.
        RuntimeError: A unit this revision does not walk.
    """
    if rule.unit == "period":
        return _ceilinged(rule, _paycheck_walk(rule, paydays, held), paydays)
    if rule.unit == "week":
        return _week_walk(rule)
    if rule.unit == "due_date":
        if not terms:
            raise _Refused(
                f"recurrence rule {rule.rule_id} repeats on each statement's "
                f"due date of account {rule.card_id}, which holds no card "
                f"terms, and a row of it is dated.  Its due dates are worked "
                f"out from the terms, so its occurrences cannot be numbered; "
                f"state the card's terms and run the upgrade again."
            )
        return _due_date_walk(rule, terms)
    if rule.months_per_unit is not None:
        return _month_walk(rule)
    raise RuntimeError(
        f"recurrence rule {rule.rule_id} names unit {rule.unit!r}, which "
        f"this revision does not walk: its occurrences cannot be numbered."
    )


def places_of(rule: _Rule, paydays: list[date], terms: list[tuple],
              held: set[date]) -> dict[date, int]:
    """Return the place the rule's line gives each of *held* that it names.

    Every rule starts at :data:`_FIRST_PLACE` here, so the walk's first date is
    place 1 and each after it the next.  A date of *held* the walk does not
    name is absent: its rows take no place.

    Args:
        rule: The rule.
        paydays: Its owner's saved paydays, ascending.
        terms: Its card's versions, earliest first (due-date repeats only).
        held: The dates its rows hold.

    Returns:
        ``{date: place}`` for the dates of *held* the walk names.

    Raises:
        _Refused: See :func:`_walk`.
    """
    if not held:
        return {}
    last = max(held)
    found = {}
    for place, day in enumerate(_walk(rule, paydays, terms, held), start=_FIRST_PLACE):
        if day > last:
            break
        if day in held:
            found[day] = place
    return found


# ---- reading and writing ------------------------------------------------------

def _read_rules(conn) -> list[_Rule]:
    """Read every rule a transaction or transfer definition owns.

    Args:
        conn: The migration's connection.

    Returns:
        One :class:`_Rule` each; a payroll line's rule owns no row and is left
        out.
    """
    rows = conn.execute(sa.text(
        "SELECT r.id, r.transaction_template_id, r.transfer_template_id, "
        "r.interval_n, r.starts_on, r.nominal_day, r.weekday_reading, "
        "r.max_per_month, u.name AS unit_name, u.months_per_unit, "
        "COALESCE(tt.user_id, xt.user_id) AS user_id, xt.to_account_id, "
        "ps.history_opens_on "
        "FROM budget.recurrence_rules r "
        "JOIN ref.recurrence_units u ON u.id = r.unit_id "
        "LEFT JOIN budget.transaction_templates tt "
        "  ON tt.id = r.transaction_template_id "
        "LEFT JOIN budget.transfer_templates xt "
        "  ON xt.id = r.transfer_template_id "
        "LEFT JOIN budget.pay_schedule ps "
        "  ON ps.user_id = COALESCE(tt.user_id, xt.user_id) "
        "WHERE r.paycheck_line_id IS NULL "
        "ORDER BY r.id"
    )).fetchall()
    return [_Rule(row) for row in rows]


def _limits_beside_no_paycheck(conn) -> list[str]:
    """Say which repeats hold a per-month ceiling this revision cannot read.

    Args:
        conn: The migration's connection.

    Returns:
        One refusal each, a payroll line's too, naming the item.
    """
    return [
        f"{name!r} (recurrence rule {rule_id}) repeats by the {unit}, at most "
        f"{ceiling} a month.  A limit goes with a repeat by paycheck alone from "
        f"this revision on: on its page, clear \"at most\" or repeat it by "
        f"paycheck, and run the upgrade again."
        for rule_id, unit, ceiling, name in conn.execute(sa.text(
            "SELECT r.id, u.name, r.max_per_month, "
            "COALESCE(tt.name, xt.name, pl.name) "
            "FROM budget.recurrence_rules r "
            "JOIN ref.recurrence_units u ON u.id = r.unit_id "
            "LEFT JOIN budget.transaction_templates tt "
            "  ON tt.id = r.transaction_template_id "
            "LEFT JOIN budget.transfer_templates xt "
            "  ON xt.id = r.transfer_template_id "
            "LEFT JOIN salary.paycheck_lines pl ON pl.id = r.paycheck_line_id "
            "WHERE r.max_per_month IS NOT NULL AND u.name <> 'period' "
            "ORDER BY r.id"
        ))
    ]


def _held_dates(conn) -> dict[tuple[str, int], set[date]]:
    """Read the dates each definition's rows hold, every row counted.

    Args:
        conn: The migration's connection.

    Returns:
        ``{(table, template id): dates}``: live and deleted rows, any scenario.
    """
    held: dict[tuple[str, int], set[date]] = defaultdict(set)
    for table, column, _templates in _TABLES:
        for template_id, day in conn.execute(sa.text(
            f"SELECT DISTINCT {column}, occurs_on FROM budget.{table} "
            f"WHERE {column} IS NOT NULL AND occurs_on IS NOT NULL"
        )):
            held[(table, template_id)].add(day)
    return held


def _paydays(conn) -> dict[int, list[date]]:
    """Read every owner's saved paydays, ascending.

    Args:
        conn: The migration's connection.

    Returns:
        ``{user id: paydays}``.
    """
    paydays: dict[int, list[date]] = defaultdict(list)
    for user_id, payday in conn.execute(sa.text(
        "SELECT user_id, start_date FROM budget.pay_periods "
        "ORDER BY user_id, start_date"
    )):
        paydays[user_id].append(payday)
    return paydays


def _card_terms(conn) -> dict[int, list[tuple]]:
    """Read every card's terms versions, earliest first.

    Args:
        conn: The migration's connection.

    Returns:
        ``{account id: [(effective_date, days, due_day)]}``, *days* being how many
        days before its due date a statement closes.  A card's starting terms hold
        no date and take effect before every day (``effective_dated.starts_on``).
    """
    terms: dict[int, list[tuple]] = defaultdict(list)
    for account_id, effective, days, due_day in conn.execute(sa.text(
        "SELECT account_id, effective_date, days_from_close_to_due, "
        "payment_due_day FROM budget.credit_card_params "
        "ORDER BY account_id, effective_date NULLS FIRST"
    )):
        terms[account_id].append((
            date.min if effective is None else effective, days, due_day,
        ))
    return terms


def _backfill(conn) -> None:
    """Give every row on a date its rule's walk names that date's place.

    Raises:
        RuntimeError: Naming every rule :func:`places_of` refused, after
            trying them all, so one run lists every one to put right.
    """
    held = _held_dates(conn)
    paydays = _paydays(conn)
    terms = _card_terms(conn)
    placed: dict[str, list[tuple[int, date, int]]] = defaultdict(list)
    refused = _limits_beside_no_paycheck(conn)
    for rule in _read_rules(conn):
        dates = held.get((rule.table, rule.template_id), set())
        try:
            found = places_of(
                rule, paydays.get(rule.user_id, []),
                terms.get(rule.card_id, []), dates,
            )
        except _Refused as refusal:
            refused.append(str(refusal))
            continue
        placed[rule.table].extend(
            (rule.template_id, day, place) for day, place in found.items()
        )
    if refused:
        raise RuntimeError(
            "schedules this revision cannot carry over; nothing was "
            "changed:\n" + "\n".join(refused)
        )
    for table, column, _templates in _TABLES:
        rows = placed[table]
        if not rows:
            continue
        conn.execute(
            sa.text(
                f"UPDATE budget.{table} AS t SET place_in_line = v.place "
                f"FROM unnest(CAST(:template_ids AS integer[]), "
                f"CAST(:days AS date[]), CAST(:places AS integer[])) "
                f"AS v(template_id, day, place) "
                f"WHERE t.{column} = v.template_id AND t.occurs_on = v.day"
            ),
            {
                "template_ids": [row[0] for row in rows],
                "days": [row[1] for row in rows],
                "places": [row[2] for row in rows],
            },
        )


def _say_when_first_due(conn) -> None:
    """Give each row holding a place and no ``first_due_on`` its ``due_date``.

    A row a schedule names always has one: ``e5a91c7d3f28`` cleared those of items
    with no repeat alone, and one given a repeat since has its rows dated by that
    save.  The CHECK the upgrade adds next refuses any other.

    Args:
        conn: The migration's connection.
    """
    for table, _column, _templates in _TABLES:
        conn.execute(sa.text(
            f"UPDATE budget.{table} SET first_due_on = due_date "
            f"WHERE place_in_line IS NOT NULL AND first_due_on IS NULL"
        ))


#: The one table whose one-off rows stay unique by their date (ruling#5996,
#: ruling#6442).
_KEEPS_A_DATE_KEY = "transactions"


def _date_key(table: str, column: str, *, narrowed: bool) -> None:
    """Create the date key on *table*, over one-off rows alone when *narrowed*.

    Args:
        table: ``transactions`` or ``transfers``.
        column: Its template column.
        narrowed: Whether a row with a place, or one a repeat wrote, is left out.
    """
    op.create_index(
        f"idx_{table}_template_scenario_occurrence", table,
        [column, "scenario_id", "occurs_on"],
        unique=True, schema="budget",
        postgresql_where=(
            f"{column} IS NOT NULL AND occurs_on IS NOT NULL "
            + (
                "AND place_in_line IS NULL AND first_due_on IS NULL "
                if narrowed else ""
            )
            + "AND is_deleted = FALSE"
        ),
    )


def upgrade():
    """Store each schedule's starting place and each row's place; key by place."""
    op.add_column(
        "recurrence_rules",
        sa.Column(
            "starts_at_place", sa.Integer(), nullable=False,
            server_default=sa.text("1"),
        ),
        schema="budget",
    )
    op.create_check_constraint(
        "ck_recurrence_rules_positive_starts_at_place", "recurrence_rules",
        "starts_at_place >= 1", schema="budget",
    )
    for table, _column, _templates in _TABLES:
        op.add_column(
            table, sa.Column("place_in_line", sa.Integer(), nullable=True),
            schema="budget",
        )
    _backfill(op.get_bind())
    _say_when_first_due(op.get_bind())
    for table, column, _templates in _TABLES:
        op.create_check_constraint(
            f"ck_{table}_positive_place_in_line", table,
            "place_in_line >= 1", schema="budget",
        )
        op.create_check_constraint(
            f"ck_{table}_place_is_a_dated_occurrence", table,
            f"place_in_line IS NULL "
            f"OR ({column} IS NOT NULL AND occurs_on IS NOT NULL)",
            schema="budget",
        )
        op.create_check_constraint(
            f"ck_{table}_place_has_a_first_day", table,
            "place_in_line IS NULL OR first_due_on IS NOT NULL",
            schema="budget",
        )
        op.create_index(
            f"idx_{table}_template_scenario_place", table,
            [column, "scenario_id", "place_in_line"],
            unique=True, schema="budget",
            postgresql_where=(
                f"{column} IS NOT NULL AND place_in_line IS NOT NULL "
                "AND is_deleted = FALSE"
            ),
        )
        op.drop_index(
            f"idx_{table}_template_scenario_occurrence",
            table_name=table, schema="budget",
        )
        if table == _KEEPS_A_DATE_KEY:
            _date_key(table, column, narrowed=True)


#: The downgrade's refusal predicate: live rows of one definition and scenario
#: sharing a date, which the restored date key cannot hold.
SHARED_DATES_SQL = (
    "SELECT count(*) FROM (SELECT 1 FROM budget.{table} "
    "WHERE {column} IS NOT NULL AND occurs_on IS NOT NULL "
    "AND is_deleted = FALSE "
    "GROUP BY {column}, scenario_id, occurs_on HAVING count(*) > 1) AS shared"
)


def downgrade():
    """Restore the date key over every dated live row and drop the places.

    Raises:
        RuntimeError: When two live rows of one definition share a date, which
            a re-dating can leave, or a transfer dated by hand once its schedule
            is cleared, and the restored key cannot hold.  Each is a payment of
            its own, so the way back is the backup (the module docstring).
    """
    conn = op.get_bind()
    for table, column, _templates in _TABLES:
        shared = conn.execute(sa.text(
            SHARED_DATES_SQL.format(table=table, column=column),
        )).scalar()
        if shared:
            raise RuntimeError(
                f"budget.{table}: {shared} date(s) hold more than one live row "
                f"of one definition, which the date key below 6b51949c2c1b "
                f"refuses.  Each is a payment of its own, so none is to be "
                f"deleted for it: restore the backup taken before 6b51949c2c1b "
                f"instead."
            )
    for table, column, _templates in _TABLES:
        if table == _KEEPS_A_DATE_KEY:
            op.drop_index(
                f"idx_{table}_template_scenario_occurrence",
                table_name=table, schema="budget",
            )
        _date_key(table, column, narrowed=False)
        op.drop_index(
            f"idx_{table}_template_scenario_place",
            table_name=table, schema="budget",
        )
        op.drop_constraint(
            f"ck_{table}_place_has_a_first_day", table,
            schema="budget", type_="check",
        )
        op.drop_constraint(
            f"ck_{table}_place_is_a_dated_occurrence", table,
            schema="budget", type_="check",
        )
        op.drop_constraint(
            f"ck_{table}_positive_place_in_line", table,
            schema="budget", type_="check",
        )
        op.drop_column(table, "place_in_line", schema="budget")
    op.drop_constraint(
        "ck_recurrence_rules_positive_starts_at_place", "recurrence_rules",
        schema="budget", type_="check",
    )
    op.drop_column("recurrence_rules", "starts_at_place", schema="budget")
