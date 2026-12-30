"""The paydays a pay calendar knows, in order, and how many a month or a year holds.

The package's FOURTH shape.  :mod:`._searches` answers "which period is X",
:mod:`._views` answers "which SLICE of this schedule does a surface report
over", :mod:`._walks` answers "which paycheck opens next".  This one
answers **"on which days is this owner paid"** -- paydays rather than a period
or a window -- as one sequence (:func:`paydays_from`, step#1084) and as the
two COUNTS over it the engine asks, of a month and of a year.  Beside them,
since plan step salary:X-av-2, is the count per YEAR the rhythm in force on a
day pays (:func:`cadence_on`) -- the era's count, where
:attr:`~._calendar.PayCalendar.cadence` answers the latest era's -- and,
since task#3171, the paycheck a later era's rhythm is first paid on
(:func:`first_paycheck_at`), the first that count is read at.

**Why it is a count and not a window, which is the whole point of the module.**
Its consumers do not want a pay period.  A 24-per-year deduction skips the
THIRD payday of a month and a 12-per-year one is taken on the FIRST, so the
paycheck engine wants a position; the analytics year overview flags a month
holding three paydays, so it wants a size.  Both are answered by counting
paydays, and a payday is a ``date``.  **Returning dates rather than
:class:`~._derive.DerivedPeriod` values is a structural guard rather than a
convenience**: a projected payday is not a period a foreign key can name, and a
value that never becomes one cannot be filed into, cannot be handed to
:meth:`~._calendar.PayCalendar.require_period`, and cannot be mistaken for a
saved row by a consumer that assumes ``period_id is None`` means "in the
future".

*That guard is NOT on its own the answer to ``pay_calendar:R-PC14``, and an
adversarial review of plan step balance:X-bh-1 corrected a draft of this
paragraph that said it was.*  R-PC14 rejects projecting backwards because it
"would attribute money to paychecks that never happened", and plan step
**balance:X-bh-2** does exactly that -- a year-to-date gross IS money attributed
to those paydays, whatever type carries them.  What answers R-PC14 is ruling
**balance:R-IA**: the app stops GUESSING that the earlier paychecks happened and
stores the fact, ``budget.pay_schedule.history_opens_on``, so the rhythm runs
back to a bound the owner stated rather than to one the app inferred.  The
date-return is the narrower guarantee it sounds like -- nothing fabricated can
be FILED into -- which is what keeps `filing_period` and the balance axis
untouched while the rhythm widens.

**One sequence, and every question a slice of it.**
:func:`paydays_in_month_through` and :func:`paydays_in_year_before` differ only
in the span they ask for, and the searches :func:`payday_covering` and
:func:`payday_on_or_after` only in the side they read, so the paydays below the
record, in it and past it are joined once (:func:`_known_paydays`) and no
caller states a bound another could state differently.  The one question that
is no slice is :func:`paid_below_record` (step#7663): it asks whether the
sequence could be SHORT, so it reads the rhythm where an unstated history
leaves the sequence empty.  One home is the same argument
:mod:`._searches` makes for its bisects: six copies of "which period contains
this day" already disagreed at the edges that matter (ledger row **P6**).

**It sits LAST in the package's chain**, beside :mod:`._walks` and for the same
reason that module gives: it takes a whole :class:`~._calendar.PayCalendar`
because it needs both the payday set and the cadence, and a caller holding the
value object should not have to open it to ask a question of it -- nor be able
to pair one owner's paydays with another owner's cadence.  ``_derive`` ->
``_searches`` -> ``_window`` -> ``_views`` -> ``_calendar`` -> this.  **It is
not a method on that class**, and that is a measured constraint rather than
taste: ``_calendar.py`` stands within a handful of lines of pylint's
1,000-line ceiling and at 19 of its 20 permitted public methods, and ledger row
**P77** records that the next step touching it breaks both -- which is exactly
what happened at ``recurrence:R16-b-1``, resolved by putting that step's one
method here in the package instead.  *No line count is quoted, deliberately:
the 995 stated here was true for one commit.  Plan step balance:X-bh-2 added a
field to the class and deleted the unreached ``earliest_start_in_month``
method (ledger row N-396), which loosened the METHOD budget by one slot and
left the file one line CLOSER to the ceiling, not further -- an adversarial
review of that step corrected a draft of this sentence that claimed the
deletion paid for the addition.  pylint measures the number on every commit; a
copy in prose only decays, and this one decayed within its own step.*

**The rhythm runs in BOTH directions, and the two ends are NOT symmetric.**
Forward past the schedule's horizon it runs to
:data:`~app.utils.dates.CALENDAR_DATE_MAX` (ruling ``pay_calendar:R-PC9``) --
a property of the APPLICATION, and genuinely unbounded, because the balance
axis projects years out and :func:`paydays_from` walks to the end of the app's
calendar.  Backward below the opening payday it runs to
``budget.pay_schedule.history_opens_on`` (ruling ``balance:R-IA``, plan step
**balance:X-bh-2**) -- a property of the OWNER, which no derivation can supply,
and which is asked for rather than assumed.  **A ``NULL`` there means NOT
STATED and the backward half answers nothing**, which is the ruling's
2026-08-31 amendment: an owner nobody has asked has made no claim, and the
first form of the rule let the absence of a question stand in for one.

The backward end does not need to be unbounded and is not.  The mirror with
``CALENDAR_DATE_MAX`` was aesthetic, and an adversarial review of this step
priced what taking it literally cost -- a ``$200,000`` salary whose record
opens mid-2026 withholding ``$1,437.91`` less Social Security tax, because a
year of paychecks nobody had claimed retired the wage base early.

Until this step the backward half did not exist at all, so a month or a year
the record opens inside was counted from the first RECORDED payday: measured on
the production owner, whose schedule opens 2026-03-26, the 2026 wage total for
2026-05-21 read ``$14,103.84`` from four paydays against the ``$31,733.64`` of
the nine he was really paid (ledger row **N-390**).  He states his opening and
the rhythm answers it; an owner who states nothing keeps that reading.

**The backward bound is a FLOOR and never an anchor**, which is what keeps the
two halves one rhythm rather than two.  The days below the record are stepped
back from the EARLIEST ERA's phase at that era's cadence (**R-PC66**: the
earliest era alone runs backward below the record; plan step ``C17-b-2``,
which moved the anchor off the first RECORDED payday -- ledger row
**PC-502**) and dropped once they fall under the floor; the stored day is not
itself treated as a payday.  Anchoring on it instead would put a short gap at
the seam whenever the day the owner remembers does not land on the grid --
which it need not, and for the production owner does not.  A short gap
inflates that month's payday count by one, which is exactly the ordinal the
deduction cadence reads.

*What the floor GIVES UP, said because an adversarial review of plan step
balance:X-bh-2 found only the other half written down.*  An anchor would place
the owner's real first paycheck on its real day, and a floor cannot: the
earliest day this returns is a phase-derived one within a cadence of the
stated day, never the stated day itself.  Where the real first paycheck was
shifted ACROSS a year boundary that is a wage-base year attributed wrongly --
ledger row **N-398**'s subject, which is therefore partly a consequence of
this choice rather than an independent limitation.  The seam cost was judged
the larger because it lands on every month of the projection while the
attribution cost lands on one day of one year.

**The floor bounds the PROJECTION and never the RECORD.**  A saved payday
below a stated ``history_opens_on`` is still counted, because a row the owner
entered is a fact and the bound is a statement about the unrecorded past.  The
pairing is reachable -- ``/pay-periods/reset`` rebuilds a schedule from an
EARLIER first payday without touching ``budget.pay_schedule`` -- and it
degrades to "no backward rhythm" rather than to a wrong count.

Pure: no session, no clock, no Flask.  Every answer is a function of the
paydays and the cadence the calendar carries.
"""

