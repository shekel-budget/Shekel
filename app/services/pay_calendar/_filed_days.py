"""The days whose records file under some of an owner's paychecks.

:meth:`~._calendar.PayCalendar.filing_period` turned round.  That one is handed a day and
answers the saved paycheck a record dated on it files under; a page that loads a few paychecks
has those, and asks the database for the records dated on their days (step#6537).
"""

from collections.abc import Collection
from datetime import date, timedelta
from typing import NamedTuple

from ._calendar import PayCalendar
from ._searches import materialised_periods


class FiledDays(NamedTuple):
    """An unbroken run of days, both ends in it.

    Attributes:
        first: The first of them, ``date.min`` where every earlier day is one too.
        last: The last, ``date.max`` where every later day is.
    """

    first: date
    last: date


def days_filed_under(
    calendar: PayCalendar, period_ids: Collection[int],
) -> FiledDays | None:
    """Return the days that file under *period_ids*' paychecks, as one run.

    A day files under the last saved paycheck to have begun, so a paycheck's days run from its
    payday to the day before the next saved one.  Every day before the first saved paycheck
    files under that one too, and the last has no next, so the run is open at that end where
    it is asked for.  Paychecks with others between them are answered with the days of those
    too.

    Args:
        calendar: The owner's pay calendar.
        period_ids: The paychecks, by ``budget.pay_periods.id``.

    Returns:
        The days; ``None`` where the calendar holds none of the paychecks.
    """
    saved = materialised_periods(calendar.periods)
    asked = [at for at, period in enumerate(saved) if period.period_id in period_ids]
    if not asked:
        return None
    return FiledDays(
        first=date.min if asked[0] == 0 else saved[asked[0]].start_date,
        last=(
            date.max if asked[-1] == len(saved) - 1
            else saved[asked[-1] + 1].start_date - timedelta(days=1)
        ),
    )
