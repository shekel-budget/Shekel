"""The days a bank is closed, worked out here and not asked of the app that is being read.

What a planted change or a step's statement says of a day is held against what the app says of it,
so neither takes the app's own calendar for it.
"""

import calendar
from datetime import date, timedelta


def is_closed(day: date) -> bool:
    """Whether banks are closed on *day*: a weekend, or a Federal Reserve holiday.

    A holiday on a Sunday is kept on the Monday; one on a Saturday closes no other day.
    """
    monday, thursday = calendar.MONDAY, calendar.THURSDAY
    of_the_year = {(1, 1), (6, 19), (7, 4), (11, 11), (12, 25)}
    nth_of_the_month = {
        (1, monday, 3), (2, monday, 3), (9, monday, 1), (10, monday, 2), (11, thursday, 4),
    }
    yesterday = day - timedelta(days=1)
    return (
        day.weekday() >= calendar.SATURDAY
        or (day.month, day.day) in of_the_year
        or (yesterday.weekday() == calendar.SUNDAY
            and (yesterday.month, yesterday.day) in of_the_year)
        or (day.month, day.weekday(), (day.day + 6) // 7) in nth_of_the_month
        or (day.month == 5 and day.weekday() == monday and day.day > 24)
    )