from collections.abc import Iterator
from datetime import date, timedelta
from itertools import takewhile

from ._cadence import PayCadence
from ._calendar import PayCalendar
from ._eras import first_payday_of, grid_below_record, matched_planned, projected_payday
from ._grid import cadence_steps_to
from ._searches import paydays_between
from ._views import projected_paychecks


def paydays_in_month_through(
    calendar: PayCalendar, day: date,
) -> "tuple[date, ...]":
    """Return the paydays of *day*'s calendar month falling on or before it.

    **The single "where does this payday sit in its month" rule**, and the two
    consumers that need it want different halves of one answer.  For a day that
    IS a payday the length is that payday's 1-based position in its month, so
    the paycheck engine reads ``>= 3`` for the third paycheck a 24-per-year
    deduction skips and ``== 1`` for the first a 12-per-year one is taken on --
    two predicates that were two independent scans of a caller-supplied period
    list until plan step **balance:X-bh-1**.  Asked at a month's LAST day the
    length is how many paydays that month holds, which the analytics year
    overview flags as a three-paycheck month through
    :func:`projection_paydays_in_month_through`, this search without its
    backward half.

    One rule rather than two is load-bearing rather than tidy: the engine and
    the year overview disagreed about the same month before this step, because
    each counted over whatever period set its own caller happened to hold.

    **A consequence of the backward half worth stating, because it looks like
    a loss and is not** (plan step balance:X-bh-2).  In the month the record
    OPENS, an earlier rhythm payday can now take ordinal 1 -- so a 12-per-year
    deduction, which is taken only at ordinal 1, moves onto a paycheck the app
    holds no row for and is charged in that month to NOTHING.  That is the
    honest answer rather than a gap: the owner really paid it on the earlier
    paycheck, and charging it to the recorded one put a deduction on a paycheck
    that did not have it.  It happens once per owner, in one month, and only
    for a deduction taken at ordinal 1.  **The direction is UP** -- that
    paycheck's net rises by the deduction -- which is the optimistic direction
    and so the one to say out loud.

    Args:
        calendar: The owner's schedule.
        day: Any calendar day.  Its month is the span, and it is the inclusive
            upper bound within that month.  It need not be a payday -- the
            month-size question asks at a month end -- but when it is one, it
            is counted.

    Returns:
        The paydays, ascending, as plain ``date`` values.  Empty when the month
        holds none at or before *day*, which is a real answer: a cadence longer
        than a month leaves months empty, and a stated ``history_opens_on``
        stops the rhythm somewhere.
    """
    return _paydays_between(calendar, _month_opens(day), day)


