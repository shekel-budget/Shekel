"""What is still to come for a companion, and the tidier page beside it.

step#7082, ruling#7349: "Coming up" lists every paycheck of the year ahead with each
envelope still to come (1B), behind a button at the top of the page (2B).  What is on
it is what each paycheck's own page would show, less what is already paid.

The paychecks here are two weeks apart, forty of them, today in the fifth.  The year
ahead is 26 paychecks (52 weeks), so it is the sixth to the thirty-first.
"""

import re
from datetime import timedelta
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.utils.dates import display_today
from tests._events import bought, paid, paid_in_part
from tests._test_helpers import (
    cancelled_by_hand, capture_sql_statements, generate_row_of, given_another_schedule,
    make_income_template, one_off_row_of,
)
from tests._unplanned import bought_once, set_aside
from tests.oracles.recurrence_baseline import ANNUAL

from ._helpers import _make_template, gas_with

NOW, YEAR = 4, 26


@pytest.fixture(name="paychecks")
def _paychecks(seed_schedule_at_cadence):
    """Forty paychecks two weeks apart, today in the fifth."""
    return seed_schedule_at_cadence(14)


def _envelope(seed_user, name="Gas", amount="80.00", *, visible=True):
    """An envelope of every paycheck."""
    return _make_template(
        seed_user, companion_visible=visible, track=True, name=name, amount=amount,
    )


def _one_off(seed_user, period, name, amount="100.00", **stated):
    """A one-time envelope the companion sees, in *period*."""
    return one_off_row_of(
        period, name=name, amount=Decimal(amount), user_id=seed_user["user"].id,
        account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=next(iter(seed_user["categories"].values())).id,
        is_envelope=True, companion_visible=True, **stated,
    )


def _page(browser, address="/companion/coming-up"):
    """A page of the companion's, as text."""
    db.session.commit()
    answer = browser.get(address)
    assert answer.status_code == 200
    return answer.get_data(as_text=True)


def _read(html):
    """The list as it is read: ``[(paycheck, [(what, its small print and figure)])]``."""
    listed = []
    for piece in re.findall(
        r'<h2 class="card-header.*?</h2>|<a class="list-group-item.*?</a>', html, re.S,
    ):
        words = " ".join(unescape(re.sub(r"<[^>]+>", " ", piece)).split())
        if piece.startswith("<h2"):
            listed.append((words, []))
        else:
            listed[-1][1].append(words)
    return listed


def _day(when):
    """A paycheck's heading."""
    return f"{when.strftime('%a, %b')} {when.day} paycheck"


