"""A finished paycheck's end balance on Budget opens how close it came (step#7101, ruling#7896).

On a computer it is in the table's last row, and on a phone in the paycheck's own card; each is
drawn by the page, and again by the read that follows a change.  Which paychecks have an answer is
``test_how_close_report.py``'s, and what it opens is ``test_the_how_close_tab.py``'s.

**The schedule**, ``seed_periods``: biweekly paychecks from 2026-01-02.  It is March 20, so the
paychecks through February 26 and March 12 are finished and the one through March 26 is not.
Checking holds $1,000.00, and $35.00 of shoes on March 1 leaves $965.00.
"""

from datetime import date

import pytest

from app.enums import StatusEnum
from app.extensions import db
from tests._empty import EMPTY_LIST
from tests._grid_reads import grid_page, read_address, read_again, table_read
from tests._kept_forecasts import write_down
from tests._recurring_items import empty_savings
from tests._test_helpers import add_txn, freeze_today
from tests.figures.page import parsed

#: Three paychecks from the one that ended February 26.
_FROM_FEBRUARY = "?periods=3&offset=-2"


@pytest.fixture(autouse=True)
def _on_march_20(monkeypatch):
    """The day of the module docstring."""
    freeze_today(monkeypatch, date(2026, 3, 20))


@pytest.fixture(name="periods")
def _periods(request, seed_user):
    """The schedule, once the shoes are bought."""
    periods = request.getfixturevalue("seed_periods")
    add_txn(
        db.session, seed_user, periods[4], "Shoes", "35.00", status_enum=StatusEnum.DONE,
        due_date=date(2026, 3, 1), settled_on=date(2026, 3, 1),
    )
    db.session.commit()
    return periods


def _opens(page):
    """What each end balance of *page* that can be pressed says, and where it goes."""
    return [
        (link.text(), link.attributes["href"]) for link in parsed(page).inside("balance-link")
    ]


def _how_close(period):
    """The tab's address for *period*."""
    return f"/analytics/how-close?period_id={period.id}"


@pytest.fixture(name="written_down")
def _written_down(request, seed_user):
    """A forecast of January 17, over the module docstring's schedule."""
    request.getfixturevalue("periods")
    write_down(seed_user, date(2026, 1, 17))


@pytest.mark.usefixtures("written_down")
class TestAFinishedPaychecksEndBalance:
    """One Shekel had written a balance down for is a link, and every other is the figure alone."""

    def test_in_the_table_as_the_page_loads(self, auth_client, periods):
        """In whole dollars, as the table writes money; the paycheck under way is not a link."""
        page = grid_page(auth_client, _FROM_FEBRUARY)

        in_the_table = [
            link.text() for row in parsed(page).inside("balance-row-summary")
            for link in row.inside("balance-link")
        ]
        assert in_the_table == ["$1,000", "$965"]
        assert ("$1,000", _how_close(periods[3])) in _opens(page)
        assert ("$965", _how_close(periods[4])) in _opens(page)

    def test_in_the_table_after_a_change(self, auth_client, periods):
        """The read that follows one draws the row again, links and all."""
        assert _opens(table_read(auth_client, _FROM_FEBRUARY)) == [
            ("$1,000", _how_close(periods[3])), ("$965", _how_close(periods[4])),
        ]

    def test_in_a_phones_card_as_the_page_loads_and_after_a_change(self, auth_client, periods):
        """To the cent, as the card writes it."""
        page = grid_page(auth_client, _FROM_FEBRUARY)
        after = read_again(auth_client, read_address(page, "phone-read")).get_data(as_text=True)

        for drawn in (page, after):
            assert ("$1,000.00", _how_close(periods[3])) in _opens(drawn)
        assert _how_close(periods[5]) not in page + after

    def test_none_on_another_accounts_budget(self, auth_client, seed_user):
        """Savings' own balances are not what the tab is about."""
        savings = empty_savings(seed_user)

        page = grid_page(auth_client, f"{_FROM_FEBRUARY}&account_id={savings.id}")

        assert _opens(page) == EMPTY_LIST


@pytest.mark.usefixtures("periods")
def test_none_before_a_balance_was_written_down(auth_client):
    """The past is not rebuilt, so the page is as it was."""
    page = grid_page(auth_client, _FROM_FEBRUARY)

    assert "$965" in page
    assert "balance-link" not in page