def projection_paydays_in_month_through(
    calendar: PayCalendar, day: date,
) -> "tuple[date, ...]":
    """Return the paydays of *day*'s month on or before it that a FORWARD projection holds.

    :func:`paydays_in_month_through` without its backward half, over the same
    month span and the same search: the saved paydays, and the owner's rhythm
    continued past the schedule's horizon, but never the rhythm stepped back
    below the first payday (:meth:`~._calendar.PayCalendar.opening_bound`),
    where no paycheck is projected.

    **Two sets rather than two rules, and the distinction is the developer's
    ruling balance:R-IB.**  The paycheck engine needs the total answer: a
    paycheck it cannot place would take ordinal 0, and 0 silently drops a
    12-per-year deduction and takes a 24-per-year one on a third paycheck.
    The analytics month card needs the paydays it holds money for, so that a
    payday never appears beside a ``$0.00`` net and an unmoved balance.
    Measured 2026-08-30 on the developer's own data, when the card's money
    stopped at the horizon and its count did not: 29 month cards, 2028-08
    through 2030-12, read "3 paychecks, income ``$0.00``, balance
    ``$9,539.92``".  This counted the SAVED paydays alone until plan step
    ``pay_calendar:C9`` (task#3945, closing ledger row **N-394**): the
    cash tier now estimates every projected paycheck, so the card's money
    runs forward as far as this count does.  Nothing estimates a paycheck
    before the first saved one (ruling#3932), so the backward half
    still has no money beside it.

    Args:
        calendar: The owner's schedule.
        day: Any calendar day; its month is the span and it is the inclusive
            upper bound within that month.

    Returns:
        The paydays, ascending.  Empty for a month before the first payday,
        and for a month a long cadence opens no paycheck in, which are real
        answers.
    """
    opening = calendar.opening_bound()
    if opening is None:
        return ()
    return _paydays_between(calendar, max(_month_opens(day), opening), day)


def _month_opens(day: date) -> date:
    """Return the first day of *day*'s calendar month.

    One line, and it is a function because both month questions above take
    this bound: written twice it would be two places for "which month is this"
    to drift, which is the shape ledger row **P6** counts.
    """
    return date(day.year, day.month, 1)


def paydays_in_year_before(
    calendar: PayCalendar, day: date,
) -> "tuple[date, ...]":
    """Return the paydays of *day*'s calendar year falling strictly before it.

    **The single year-to-date rule.**  The paycheck engine's two cumulatives
    both walk it -- the Social Security and Medicare wages that drive the
    Social Security wage-base cap and the Medicare surtax threshold (the
    gross until plan step salary:S11-e) and a deduction's own calendar-year
    total against its ``annual_cap`` -- and
    they walked two separate copies of it over a caller-supplied period list
    until plan step **balance:X-bh-1**.

    The calendar YEAR is the span because that is the window both caps are
    defined over: the tax law states a wage base per tax year
    (:class:`app.tax_law.FicaRules`), and
    :func:`~app.utils.deduction_cap.cap_period_amount` clamps a calendar year's
    total.  STRICTLY before, because a cumulative is what has already been paid
    when this paycheck is priced.

    Args:
        calendar: The owner's schedule.
        day: The payday whose year-to-date is wanted.  Excluded from the
            answer.

    Returns:
        The paydays, ascending, as plain ``date`` values.  Empty for the year's
        first payday, which is the correct cumulative of zero rather than an
        error -- and empty for 1 January whatever the schedule holds, because
        the span it names ends the day before it opens.
    """
    return _paydays_between(
        calendar, date(day.year, 1, 1), day - timedelta(days=1),
    )


