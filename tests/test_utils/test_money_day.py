"""Which day an item's money moves, by the one rule (step#1253).

:func:`app.utils.money_day.money_day`: a bank that is closed on the due day takes the money the
business day before or the business day after (ruling#7743), and three kinds of item stay on their
due day whatever the bank does.  Each expected day is read off a calendar by hand; which days the
banks close is ``test_business_days.py``'s.
"""

from datetime import date

import pytest

from app.utils.money_day import money_day

#: ``(the day it is due, the business day before, the business day after)``.
_CLOSED = [
    # A Sunday: Friday, Jan 30 or Monday, Feb 2.
    (date(2026, 2, 1), date(2026, 1, 30), date(2026, 2, 2)),
    # A Saturday before a holiday Monday, Dr. King's: Friday, Jan 16 or Tuesday, Jan 20.
    (date(2026, 1, 17), date(2026, 1, 16), date(2026, 1, 20)),
    # A Thursday holiday, Thanksgiving: Wednesday, Nov 25 or Friday, Nov 27.
    (date(2026, 11, 26), date(2026, 11, 25), date(2026, 11, 27)),
    # New Year's Day on a Saturday: banks are open the Friday, Dec 31, as offices are not.
    (date(2028, 1, 1), date(2027, 12, 31), date(2028, 1, 3)),
]

_NOTHING_KEEPS_IT = {"on_a_card": False, "is_envelope": False, "dated_by_a_payday": False}


@pytest.mark.parametrize("due, day_before, day_after", _CLOSED)
def test_a_closed_bank_takes_it_the_way_it_goes(due, day_before, day_after):
    """The nearest open day on the side its item says, however many days are closed together."""
    assert money_day(due, before=True, **_NOTHING_KEEPS_IT) == day_before
    assert money_day(due, before=False, **_NOTHING_KEEPS_IT) == day_after


@pytest.mark.parametrize("before", [True, False])
def test_an_open_bank_takes_it_on_the_day_it_is_due(before):
    """Friday, Jul 3, 2026: offices close for the Saturday holiday and banks do not."""
    for due in (date(2026, 7, 3), date(2026, 4, 1)):
        assert money_day(due, before=before, **_NOTHING_KEEPS_IT) == due


@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("keeps_it", list(_NOTHING_KEEPS_IT))
def test_each_kind_no_bank_takes_on_a_day_stays_on_its_own(keeps_it, before):
    """On a card, money set aside, or dated by a payday: Sunday, Feb 1 it is, either way."""
    says = {**_NOTHING_KEEPS_IT, keeps_it: True}
    assert money_day(date(2026, 2, 1), before=before, **says) == date(2026, 2, 1)
