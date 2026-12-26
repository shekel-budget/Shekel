"""
Shekel Budget App -- The day a date typed for something due on paydays names

Something that repeats by paycheck is due on its paydays, and its first on whatever day its
owner types (**ruling#6630**): $200.00 every paycheck with "Feb 4" typed on Jan 30 is paid by
the Jan 23 paycheck and due Feb 4, Feb 6, Feb 20.  :func:`day_first_due` says which day that
is, for a date typed alone (:mod:`app.services.next_due`) and for one typed with a change of
how often it repeats (:mod:`app.services.new_rhythm`), so both read one date alike.

**The next payday takes the date where the paycheck it falls in cannot**: it has paid its own
already, and would pay for two, or a monthly limit skips it.  An envelope covers its paycheck
from its payday, so it is never due in the middle of one
(:meth:`~app.services.recurrence.ResolvedRecurrence.as_envelopes_in`).

Services-boundary discipline (``CLAUDE.md`` Architecture): a line and a spec in, a day out; no
Flask symbol, no write, and today is the line's.
"""

from dataclasses import replace
from datetime import date

from app.enums import RecurrenceUnitEnum
from app.services.line_places import DefinitionLine, LinePlace
from app.services.pay_calendar import payday_covering
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    AuthoredLine,
    DueOn,
    RecurrenceSpec,
    occurrences,
)
from app.utils.dates import CALENDAR_DATE_MAX


def day_first_due(
    line: DefinitionLine, spec: RecurrenceSpec, definition: object,
) -> date:
    """Return the day the first of *spec*'s is due, for the date its owner typed.

    Args:
        line: The definition's line as it stands, before the save.
        spec: The repeat by paycheck the save leaves, from the date typed: a day of today or
            later.  How many paychecks apart it repeats is not read, since any can be first.
        definition: What the save leaves the definition as, read for the paychecks it is an
            envelope in.

    Returns:
        For a bill, the date typed; the first payday after it whose paycheck can pay for one
        where its own cannot.  For an envelope, the payday of the same paycheck, gone by only
        where that paycheck's is there still to be paid, which the date then leaves as it is.
        **The date typed too where one already paid is due that very day**, which the save
        refuses: it is likelier a slip than a second bill.
    """
    calendar, typed = line.ctx.calendar(), spec.stated_day
    repeat = line.ctx.resolved_for(
        AuthoredLine(replace(
            spec, starts_on=DueOn(typed), interval_n=1,
            starts_at_place=FIRST_PLACE_IN_LINE, end_bound=NEVER_ENDS,
        )),
        definition,
    )
    for occurrence in occurrences(repeat, calendar, through=CALENDAR_DATE_MAX):
        payday = payday_covering(calendar, occurrence.day)
        its_own = _of_the_paycheck(line, payday)
        is_owed = any(place.is_unpaid for place in its_own)
        if its_own and not is_owed and all(place.due != typed for place in its_own):
            continue
        if is_owed or occurrence.day >= line.today:
            return occurrence.day
    return typed


def _of_the_paycheck(line: DefinitionLine, payday: date) -> list[LinePlace]:
    """Return *line*'s bills that are the paycheck of *payday*'s own, paid or not.

    Args:
        line: The line as it stands.
        payday: The paycheck's payday.

    Returns:
        Those a row holds, but for one its owner deleted.  **None for a line that repeats
        another way**: rent paid Jan 25 is January's, and no paycheck's own.
    """
    if line.resolved.newest.unit is not RecurrenceUnitEnum.PERIOD:
        return []
    return [
        place for place in line.of_this_rhythm(line.rows.values())
        if (place.is_held or place.is_unpaid) and line.comes_at(place.day) == payday
    ]


__all__ = ["day_first_due"]