def paydays_from(calendar: PayCalendar, day: date) -> "Iterator[date]":
    """Yield every payday the calendar knows, from the paycheck covering *day* on.

    **The one sequence of the owner's paydays** (step#1084): the paydays below
    the record back to a stated history, the recorded ones, and the owner's
    rhythm continued past the schedule.  A paycheck rule walks it, and the
    bounded counts above are slices of it, so what a rule is taken on and what
    the paycheck engine counts cannot be two sets.

    **Dates and never periods**, by the decision on step#1084 that departs
    from ruling#446's wording: a period below the record would carry
    ``period_id=None``, which already means "past the saved schedule", and a
    reader could then take a past paycheck for a coming one.  A date cannot be
    filed into.

    Args:
        calendar: The owner's schedule.
        day: Where to start.  The payday of the paycheck covering it is yielded
            first (:func:`payday_covering`), so that one may be before *day*; a
            *day* below every payday the calendar knows starts at the first of
            them.

    Yields:
        Paydays, ascending, through :data:`~app.utils.dates.CALENDAR_DATE_MAX`.
        None for a calendar holding no payday.
    """
    covering = payday_covering(calendar, day)
    yield from _known_paydays(calendar, day if covering is None else covering)


def payday_covering(calendar: PayCalendar, day: date) -> "date | None":
    """Return the payday of the paycheck covering *day*: the latest known one on or before it.

    :meth:`~._calendar.PayCalendar.span_containing` from the first recorded
    payday on, and the same question asked of a stated history below it, where
    the calendar holds no period to answer with.

    Args:
        calendar: The owner's schedule.
        day: Any calendar day.

    Returns:
        The payday, or ``None`` when *day* is before every payday the calendar
        knows, or it knows none.
    """
    span = calendar.span_containing(day)
    if span is not None:
        return span.start_date
    floor_day = calendar.history_opens_on
    if not calendar.periods or floor_day is None or day < floor_day:
        return None
    payday = _rhythm_below_record(calendar, day)
    return payday if payday >= floor_day else None


def paid_below_record(calendar: PayCalendar, after: date, through: date) -> bool:
    """Whether the owner may have been paid after *after*, through *through*, below the record.

    What a total over a span asks before it adds the record's paychecks up
    (step#7663): whether one of the span's may be missing from them.  The
    owner's rhythm, continued below the first recorded payday, pays a day in
    the span, and no stated history says their paychecks began later.

    **An unstated history is not an answer, and here it counts as "may have
    been".**  :func:`payday_covering` and the counts answer the paydays they
    KNOW, so an unstated history gives them none (ruling ``balance:R-IA`` as
    amended); this one asks whether they could be short, and an owner nobody
    has asked could have been paid.  Nothing is counted from it.

    Args:
        calendar: The owner's schedule.
        after: The day the span opens after: the last one accounted for.
        through: The span's last day.  At or past the first recorded payday,
            the paydays below it are what is asked about.

    Returns:
        ``True`` when a paycheck of the span may be missing from the record,
        and for a calendar holding no payday, which records none.
    """
    if not calendar.periods:
        return True
    payday = _rhythm_below_record(calendar, through)
    floor_day = calendar.history_opens_on
    return payday > after and (floor_day is None or payday >= floor_day)


def _rhythm_below_record(calendar: PayCalendar, day: date) -> date:
    """Return the last day on or before *day* the owner's rhythm pays below the record.

    The backward rhythm with NO floor, so each caller reads it against a
    stated history in its own way (:func:`payday_covering`,
    :func:`paid_below_record`).

    Args:
        calendar: The owner's schedule, holding at least one payday.
        day: Any calendar day; at or past the first recorded payday the
            answer is the last payday below it.

    Returns:
        The day that paycheck would have been PAID.
    """
    era, top_step = grid_below_record(calendar.eras, calendar.periods[0].start_date)
    # The first grid day past *day* can be paid on or before it (a holiday
    # moves it earlier) and the last one at or before *day* can be paid after
    # it, so the search starts one step above and reads down.  A displacement
    # is shorter than a cadence, so it ends within three steps.
    step = min(cadence_steps_to(era.effective_from, era.rhythm.cadence, day) + 1, top_step)
    payday = projected_payday(era.effective_from, era.rhythm, step)
    while payday > day:
        step -= 1
        payday = projected_payday(era.effective_from, era.rhythm, step)
    return payday