class TestTheList:
    """Each paycheck of the year ahead, and what is still to come in it."""

    def test_each_paycheck_with_its_envelopes(self, companion_client, seed_user, paychecks):
        """Soonest first, and a paycheck holding nothing is not headed."""
        gas = _envelope(seed_user)
        for place in (NOW + 1, NOW + 3):
            generate_row_of(gas, paychecks[place])

        assert _read(_page(companion_client)) == [
            (_day(paychecks[NOW + 1].start_date), ["Gas $80"]),
            (_day(paychecks[NOW + 3].start_date), ["Gas $80"]),
        ]

    def test_what_comes_round_seldom_is_first(self, companion_client, seed_user, paychecks):
        """A yearly envelope and a one-time one, then the everyday ones, each part by name."""
        soon = paychecks[NOW + 1]
        for name in ("Gas", "Allowance"):
            generate_row_of(_envelope(seed_user, name), soon)
        yearly = given_another_schedule(
            _envelope(seed_user, "Vacation", "250.00"), ANNUAL, starts_on=soon.start_date,
        )
        generate_row_of(yearly, soon)
        _one_off(seed_user, soon, "Shoes", "60.00")

        assert _read(_page(companion_client)) == [
            (_day(soon.start_date), ["Shoes $60", "Vacation $250", "Allowance $80", "Gas $80"]),
        ]

    def test_the_day_it_is_for_is_said_where_it_is_not_the_payday(
        self, companion_client, seed_user, paychecks,
    ):
        """A birthday eight days into the paycheck says so; one on the payday does not."""
        payday = paychecks[NOW + 1].start_date
        day = payday + timedelta(days=8)
        _one_off(seed_user, paychecks[NOW + 1], "Birthday", due_date=day)
        _one_off(seed_user, paychecks[NOW + 1], "Outing", due_date=payday)

        assert _read(_page(companion_client))[0][1] == [
            f"Birthday for {day.strftime('%b')} {day.day} $100", "Outing $100",
        ]

    def test_an_envelope_already_bought_from_says_what_is_left(
        self, companion_client, seed_user, paychecks,
    ):
        """$100.00 planned with $30.00 bought early leaves $70, as its card says.

        The $30.00 is this paycheck's, where it was bought, and the $70.00 left is all of it the
        next one plans (comment 7506's Decision on step#6537).
        """
        gift = _one_off(seed_user, paychecks[NOW + 1], "Gift")
        bought(gift, Decimal("30.00"), display_today())

        assert _read(_page(companion_client))[0][1] == ["Gift $70"]
        card = _page(companion_client, f"/companion/period/{paychecks[NOW + 1].id}")
        assert 'aria-label="Gift: $70.00 -- Projected"' in card

    def test_a_bill_paid_in_part_says_what_is_left(self, companion_client, seed_user, paychecks):
        """$80.00 planned with $30.00 of it paid early leaves $50 to come (step#6239, 6537)."""
        bill = gas_with(seed_user, period=paychecks[NOW + 1], track=False)
        assert _read(_page(companion_client))[0][1] == ["Gas $80"]
        paid_in_part(bill, Decimal("30.00"), on=display_today())

        assert _read(_page(companion_client))[0][1] == ["Gas $50"]

    def test_the_money_set_aside_for_one_time_expenses(
        self, companion_client, seed_user, paychecks,
    ):
        """Its amount while nothing has used it, then what a planned order leaves (step#6129).

        350 - 80 = $270.00.
        """
        soon = paychecks[NOW + 1]
        item, _rows = set_aside(seed_user, soon)
        item.companion_visible = True

        assert _read(_page(companion_client))[0][1] == ["Unplanned $350"]
        bought_once(seed_user, soon, "Order", planned="80.00")
        assert _read(_page(companion_client))[0][1] == ["Unplanned $270 left of $350"]

    def test_the_year_ahead_and_no_further(self, companion_client, seed_user, paychecks):
        """The 26th paycheck from now is on it; this one, the last one and the 27th are not."""
        for place, name in (
            (NOW - 1, "Past"), (NOW, "Present"), (NOW + YEAR, "Last"), (NOW + YEAR + 1, "Beyond"),
        ):
            _one_off(seed_user, paychecks[place], name)

        assert _read(_page(companion_client)) == [
            (_day(paychecks[NOW + YEAR].start_date), ["Last $100"]),
        ]

    def test_only_what_is_theirs_to_see_and_still_to_come(
        self, companion_client, seed_user, paychecks,
    ):
        """Not a hidden envelope, one paid, cancelled or deleted, or a what-if's."""
        soon = paychecks[NOW + 1]
        generate_row_of(_envelope(seed_user, "Hidden", visible=False), soon)
        paid(_one_off(seed_user, soon, "Paid"))
        _one_off(seed_user, soon, "Deleted").is_deleted = True
        what_if = Scenario(user_id=seed_user["user"].id, name="What if", is_baseline=False)
        db.session.add(what_if)
        db.session.flush()
        _one_off({**seed_user, "scenario": what_if}, soon, "Supposed")
        cancelled = _one_off(seed_user, soon, "Cancelled")
        db.session.commit()
        cancelled_by_hand(db.session, cancelled)
        _one_off(seed_user, soon, "Shown")

        assert _read(_page(companion_client)) == [(_day(soon.start_date), ["Shown $100"])]

    def test_a_row_opens_its_own_card(self, companion_client, seed_user, paychecks):
        """Its link is its paycheck's page, at the card that page draws for it."""
        gas = generate_row_of(_envelope(seed_user), paychecks[NOW + 1])
        link = re.search(r'href="(/companion/period/[^"]+)"', _page(companion_client))[1]
        address, card = link.split("#")

        assert address == f"/companion/period/{paychecks[NOW + 1].id}"
        assert card == f"card-tp-{gas.id}"
        assert f'id="{card}"' in _page(companion_client, address)

    def test_several_of_one_row_are_one_line_that_opens_their_row(
        self, companion_client, seed_user, paychecks,
    ):
        """$60.00 and $45.00 of Shoes are $105 and a small 2, as the row it opens says.

        Neither's day is said: each has its own, which the row lists (ruling#8074).
        """
        soon = paychecks[NOW + 1]
        for amount, days in (("60.00", 3), ("45.00", 8)):
            _one_off(
                seed_user, soon, "Shoes", amount, due_date=soon.start_date + timedelta(days=days),
            )
        generate_row_of(_envelope(seed_user), soon)

        page = _page(companion_client)

        assert _read(page) == [(_day(soon.start_date), ["Shoes 2 $105", "Gas $80"])]
        address, card = re.search(r'href="(/companion/period/[^"]+)"', page)[1].split("#")
        opened = _page(companion_client, address)
        assert f'id="{card}"' in opened
        assert 'aria-label="Shoes: $105.00 -- 2 purchases"' in opened

    def test_three_paychecks_show_and_the_rest_are_one_tap_away(
        self, companion_client, seed_user, paychecks,
    ):
        """The fourth is folded with a button; with three there is nothing to fold."""
        gas = _envelope(seed_user)
        for place in (1, 2, 3):
            generate_row_of(gas, paychecks[NOW + place])
        assert "Show the whole year" not in _page(companion_client)

        generate_row_of(gas, paychecks[NOW + 4])
        shown, folded = _page(companion_client).split('<div class="collapse" id="coming-later">')

        assert len(_read(shown)) == 3
        assert [day for day, _ in _read(folded)] == [_day(paychecks[NOW + 4].start_date)]
        assert "Show the whole year" in folded

    def test_it_reads_no_more_for_more_rows(self, companion_client, seed_user, paychecks):
        """Two envelopes and six ask the database the same number of questions."""
        def _asked(names):
            for name in names:
                generate_row_of(_envelope(seed_user, name), paychecks[NOW + 1])
            db.session.commit()
            page, statements = capture_sql_statements(
                lambda: companion_client.get("/companion/coming-up").get_data(as_text=True),
            )
            assert all(name in page for name in names)
            return len(statements)

        assert _asked(["One", "Two"]) == _asked(["Three", "Four", "Five", "Six"])


