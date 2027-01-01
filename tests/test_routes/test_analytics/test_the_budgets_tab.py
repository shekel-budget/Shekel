"""The Budgets tab: each budget beside what it has really come to (step#7650, ruling#7920).

What counts and what is suggested is graded in ``test_budget_check.py`` and
``test_budget_offer.py``, how a line is worded in ``test_what_the_budgets_tab_says.py``, and its
buttons pressed in ``test_an_amount_suggested.py``.  These read the page whole.

**The world**, on ``seed_periods``: biweekly paychecks from 2026-01-02, so five have ended by
March 20 (this package's conftest), the last on March 12, and no account has a bank file.

* Food, $100.00: $150.00, then $130.00.  $140.00 on average, 40 x 26 = $1,040.00 a year over.
* Unplanned, $50.00: $90.00, $0.00, $60.00, $0.00 and $0.00 bought once.  150 / 5 = $30.00,
  20 x 26 = $520.00 a year under.
* Phone, a bill of $80.00: charged $80.00, $90.00 and $90.00, so its price is $90.00, 10 x 26 =
  $260.00 a year over.
* Filters, $40.00: cancelled twice.
* Gas, $80.00: $82.00, 2.5% over, with $12.00 more on a one-time item called Gas.
* Camp, $200.00: open in this paycheck with nothing bought.

Gas's $12.00 is a one-time expense too, in the first paycheck, and $78.00 was called Shoes.
"""

import pytest

from app.enums import LeftoverAnswerEnum
from tests._budgets import a_budget, came_round, cancelled, charged
from tests._empty import EMPTY_LIST
from tests._test_helpers import generate_row_of
from tests._unplanned import bought_once, set_aside
from tests.figures.page import parsed
from tests.test_routes.test_analytics._helpers import _shell_autoload_target

_URL = "/analytics/budgets"


def _tab(client):
    """The tab as htmx asks for it, as a tree."""
    answer = client.get(_URL, headers={"HX-Request": "true"})
    assert answer.status_code == 200
    return parsed(answer.get_data(as_text=True))


def _said(tab, css_class):
    """The text of each element of *tab* with *css_class*."""
    return [one.text() for one in tab.inside(css_class)]


@pytest.fixture(name="world")
def _world(seed_user, seed_periods):
    """The module docstring's world."""
    food = a_budget(seed_user, "Food", "100.00")
    phone = a_budget(
        seed_user, "Phone", "80.00", left_over=LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
    )
    filters = a_budget(seed_user, "Filters", "40.00")
    gas = a_budget(seed_user, "Gas", "80.00")
    camp = a_budget(seed_user, "Camp", "200.00")
    set_aside(seed_user, seed_periods[5], amount="50.00")
    for period, food_cost, phone_cost in zip(
        seed_periods[:3], ("150.00", "130.00", None), ("80.00", "90.00", "90.00"), strict=True,
    ):
        charged(phone, period, phone_cost)
        if food_cost is not None:
            came_round(food, period, food_cost)
    for period in seed_periods[:2]:
        cancelled(generate_row_of(filters, period))
    came_round(gas, seed_periods[0], "82.00")
    came_round(camp, seed_periods[5], closed=False)
    bought_once(seed_user, seed_periods[0], "Shoes", "78.00")
    bought_once(seed_user, seed_periods[0], "Gas", "12.00")
    bought_once(seed_user, seed_periods[2], "Books", "60.00")


@pytest.mark.usefixtures("world")
class TestTheTab:
    """Every budget of the world above, the largest effect in a year first."""

    def test_the_lines(self, auth_client):
        """Each says what it comes to, beside its amount, how often, and what to do."""
        tab = _tab(auth_client)

        assert _said(tab, "bc-line") == [
            "Food every paycheck $140.00 a paycheck planned $100.00 over in 2 of 2 Change",
            "Unplanned one-time expenses $30.00 a paycheck set aside $50.00 "
            "less than that in 3 of 5 What's in it",
            "Phone every paycheck $90.00 a paycheck planned $80.00 over in 2 of 3 "
            "Charged $90.00 the last 2 times Use $90.00 Leave at $80.00",
            "Filters every paycheck $40.00 still planned Cancelled the last 2 times "
            "Change Archive",
        ]
        assert _said(tab, "bc-over") == ["over in 2 of 2", "over in 2 of 3"]

    def test_the_rest_are_folded_away(self, auth_client):
        """Gas is close to its amount, and nothing says what Camp comes to."""
        tab = _tab(auth_client)

        assert _said(tab, "bc-fold") == [
            "The other 2: close to their amount, or too soon to say",
        ]
        assert _said(tab, "bc-rest") == [
            "came to planned",
            "Gas $12.00 more on 1 one-time item of the same name "
            "$2.00 over last time, Jan 2, 2026 came to $82.00 planned $80.00",
            "Camp Nothing bought yet planned $200.00",
        ]
        assert _said(tab, "bc-foot") == [
            "Counted through Mar 12. A paycheck counts once it has ended and your bank files "
            "reach 5 days past it. A bill counts as soon as it's paid.",
        ]
        assert _said(tab, "bc-nothing") == EMPTY_LIST

    def test_each_rounds_bar_says_its_day_and_amount(self, auth_client):
        """Food's two and Phone's three, and Unplanned's five paychecks."""
        charts = list(_tab(auth_client).inside("bc-rounds"))

        assert [
            [each.attributes["data-bs-title"] for each in chart.children if each.tag == "g"]
            for chart in charts
        ] == [
            ["Jan 2: $150.00", "Jan 16: $130.00"],
            ["Jan 2: $90.00", "Jan 16: $0.00", "Jan 30: $60.00", "Feb 13: $0.00",
             "Feb 27: $0.00"],
            ["Jan 2: $80.00", "Jan 16: $90.00", "Jan 30: $90.00"],
        ]
        assert charts[0].attributes["aria-label"] == (
            "Food, each time beside $100.00: Jan 2: $150.00, Jan 16: $130.00"
        )
        assert [len(list(chart.inside("bc-rounds__bar--over"))) for chart in charts] == [2, 2, 2]


def test_with_nothing_repeating_it_says_what_it_is_for(auth_client, seed_periods):
    """And how a paycheck comes to count, with none counted yet said of none."""
    assert len(seed_periods) == 10
    tab = _tab(auth_client)

    assert _said(tab, "bc-nothing") == [
        "Nothing here yet. Once an expense on Recurring has come round, you'll see here what "
        "it really came to.",
    ]
    assert _said(tab, "bc-line") == _said(tab, "bc-fold") == EMPTY_LIST
    assert _said(tab, "bc-foot")[0].startswith("A paycheck counts once it has ended")


@pytest.mark.usefixtures("seed_periods")
def test_its_address_opens_the_page_on_it(auth_client):
    """A link or a reload draws Analytics with Budgets chosen, which then loads it."""
    page = auth_client.get(_URL).get_data(as_text=True)

    assert _shell_autoload_target(page) == _URL
    [active] = [
        one for one in parsed(page).inside("nav-link") if one.attributes.get("role") == "tab"
        and one.attributes["aria-selected"] == "true"
    ]
    assert (active.text(), active.attributes["hx-get"]) == ("Budgets", _URL)


def test_another_owner_sees_none_of_it(second_auth_client, seed_user, seed_periods):
    """A budget of one owner's is on no other's tab."""
    food = a_budget(seed_user, "Food", "100.00")
    came_round(food, seed_periods[0], "150.00")

    assert _said(_tab(second_auth_client), "bc-name") == EMPTY_LIST