def payday_on_or_after(calendar: PayCalendar, day: date) -> "date | None":
    """Return the first payday the calendar knows on or after *day*.

    **The first one it KNOWS**: for a *day* before the owner's stated history,
    or before the record of an owner who has stated none, that is the first
    payday there is, however much later.  It answers which paycheck a payroll
    line is taken on; which SAVED paycheck funds a row's date is
    :mod:`app.services.recurrence`'s placement, which has an edge of its own.

    Args:
        calendar: The owner's schedule.
        day: Any calendar day.

    Returns:
        The payday, or ``None`` for a calendar holding none and for a *day*
        after the last payday this application's calendar can name.
    """
    return next(_known_paydays(calendar, day), None)


def _paydays_between(
    calendar: PayCalendar, first_day: date, last_day: date,
) -> "tuple[date, ...]":
    """Return every payday in ``[first_day, last_day]``: back, saved, forward.

    The slice of :func:`_known_paydays` both counting questions above are asked
    through.  That sequence is lazy and starts at *first_day*, so the cost is
    the size of the answer rather than the distance from the record: an
    adversarial review of plan step balance:X-bh-1 measured **442 ms** on one
    year-overview render that stepped from the horizon, against **0.6 ms** when
    it started where the span does (2026-08-30).

    Args:
        calendar: The owner's schedule.
        first_day: Inclusive lower bound.  May lie below the schedule's opening
            payday, which is what the backward rhythm is for.
        last_day: Inclusive upper bound.  May lie past the schedule's horizon,
            which is what the forward projection is for.

    Returns:
        The paydays, ascending, as plain ``date`` values.
    """
    return tuple(
        takewhile(lambda payday: payday <= last_day, _known_paydays(calendar, first_day))
    )


def _known_paydays(calendar: PayCalendar, first_day: date) -> "Iterator[date]":
    """Yield every payday the calendar knows on or after *first_day*, ascending.

    **The one place the three segments are joined**: stepped backward below the
    record's opening payday (:func:`_backdated_paydays`), read off the schedule
    where it reaches, and projected at the owner's cadence beyond it
    (:func:`~._views.projected_paychecks`, the ONE loop that steps it, ledger
    row **P6**).  They are segments of ONE rhythm, each ascending and none
    overlapping the next.

    **The two continuations do not share a producer, and that asymmetry is
    deliberate.**  The forward one yields :class:`~._derive.DerivedPeriod`
    values because :func:`~._views.axis_window` consumes the same sequence as a
    window of periods.  The backward one must NOT produce periods at all: a
    fabricated period is a thing a consumer could try to file into, which is
    what ruling ``pay_calendar:R-PC14`` refuses.  What the two DO share is the
    arithmetic of where a paycheck lands (:func:`~._eras.projected_payday`).

    **It reads every payday the calendar HOLDS, saved or not**: an unsaved
    candidate payday is still a day the owner is paid on, and
    :meth:`~._calendar.PayCalendar.saved` additionally REFUSES a gapped
    schedule, so reading through it would make "how many paydays does this
    month hold" raise for a state that has an answer.  For a calendar built by
    :func:`~._loader.calendar_for` the two sets are equal.

    Args:
        calendar: The owner's schedule.
        first_day: Inclusive lower bound, anywhere on the calendar.

    Yields:
        The paydays, ascending, as plain ``date`` values, through
        :data:`~app.utils.dates.CALENDAR_DATE_MAX`.  None for a calendar
        holding no payday.
    """
    periods = calendar.periods
    if not periods:
        return
    if first_day < periods[0].start_date:
        yield from _backdated_paydays(calendar, first_day)
    yield from paydays_between(periods, first_day, periods[-1].start_date)
    # The projection may open on the paycheck COVERING *first_day*, paid before
    # it: this sequence is of paydays, not of coverage.
    yield from (
        period.start_date
        for period in projected_paychecks(periods, calendar.eras, first_day)
        if period.start_date >= first_day
    )