class TestWhoMayOpenIt:
    """The list is a companion's page, and says so when there is nothing on it."""

    def test_the_owner_is_sent_to_the_grid(self, auth_client):
        """As the companion's other pages send them."""
        answer = auth_client.get("/companion/coming-up")

        assert answer.status_code == 302
        assert answer.headers["Location"].endswith("/grid")

    def test_nobody_signed_in_is_sent_to_the_sign_in(self, client):
        """It is behind the login gate."""
        answer = client.get("/companion/coming-up")

        assert answer.status_code == 302
        assert "/login" in answer.headers["Location"]

    @pytest.mark.usefixtures("paychecks")
    def test_nothing_planned(self, companion_client):
        """Forty paychecks and nothing in them."""
        assert "Nothing is planned after this paycheck." in _page(companion_client)

    def test_no_paycheck_holds_today(self, companion_client):
        """An owner with no schedule that reaches today, as on the landing page."""
        assert "No pay periods available yet." in _page(companion_client)


class TestTheTwoButtons:
    """Which page is showing, and the way to the other."""

    @staticmethod
    def _lit(html):
        """The button marked as the page that is showing, of the two."""
        return re.findall(r'<a href="([^"]+)"[^>]*aria-current="page"', html)

    def test_the_page_showing_is_marked(self, companion_client, paychecks):
        """This paycheck, the list, and neither on another paycheck's page."""
        assert self._lit(_page(companion_client, "/companion/")) == ["/companion/"]
        assert self._lit(_page(companion_client)) == ["/companion/coming-up"]
        this_one = _page(companion_client, f"/companion/period/{paychecks[NOW].id}")
        assert self._lit(this_one) == ["/companion/"]

        other = _page(companion_client, f"/companion/period/{paychecks[NOW + 1].id}")
        assert not self._lit(other)
        assert '<a href="/companion/"' in other
        assert '<a href="/companion/coming-up"' in other


class TestTheTidierPage:
    """No heading over a list this short, and no section for income there is none of."""

    def test_envelopes_alone_have_no_headings(self, companion_client, seed_user, paychecks):
        """No Income, no Expenses and no category over them."""
        row = generate_row_of(_envelope(seed_user), paychecks[NOW])
        page = _page(companion_client, "/companion/")
        group = next(iter(seed_user["categories"].values())).group_name

        assert f'id="card-tp-{row.id}"' in page
        assert page.count("<section") == 1
        assert "<h2" not in page
        assert "mobile-group-header" not in page
        assert f"\n                {group}\n" not in page

    def test_income_they_may_see_is_headed(self, companion_client, seed_user, paychecks):
        """An income item would read as an envelope without its heading."""
        generate_row_of(_envelope(seed_user), paychecks[NOW])
        generate_row_of(
            make_income_template(db.session, seed_user, companion_visible=True), paychecks[NOW],
        )
        page = _page(companion_client, "/companion/")

        assert re.findall(r"<h2[^>]*>([^<]+)</h2>", page) == ["Income", "Expenses"]
        assert page.index(">Income<") < page.index("Paycheck") < page.index(">Expenses<")
