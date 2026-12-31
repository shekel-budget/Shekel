"""The calendar and the dashboard's day strip put an item on the day it comes out (ruling#7744).

Its due date is under it there, wherever that is another day.  ``seed_periods``' calendar: the
paychecks of Friday, Jan 2, 2026 and every second Friday after.
"""

import re
from datetime import date

import pytest

from app.extensions import db
from tests._recurring_items import monthly_bill
from tests._test_helpers import freeze_today

_HTMX = {"HX-Request": "true"}

#: Each cell of January and February that draws one, by whether it goes the day before.
_DRAWN = {
    True: ({30: "Streaming due Sun 2/1 $100"}, {27: "Streaming due Sun 3/1 $100"}),
    False: ({}, {2: "Streaming due Sun 2/1 $100"}),
}


def _words(markup):
    """What *markup* says, as one line."""
    return " ".join(re.sub(r"<[^>]+>", " ", markup).split())


def _month(client, month):
    """The calendar's page of *month*, 2026."""
    return client.get(
        f"/analytics/calendar?view=month&year=2026&month={month}", headers=_HTMX,
    ).data.decode()


def _drawn(page):
    """``{day: what its cell says of its first item}`` of each day holding one."""
    return {
        int(day): _words(flow) for day, flow in re.findall(
            r'data-day="(\d+)".*?<div class="calendar-day-flow">(.*?)</div>', page,
            flags=re.DOTALL,
        )
    }


def _opened(page):
    """``{day: what the first line of its opened table says}`` of each day holding an item."""
    return {
        int(day): _words(line) for day, line in re.findall(
            r'data-detail-day="(\d+)".*?<tbody>\s*<tr>(.*?)</tr>', page, flags=re.DOTALL,
        )
    }


def _strip(client):
    """What each box of the dashboard's day strip that holds a bill says."""
    page = client.get("/dashboard").data.decode()
    return [
        _words(box) for box in re.findall(
            r'<li class="street__day.*?>(.*?)</li>', page, flags=re.DOTALL,
        ) if "street__due" in box
    ]


@pytest.fixture(name="read_on")
def _read_on(seed_user, monkeypatch, request):
    """Hold today on a day, with $100.00 due every month from Sunday, Feb 1, 2026."""
    request.getfixturevalue("seed_periods")

    def hold(today, before=False):
        """Today is *today*, and the bill goes the business day *before* or after."""
        freeze_today(monkeypatch, today)
        bill = monthly_bill(seed_user, seed_user["account"], date(2026, 2, 1))
        bill.business_day_before = before
        db.session.commit()

    return hold


class TestDueOnADayTheBankIsClosed:
    """$100.00 every month from Sunday, Feb 1, 2026, and what each screen says of it."""

    @pytest.mark.parametrize("before", [True, False])
    def test_the_calendar_draws_it_on_the_day_it_comes_out(self, auth_client, read_on, before):
        """On Friday, Jan 30, or on Monday, Feb 2, and each says it is due on Sunday the 1st.

        The one due Sunday, Mar 1 is on Friday, Feb 27 or Monday, Mar 2.
        """
        read_on(date(2026, 1, 5), before)
        assert (
            _drawn(_month(auth_client, 1)), _drawn(_month(auth_client, 2)),
        ) == _DRAWN[before]

    @pytest.mark.parametrize("before, month, day", [(True, 1, 30), (False, 2, 2)])
    def test_that_day_opened_says_it_in_full(self, auth_client, read_on, before, month, day):
        """In the table a press on the day opens."""
        read_on(date(2026, 1, 5), before)
        assert _opened(_month(auth_client, month)) == {
            day: "Streaming due Sun, Feb 1 Home $100.00 Projected",
        }

    def test_one_due_on_a_day_the_bank_is_open_says_no_date(self, auth_client, read_on):
        """April's, due Wednesday, Apr 1."""
        read_on(date(2026, 1, 5))
        assert _drawn(_month(auth_client, 4)) == {1: "Streaming $100"}

    @pytest.mark.parametrize("before, box", [
        (True, "Today, Fri 30 due Feb 1 Streaming $100.00"),
        (False, "Mon 2 due Feb 1 Streaming $100.00"),
    ])
    def test_the_day_strip_holds_it_that_day(self, auth_client, read_on, before, box):
        """The paycheck of Jan 30 to Feb 12: in Friday the 30th's box, or Monday the 2nd's."""
        read_on(date(2026, 1, 30), before)
        assert _strip(auth_client) == [box]