def _backdated_paydays(calendar: PayCalendar, first_day: date) -> "Iterator[date]":
    """Yield the rhythm's paydays from *first_day* on that fall BELOW the record.

    Plan step **balance:X-bh-2**, ruling **balance:R-IA** as amended
    2026-08-31.  The mirror of :func:`~._views.projected_paychecks` for the
    other end of the schedule: the owner's paydays continue at their cadence
    below the first RECORDED one just as they do above the last, and until this
    existed the engine counted nothing there -- so a month or a calendar year
    the record opens inside was measured from the record's boundary rather than
    from the owner's.

    **An UNSTATED history yields nothing, which is the amendment and the whole
    disposition of this function.**  ``history_opens_on`` is ``NULL`` for every
    owner nobody has asked, and NULL means exactly that -- not "this owner has
    always been paid this way".  Two facts with opposite epistemics cannot
    share one encoding: R-IA's first form let NULL mean the claim, so an owner
    who had never seen the question was counted as having made it.  That is
    the guessing the ruling set out to stop, relocated into the default.

    **The direction is why the unstated answer is the RECORD and not the
    calendar's floor.**  Under-counting a year-to-date reaches the FICA wage
    base late and exhausts an ``annual_cap`` late, both of which UNDERSTATE
    net; under-counting a month ordinal makes a 24-per-year deduction more
    likely to be taken, which understates net again.  Over-counting inverts
    all three.  An application that budgets should guess poor, so where it has
    not been told it counts only what it holds -- which is also, exactly, the
    behaviour before this step, so stating nothing changes nothing.

    **Two bounds decide the rest, and they are different kinds of thing.**  The
    ceiling is the record: strictly below ``periods[0].start_date``, because at
    and above it the saved half is authoritative and a day counted twice would
    inflate every ordinal and every year-to-date.  The floor is the OWNER's
    stated day, inclusive -- a day ON the rhythm is kept, which is the natural
    answer to the question both forms ask.

    **The grid is the EARLIEST ERA's, anchored on its phase** (plan step
    ``C17-b-2``, ruling **R-PC66**; ledger row **PC-502** closed).  Until then
    it was stepped from the first RECORDED payday, which ``C14-e-3``'s writer
    records DISPLACED -- so an owner whose record opens on a closed day had
    every backdated payday off by that displacement, in the half that feeds
    the FICA wage base and every ``annual_cap``: **22** of the 684 rhythm days
    below production's record displace under either convention.  The era and
    the top step come from :func:`~._eras.grid_below_record` since plan step
    ``pay_calendar:C18-b``, the one statement of the grid below the record
    that the "Add earlier paychecks" door records from too, so the door
    cannot write a payday this count does not stand on.  *It asked for the
    era by the span's upper day (:func:`~._eras.era_index_at`) until then,
    which answers the earliest era for every day below a record that opens
    in that era's span -- every record a door writes.*

    **A floor at or after the opening payday yields nothing, and that is a real
    answer rather than a degenerate one.**  It is what an owner whose first
    payday has not happened yet states.  It is also reachable AFTER the fact:
    ``/pay-periods/reset`` rebuilds a schedule from an EARLIER first payday and
    leaves the stored floor untouched, so a bound accepted when it was written
    can end up above the record.  The producer stays total for that, and the
    saved half is unaffected -- the floor bounds the projection, never the rows.

    **``CALENDAR_DATE_MIN`` is no longer a MEANING here, only a bound.**  It is
    where ``ck_pay_schedule_history_opens_range`` stops, so a stated floor
    cannot precede the application's own calendar; nothing reads it as "as far
    back as possible" any more.  An owner who has been paid this way for years
    says so by entering an early date.

    ARITHMETIC rather than a walk from the anchor, for
    :func:`~._projection.project_period_after`'s reason: the lowest rhythm day
    asked for is one division away, and the sequence is lazy, so a caller that
    stops early pays for the paydays it took and not for the ones between them
    and the record.

    **It DISPLACES since plan step ``C14-e-3``, and that half is what closes
    ledger row N-398.**  It open-coded the rhythm twice --
    ``opening + timedelta(days=steps * cadence)`` and ``day -= timedelta(days=
    cadence)`` down the loop -- and ``C14-c`` REFUSED routing them to
    :func:`~._derive.projected_payday` as unruled, because that would have made
    the backward rhythm displace in a step that moved no money.  It is ruled
    now: ``C14-e-3`` displaces *every projected and backdated payday*, so both
    spellings are gone and this reads the same producer the forward half does.
    **The forward half alone does not close N-398**: that row's own worked
    example is the rhythm day 2026-01-01 that payroll really paid 2025-12-31,
    which crosses a TAX YEAR -- so the wage base and every ``annual_cap`` turn
    over between the nominal day and the real one, and only a backward walk
    that displaces puts the paycheck in the year it was paid in.

    **The GRID is walked from the last grid day at or before the floor and the
    DISPLACED day is FILTERED against it**, because that grid day can be paid
    on either side of it.  No step below it is needed: every such day is a full
    cadence lower, and a displacement is strictly shorter than a cadence
    (:func:`~app.utils.business_days.shortest_collision_free_cadence` is the
    longest closed run PLUS ONE, and
    ``pay_schedule_service.reject_shift_on_short_cadence`` holds a displacing
    convention above it), so its payday stays under the floor however ``next``
    pushes it.  Checked against a brute-force reference over 4,000 randomised
    spans -- both conventions, cadences from the collision floor to 40, spans
    to 800 days below the record (``test_pay_calendar_rhythm.py``).  The result
    is ASCENDING because :func:`~app.utils.business_days.shift_to_business_day`
    is monotone and the same floor forbids the collision that would flatten two
    grid days onto one, which is what lets a caller stop at the first payday
    past its span.

    **The two halves are partitioned by GRID INDEX and not by DAY, and an
    adversarial review of ``C14-e-3`` is why.**  The saved half owns the step
    the recorded opening payday STANDS FOR (:func:`~._eras.matched_step` --
    step ``0`` wherever the opening is the era's own first payday, which is
    every owner a door has written) so this one stops at the step below it.
    A first cut bounded only by the DAY ``opening - 1`` and argued that step ``0``
    could never reach it, because ``opening`` is a day money moved and so is
    its own displacement.  **That is false of every payday recorded BEFORE the
    convention was chosen**, which is two POSTs of ``/pay-periods/generate``
    away -- a door ``app/routes/pay_periods.py`` says out loud "reads as
    first-time-only and is not".  Measured on a schedule opening 2026-11-26,
    Thanksgiving, under ``prior``: November answered
    ``(11-12, 11-25, 11-26)``, three paydays for an owner who holds two, the
    2026 year-to-date read **25** against a true 24, and the phantom was the
    DISPLACEMENT of the recorded opening standing beside the opening.  Its
    direction is the one this module's own docstring says to avoid: an extra
    paycheck reaches the FICA wage base and every ``annual_cap`` early, which
    understates tax and OVERSTATES net.

    Below the opening's step nothing can reach the record either: a grid day
    a whole cadence under the opening cannot be pushed up to it, by the
    sub-cadence bound above.  So the index bound alone selects exactly the days
    the saved half does not hold.

    Args:
        calendar: The owner's schedule.  Non-empty, which is the only caller's
            to know.
        first_day: Inclusive lower bound.

    Yields:
        The paydays, ascending, as plain ``date`` values.  **None when the
        owner has stated no history**, which is the commonest answer and the
        first thing this checks; none too when the floor leaves no room below
        the record.
    """
    floor_day = calendar.history_opens_on
    if floor_day is None:
        return
    era, top_step = grid_below_record(calendar.eras, calendar.periods[0].start_date)
    lower = max(first_day, floor_day)
    # Up to the step below the opening's own: that index IS the recorded
    # opening payday, which the SAVED half answers.  Under ``prior`` its
    # displacement can fall below the opening and would stand beside it as a
    # phantom paycheck.
    first_step = cadence_steps_to(era.effective_from, era.rhythm.cadence, lower)
    for steps in range(first_step, top_step + 1):
        payday = projected_payday(era.effective_from, era.rhythm, steps)
        if payday >= lower:
            yield payday


