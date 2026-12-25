"""The next paycheck to open, past the saved schedule as well as inside it.

The package's THIRD shape (plan step **R16-b-2**).  :mod:`._searches` answers
"which period is X" and :mod:`._views` "which SLICE of this schedule does a
surface report over", both bounded by what has been SAVED.  This one answers
"which paycheck opens next" and does not stop where the saved schedule stops,
because an owner goes on being paid after the last payday anyone has recorded.
The schedule's horizon is a MATERIALISATION boundary, not a fact about how
often the money arrives.

It answers a PERIOD, projected where no saved one is reached, for a reader that
needs one.  A reader that needs the owner's paydays asks
:func:`~._rhythm.paydays_from`, which replaced this module's walk of paychecks
at step#1084: it is the same run, and it reaches below the record too, where
there is no period to answer with.

**A function here rather than a method on
:class:`~._calendar.PayCalendar`**: that class carries one method per question
with the caller-level argument for each, and stands within a few lines of
pylint's 1,000-line ceiling (ledger rows **P64** and **P77**).  It sits after
:mod:`._calendar` in the package's chain, which is why it can take a whole
calendar where a view producer takes a period tuple.

Pure: no session, no clock, no Flask.  Every answer is a function of the
paydays and the cadence the calendar carries.
"""
from datetime import date, timedelta

from ._calendar import PayCalendar
from ._derive import DerivedPeriod
from ._projection import project_period_after


def span_starting_on_or_after(
    calendar: PayCalendar, day: date,
) -> "DerivedPeriod | None":
    """Return the first span opening on or after *day*, projecting past the horizon.

    :meth:`~._calendar.PayCalendar.period_starting_on_or_after`'s TOTAL
    companion, the pairing :meth:`~._calendar.PayCalendar.span_containing`
    already makes against :meth:`~._calendar.PayCalendar.period_containing`:
    the saved search answers where the schedule reaches, and this one keeps
    answering past it on the era covering each day.  Plan step **R16-b-2** added
    it because the balance seam's ESTIMATED loan tier places every occurrence
    a definition names on the paycheck its row WOULD live in, saved or not
    (ruling **R-R69**), and a ``Monthly First`` definition places on "the NEXT
    paycheck" -- which past the horizon is a projection, exactly as a span is.

    A function here rather than a 21st method on the door, for the reason the
    module docstring gives: the door's two ceilings fire on the NUMBER of
    questions, and this is a walk's question (keep answering past the saved
    schedule) rather than a search's.

    A projected period carries ``period_id = None`` and continues the saved
    ``period_index``, so a caller needing a foreign-key target cannot mistake
    one for a saved row.  Before the opening bound the SAVED search already
    answers -- the owner's first paycheck opens on or after any earlier day --
    so nothing is projected backwards here, and the ruling of 2026-08-10 holds
    by construction rather than by a guard.

    Args:
        calendar: The owner's schedule.
        day: The calendar day to search forward from, inclusive.

    Returns:
        The first :class:`~._derive.DerivedPeriod` whose ``start_date`` is on
        or after *day* -- MATERIALISED when the schedule reaches one, projected
        when it does not -- or ``None`` for an empty calendar.
    """
    saved = calendar.period_starting_on_or_after(day)
    if saved is not None:
        return saved
    horizon = calendar.horizon()
    if horizon is None:
        return None
    # No saved period opens on or after *day*, so the answer is projected.
    # ``project_period_after`` answers the projection COVERING a day past the
    # horizon; probe from the later of *day* and the first uncovered day, and
    # step one period forward when the covering span opened before *day* (a
    # *day* inside a projected span, or inside the last saved one).
    covering = project_period_after(
        calendar.periods, calendar.eras,
        max(day, horizon + timedelta(days=1)),
    )
    if covering.start_date >= day:
        return covering
    return project_period_after(
        calendar.periods, calendar.eras,
        covering.end_date + timedelta(days=1),
    )


__all__ = ["span_starting_on_or_after"]
