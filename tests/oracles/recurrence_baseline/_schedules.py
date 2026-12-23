"""The two pay schedules every shape is captured against, and each one's calendar.

A biweekly schedule and a deliberately long 90-day one, built as unsaved pay periods the way
the application generates them; each period's last covered day, spelled out for rows no
calendar holds; the owner every spec and calendar the oracle builds names; and the
resolver's calendar of a schedule, built from its paydays.
"""

from datetime import date, timedelta

from app.models.pay_period import PayPeriod
from app.services.pay_calendar import PayCalendar

from tests._test_helpers import eras_of


#: The baseline schedule's first payday.  A literal, and a LEAP year, so
#: February 29 clamping is covered rather than assumed.
SCHEDULE_START: date = date(2024, 1, 1)


#: Days between paydays.  14 is the app's own default
#: (``BaseConfig.DEFAULT_PAY_CADENCE_DAYS``); the matcher's behaviour at longer
#: cadences is defect D3 in the plan and is captured by its own shapes, the
#: ``long_cadence`` ones ``_shape_set.py`` builds.
SCHEDULE_CADENCE_DAYS: int = 14


#: Periods in the baseline schedule.  79 biweekly periods span just over three
#: calendar years (2024-01-01 to 2027-01-04), which puts three year boundaries
#: and one February 29 inside the window.
SCHEDULE_PERIOD_COUNT: int = 79


#: A second, deliberately LONG cadence.  The reverse matcher inspected only
#: the months of a period's two endpoints, so a period spanning more than two
#: months silently dropped the interior ones (plan defect D3).  ``cadence_days``
#: is user-selectable 1..365, so this was reachable configuration, not a
#: hypothetical -- and freezing the WRONG answer here was deliberate: plan step
#: R4a changed these lines and no others, which is what made the fix visible in
#: a diff instead of asserted in a message.
LONG_CADENCE_DAYS: int = 90


#: Periods in the long-cadence schedule -- twelve quarters, three years, so the
#: two schedules cover the same span.
LONG_CADENCE_PERIOD_COUNT: int = 12


def build_schedule(
    start: date, cadence_days: int, count: int,
) -> list[PayPeriod]:
    """Return ``count`` contiguous unflushed pay periods, each with an id.

    Paydays ``cadence_days`` apart, read as the application reads an owner's:
    each period ends the day before the next payday, and the last one
    ``cadence_days - 1`` days after its own, so the schedule is CONTIGUOUS and
    every date from the first payday to the last period's end falls in exactly
    one period.  That totality is the property the redesign's
    forward placement depends on, so the baseline must be built the same way
    the app builds one.

    **Each row carries an explicit ``id`` since pay-calendar plan step
    C2-f2b**, and the reason is fidelity rather than plumbing.  These rows are
    never flushed, so SQLAlchemy left ``id`` as ``None`` and
    :func:`build_shape_calendar` handed the resulting ``(None, payday)`` pairs
    to :meth:`PayCalendar.from_paydays` -- giving the oracle a calendar every
    one of whose periods is an UNSAVED CANDIDATE.  The application cannot
    produce one: ``calendar_for`` reads saved rows, so every period the
    recurrence engine actually places against has an id.  The baseline was
    therefore grading the engine on a schedule shape production never holds,
    which C2-f2b surfaced by making
    :meth:`~app.services.pay_calendar.PayCalendar.period_containing` filter to
    materialised periods -- the same filter its four sibling searches already
    apply, because this answer becomes ``transactions.pay_period_id`` and that
    column is ``NOT NULL``.

    The ids are positional and start at 1 so they cannot be confused with the
    0-based ``period_index`` the calendar derives (ledger row **P13**'s
    confusion).  The snapshot records period INDICES, so it did not move.

    Args:
        start: The first payday.
        cadence_days: Days between paydays.
        count: How many periods to build.

    Returns:
        Unflushed :class:`~app.models.pay_period.PayPeriod` rows in payday
        order, each carrying a 1-based ``id``.
    """
    periods = []
    for index in range(count):
        period_start = start + timedelta(days=cadence_days * index)
        periods.append(PayPeriod(id=index + 1, start_date=period_start))
    return periods


def period_last_covered_day(
    periods: "list[PayPeriod]", cadence_days: int, index: int,
) -> date:
    """Return the inclusive last day the period at *index* covers.

    **The span rule written out for THIS module's unsaved schedules**, which
    plan step ``pay_calendar:C4-c`` is why it has to be written out at all: a
    period's last covered day was a stored column until that step dropped it,
    and the rows :func:`build_schedule` returns are UNSAVED and carry no owner,
    so ``_test_helpers.last_covered_day`` cannot answer for them -- it resolves
    the span through ``calendar_for``, and no calendar holds a row that was
    never flushed.

    The rule is the application's, spelled independently rather than imported:
    the day before the NEXT payday, or -- for the last period, which has no
    successor -- the payday plus one cadence minus a day.  Writing it here is
    what keeps this module an ORACLE: a baseline that asked
    ``derive_periods`` for the answer would agree with the engine by
    construction.

    Pure, which is this module's own property: no session, no clock.

    Args:
        periods: A contiguous schedule from :func:`build_schedule`, non-empty.
        cadence_days: The cadence it was built at.
        index: The 0-based position whose span to answer, which is also that
            period's ordinal -- the schedules here are built in payday order.

    Returns:
        The inclusive last day of that period.
    """
    if index + 1 < len(periods):
        return periods[index + 1].start_date - timedelta(days=1)
    return periods[index].start_date + timedelta(days=cadence_days - 1)


def schedule_horizon(periods: "list[PayPeriod]", cadence_days: int) -> date:
    """Return the last day *periods* covers.

    :func:`period_last_covered_day` at the last index, kept as its own name
    because "how far does this schedule reach" is the question most callers
    ask and spelling the index at each of them is where an off-by-one lives.

    Args:
        periods: A contiguous schedule from :func:`build_schedule`, non-empty.
        cadence_days: The cadence it was built at.

    Returns:
        The inclusive last day of the last period.
    """
    return period_last_covered_day(periods, cadence_days, len(periods) - 1)


#: The owner every spec and calendar this package builds names.  The baseline's
#: pay periods are unsaved and carry no ``user_id``, and
#: ``app.services.recurrence.resolve`` REFUSES a spec paired with another
#: user's schedule -- so one constant is what keeps the two halves agreeing.
SHAPE_USER_ID: int = 1


def build_shape_calendar(
    periods: list[PayPeriod], cadence_days: int,
) -> PayCalendar:
    """Return the resolver's view of one of this module's schedules.

    **Built from the PAYDAYS since plan step C2-b2**, which is what the
    application does: a period's ordinal and its last covered day are derived
    from the payday set and the owner's cadence, so handing over the stored
    columns would hand over a second answer.  Both schedules here are
    contiguous and generated at one cadence, so the derived ends reproduce the
    stored ones exactly -- which is why the frozen baseline blob does not move.

    Args:
        periods: A schedule from :func:`build_schedule`.
        cadence_days: The cadence that schedule was generated at.

    Returns:
        The :class:`~app.services.pay_calendar.PayCalendar` for
        :data:`SHAPE_USER_ID`.
    """
    paydays = [(period.id, period.start_date) for period in periods]
    return PayCalendar.from_paydays(
        paydays=paydays,
        eras=eras_of(paydays, cadence_days),
        user_id=SHAPE_USER_ID,
        history_opens_on=None,
    )