def cadence_on(calendar: PayCalendar, payday: date) -> PayCadence:
    """Return the cadence the owner was paid at on *payday*: its era's.

    **The per-payday answer :attr:`~._calendar.PayCalendar.cadence` does not
    give** (plan step salary:X-av-2, ruling **R-SAL66**; ledger row
    **SAL-569**).  That property answers how often the owner IS paid -- the
    LATEST era's rhythm, the one that continues past the record -- which is
    the right answer to every question about the future.  A paycheck paid
    under an earlier era was paid at THAT era's rhythm, so the paycheck
    engine's divisor and the count Pub 15-T annualises it by are that era's
    count.  Read off the latest era instead, a monthly-era paycheck under a
    later biweekly era was priced at 12/26 of its pay.

    **The era is the one whose PLANNED payday the day stands for**
    (:func:`~._eras.matched_planned`), the rule the calendar places a
    recorded payday by, and it is read in CASH days.  It starts from
    :func:`~._eras.era_index_at` -- an era pays from its first payday, its
    ``effective_from`` displaced under its own convention, so an era taking
    effect on a closed day, whose first paycheck is paid BEFORE its
    ``effective_from``, owns that paycheck -- and differs from it only for a
    record paid early just before a seam, which stands for the NEXT era's
    first payday and is that era's paycheck (the calendar closes it at that
    era's rhythm).  A projected or backdated payday IS a planned payday, so
    for every day the calendar yields rather than records the two readers
    agree.  :func:`~app.services.pay_rhythm.era_covering` asks the question
    in NOMINAL days, the writer's coordinate, and would hand the displaced
    first paycheck to the era before it.  *The first draft of this function
    read ``era_index_at`` alone and said it was the rule the calendar
    derives its periods by; an adversarial review of X-av-2 found the
    early-paid record it misplaces.*

    A free function here rather than a method beside ``cadence``, for ledger
    row **P77**'s reason (this module's docstring states it).

    Args:
        calendar: The owner's schedule.
        payday: The day a paycheck arrives -- saved, projected past the
            record, or stepped back below it (where the earliest era covers
            it, by the same rule).

    Returns:
        The covering era's :class:`~._cadence.PayCadence`.
    """
    index, _step = matched_planned(calendar.eras, payday)
    return PayCadence(calendar.eras[index].rhythm.cadence)


def first_paycheck_at(calendar: PayCalendar, index: int) -> date:
    """Return the payday of era *index*'s first paycheck: the first :func:`cadence_on` reads at it.

    **The paycheck that stands for the era's first PLANNED payday**
    (:func:`~._eras.matched_planned`, the match :func:`cadence_on` reads a
    paycheck's rhythm by): the one covering :func:`~._eras.first_payday_of`
    the era, or, when a record paid the era's first paycheck LATE, so that
    the paycheck covering that day is still the earlier era's, the paycheck
    after it.  A paycheck paid EARLY covers the day and stands for the era
    already.  ``first_payday_of`` already moves the planned day under the
    era's own convention, so the two part only at a RECORD paid on another
    day.  Made-up: biweekly records 2026-01-02 and 01-16, weekly from 02-02;
    a record of 02-01, paid a day early, or of 02-03, a day late, is the
    weekly rhythm's first paycheck, and this answers it where
    ``first_payday_of`` answers 02-02.

    The one statement of where a change of rhythm begins (task#3171):
    the paycheck engine's seams take effect from the first day this
    paycheck pays for, and the salary page's rhythm notice names this day.
    It was ``first_day_paid_at`` until then, which found this paycheck and
    returned only its first paid day, so the notice dated a change by the
    planned payday instead (finding#1587).

    Args:
        calendar: The owner's calendar.
        index: An era after the first: the earliest era has no first
            paycheck, because its rhythm also runs backward below the record.
            Every later era's first payday is at or above the record's
            opening (ruling **R-PC75**, which :func:`~._derive.validate_eras`
            enforces, and ruling **R-PC110** at the door that retires the
            first paydays), so a paycheck covers it.

    Returns:
        The paycheck's payday, saved or projected.
    """
    eras = calendar.eras
    paycheck = calendar.span_containing(first_payday_of(eras[index]))
    if matched_planned(eras, paycheck.start_date)[0] < index:
        paycheck = calendar.span_containing(paycheck.end_date + timedelta(days=1))
    return paycheck.start_date


def rhythm_held_at(calendar: PayCalendar, payday: date) -> PayCalendar:
    """Return *calendar* as it would run on if *payday*'s rhythm never changed again.

    The record through *payday* and the eras through the one that pays it
    (:func:`~._eras.matched_planned`, the match :func:`cadence_on` reads its
    count by), so every later paycheck is projected at that rhythm: a change
    recorded to start later is not in it, nor is a payday recorded after
    *payday* that the rhythm would not have made.  What is paid on or before
    *payday* is unchanged.

    One reader: the pay basis held at a paycheck's terms
    (:meth:`~app.services.payroll_basis.PayrollBasis.hold_terms_on`,
    step#3129), which prices a year of paychecks "at how you are paid now".
    Made-up: every two weeks, with weekly paychecks recorded to start in
    September.  Asked in July, a year of this calendar holds 26 paychecks;
    the owner's own calendar gives a year from January 52.

    Args:
        calendar: The owner's schedule.
        payday: One of its paydays, saved or projected past the record.  Never
            one stepped back below it: the record through such a day is
            empty, and a calendar with no payday projects nothing.

    Returns:
        The held calendar, the same owner's.
    """
    index, _step = matched_planned(calendar.eras, payday)
    return PayCalendar.from_paydays(
        (recorded for recorded in calendar.paydays if recorded[1] <= payday),
        calendar.eras[:index + 1],
        calendar.user_id,
        calendar.history_opens_on,
    )


__all__ = [
    "cadence_on",
    "first_paycheck_at",
    "paid_below_record",
    "payday_covering",
    "payday_on_or_after",
    "paydays_from",
    "paydays_in_month_through",
    "paydays_in_year_before",
    "projection_paydays_in_month_through",
    "rhythm_held_at",
]
