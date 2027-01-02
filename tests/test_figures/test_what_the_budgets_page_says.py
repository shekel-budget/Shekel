"""What step#7650's module says Analytics' Budgets and the one-time average say, against the pages.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up budgets worked by hand,
and then against the page itself.  An item that comes every paycheck comes 26 times a year.
"""

import json
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise

import pytest

from app.enums import LeftoverAnswerEnum, OneTimeAnswerEnum
from app.extensions import db
from app.services.template_amount_service import set_amount
from app.utils.dates import add_months
from tests._budgets import a_budget, came_round, cancelled, charged
from tests._cadences import ANNUAL, EVERY_N_PERIODS, MONTHLY
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._statement_rows import an_import
from tests._test_helpers import generate_row_of, last_covered_day
from tests._unplanned import bought_once, set_aside
from tests.figures import plans
from tests.figures.closed_days import is_closed
from tests.figures.families import read_figures
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.test_figures._expecting import MODULES, amounts, expect

_MODULE = MODULES / "a_budget_says_what_it_really_comes_to.py"
_THE_PAGE = "page/analytics/budgets"
_NEW_FORM = "page/templates/unplanned/new"
_BILL = {"left_over": LeftoverAnswerEnum.UNPAID_UNTIL_PAID}
_KEEPS = {"left_over": LeftoverAnswerEnum.CARRIES_OVER}


def _page(client, name):
    """The amounts the page called *name* says."""
    answer = client.get(name.removeprefix("page"), headers={"HX-Request": "true"})
    if answer.status_code != 200:
        return f"answered {answer.status_code}"
    return figures_text(amounts_on(parsed(answer.get_data(as_text=True)))) or "no amount"


def _expected(tmp_path, client, **before):
    """What the module says every plan and the pages *before* become."""
    figures = {**read_figures(client.application, {"plan": plans.read}), **before}
    done, written = expect(tmp_path, _MODULE.read_text(encoding="utf-8"), figures)
    assert done.returncode == 0, done.stderr
    expected = json.loads(written.read_text(encoding="utf-8"))
    assert {**expected, **before, _THE_PAGE: ""} == {**figures, _THE_PAGE: ""}
    return expected


def _edit_form(item):
    """What the page that edits *item* is called."""
    return f"page/templates/{item.id}/edit"


def _both_say(tmp_path, client, *forms):
    """What the module says Budgets says, once the page itself says the same.

    *forms* are those that show the one-time average, which no file holds back here.
    """
    as_now = {form: _page(client, form) for form in forms}
    said = _expected(tmp_path, client, **as_now)
    assert {form: said[form] for form in forms} == as_now
    assert _page(client, _THE_PAGE) == said[_THE_PAGE]
    return said[_THE_PAGE]


def _bought(seed_user, name, planned, periods, *spent, **said):
    """*name*, planned at *planned*, with each of *spent* bought in the paychecks in turn."""
    item = a_budget(seed_user, name, planned, **said)
    for period, amount in zip(periods, spent, strict=False):
        came_round(item, period, amount)
    return item


@pytest.fixture(name="two_years")
def _two_years(seed_schedule_at_cadence):
    """Thirty paychecks before today's and room for a yearly item's next round and the next."""
    return seed_schedule_at_cadence(14, num_periods=60, periods_before=30)


def _charged_when_due(item, periods, day, amount):
    """*item*'s bill due on *day* paid, in the one of *periods* its bank is next open in."""
    while is_closed(day):
        day += timedelta(days=1)
    charged(item, max(
        (one for one in periods if one.start_date <= day), key=lambda one: one.start_date,
    ), amount)


class TestEachKindOfLine:
    """``seed_periods_today`` puts today in paycheck 4 of 10, so 0 to 3 have finished."""

    def test_to_look_at(self, auth_client, seed_user, seed_periods_today, tmp_path):
        """Each says what it comes to, what is planned and its chart, by its effect in a year.

        Unplanned: (0 + 102 + 0 + 0) / 4 = 25.50, 24.50 under.  Food: (150 + 90 + 130) / 3 =
        123.33, 23.33 over, and 12.00 more of its name, filed elsewhere.  Gift: 60.00, 20.00
        over, which the 100.00 did alone.  Water: 42.00 the only time, 12.00 over.  Phone: 90.00
        twice on 80.00, so 90.00 to use.
        """
        money, _ = set_aside(
            seed_user, left_over=LeftoverAnswerEnum.BACK_TO_CHECKING, amount="50.00",
        )
        bought_once(seed_user, seed_periods_today[1], "Tire", "90.00")
        bought_once(seed_user, seed_periods_today[1], "Food", "12.00", category="Rent")
        bought_once(
            seed_user, seed_periods_today[2], "Roof", "700.00", answer=OneTimeAnswerEnum.LEFT_OUT,
        )
        _bought(seed_user, "Food", "100.00", seed_periods_today, "150.00", "90.00", "130.00")
        _bought(seed_user, "Gift", "40.00", seed_periods_today, "40.00", "40.00", "100.00")
        _bought(seed_user, "Water", "30.00", seed_periods_today, "42.00")
        phone = a_budget(seed_user, "Phone", "80.00", **_BILL)
        for period in seed_periods_today[:2]:
            charged(phone, period, "90.00")

        assert _both_say(tmp_path, auth_client, _edit_form(money), _NEW_FORM) == amounts(
            "25.50, 50.00, 50.00, 0.00, 102.00, 0.00, 0.00, 0.00, 102.00, 0.00, 0.00",
            "123.33, 100.00, 100.00, 150.00, 90.00, 130.00, 150.00, 90.00, 130.00, 12.00",
            "60.00, 40.00, 40.00, 40.00, 40.00, 100.00, 40.00, 40.00, 100.00, 100.00",
            "42.00, 30.00, 12.00",
            "90.00, 80.00, 80.00, 90.00, 90.00, 90.00, 90.00, 90.00",
            "90.00, 90.00, 90.00, 80.00, 80.00",
        )

    def test_cancelled_and_the_rest(self, auth_client, seed_user, seed_periods_today, tmp_path):
        """Filters, cancelled twice; then by their effect in a year, and by name.

        Hers was closed twice at 40.00 of 60.00, which says no figure.  Power: 103.00 the only
        time, 3.00 over.  Soap is waited for.  Spending money: 20.00 with 30.00 carried on is
        50.00, and 80.00 with that 30.00 is 50.00 too.
        """
        filters = a_budget(seed_user, "Filters", "25.00")
        for period in seed_periods_today[:2]:
            cancelled(generate_row_of(filters, period))
        _bought(seed_user, "Hers", "60.00", seed_periods_today, "40.00", "40.00", **_KEEPS)
        charged(a_budget(seed_user, "Power", "100.00", **_BILL), seed_periods_today[0], "103.00")
        generate_row_of(a_budget(seed_user, "Soap", "5.00"), seed_periods_today[4])
        money = a_budget(seed_user, "Spending money", "50.00", **_KEEPS)
        came_round(money, seed_periods_today[0], "20.00", closed=False)
        second = generate_row_of(money, seed_periods_today[1])
        db.session.commit()
        press_carry_forward(seed_user, seed_periods_today[0], seed_periods_today[1])
        spend_on_payday(second, "80.00")
        press_carry_forward(seed_user, seed_periods_today[1], seed_periods_today[2])

        assert _both_say(tmp_path, auth_client) == amounts(
            "25.00", "60.00", "3.00, 103.00, 100.00", "5.00", "50.00, 50.00",
        )

    def test_none(self, auth_client, seed_user, seed_periods_today, tmp_path):
        """An owner who bought something once, and has no budget, is shown no amount."""
        bought_once(seed_user, seed_periods_today[1], "Tire", "90.00")

        assert _both_say(tmp_path, auth_client) == "no amount"


def test_what_comes_seldom_and_an_amount_to_come(auth_client, seed_user, two_years, tmp_path):
    """A yearly bill's price is a year old; a monthly one's amount is the one of its next day.

    Dues: 60.00 a year apart on 55.00, the second alone in the year: 5.00 over, once a year.
    Rent: 900.00 on 900.00, and 950.00 from its next day on: 50.00 under, 12 times a year.
    Nothing of it counts since that day is not here yet, so it has no figure.
    """
    today = two_years[30].start_date
    began = add_months(today, -13)
    dues = a_budget(seed_user, "Dues", "55.00", cadence=ANNUAL, starts_on=began, **_BILL)
    for day in (began, add_months(began, 12)):
        _charged_when_due(dues, two_years, day, "60.00")
    first = add_months(today, -2)
    rent = a_budget(seed_user, "Rent", "900.00", cadence=MONTHLY, starts_on=first, **_BILL)
    _charged_when_due(rent, two_years, first, "900.00")
    set_amount(rent, Decimal("950.00"), effective_on=add_months(today, 1))
    db.session.commit()

    assert _both_say(tmp_path, auth_client) == amounts(
        "60.00, 55.00, 5.00, 60.00, 60.00, 60.00, 60.00, 55.00, 55.00", "950.00",
    )


def test_what_did_not_come_in_the_last_year_says_its_last_time(
    auth_client, seed_user, two_years, tmp_path,
):
    """Gift, once a year: 120.00 on 90.00 over a year ago, and nothing bought yet this time."""
    gift = a_budget(
        seed_user, "Gift", "90.00", cadence=ANNUAL, starts_on=two_years[3].start_date, **_KEEPS,
    )
    came_round(gift, two_years[3], "120.00")
    generate_row_of(gift, two_years[29])
    db.session.commit()

    assert _both_say(tmp_path, auth_client) == amounts("120.00, 90.00, 30.00")


def test_what_comes_seldom_did_not_spend_what_it_kept(
    auth_client, seed_user, two_years, tmp_path,
):
    """Clothes, 300.00 every fifth paycheck: 80.00 and then 120.00 spent, the rest kept.

    100.00 on average, 200.00 under.  A third is still open.
    """
    clothes = a_budget(
        seed_user, "Clothes", "300.00", cadence=EVERY_N_PERIODS, interval_n=5,
        starts_on=two_years[10].start_date, **_KEEPS,
    )
    each = two_years[10:25:5]
    rows = [generate_row_of(clothes, period) for period in each]
    db.session.commit()
    for row, spent, (period, after) in zip(
        rows, ("80.00", "120.00"), pairwise(each), strict=False,
    ):
        spend_on_payday(row, spent)
        press_carry_forward(seed_user, period, after)

    assert _both_say(tmp_path, auth_client) == amounts(
        "100.00, 300.00, 300.00, 80.00, 120.00, 80.00, 120.00",
    )


def test_the_average_waits_for_the_banks_files(
    auth_client, seed_user, seed_schedule_at_cadence, tmp_path,
):
    """Ten paychecks of 70.00 and 90.00 in turn are 80.00; an eleventh of 190.00 is not in yet.

    The files reach 5 days past the tenth's end.  The version before counted the eleventh:
    (800 + 190) / 11 = 90.00.  Ten are enough to suggest 80.00 on 50.00: the gap is 30.00, and
    1.5 standard errors are 1.5 * 10.54 / 3.16 = 5.00.
    """
    periods = seed_schedule_at_cadence(14, num_periods=20, periods_before=11)
    money, _ = set_aside(
        seed_user, left_over=LeftoverAnswerEnum.BACK_TO_CHECKING, amount="50.00",
    )
    each = ["70.00", "90.00"] * 5
    for period, amount in zip(periods, [*each, "190.00"], strict=False):
        bought_once(seed_user, period, "Thing", amount)
    an_import(seed_user, declared=(
        periods[0].start_date, last_covered_day(periods[9]) + timedelta(days=5),
    ))
    db.session.commit()
    form = _edit_form(money)
    says = _page(auth_client, form)
    by_size = [*["90.00"] * 5, *["70.00"] * 5]
    assert says.count(now := amounts("80.00", *by_size)) == 1
    before = says.replace(now, amounts("90.00", "190.00", *by_size))

    expected = _expected(tmp_path, auth_client, **{form: before, _NEW_FORM: "answered 302"})

    assert (expected[form], expected[_NEW_FORM]) == (says, _page(auth_client, _NEW_FORM))
    assert expected[_THE_PAGE] == _page(auth_client, _THE_PAGE) == amounts(
        "80.00, 50.00", "50.00", *each, *each, "80.00, 80.00, 80.00, 50.00, 50.00",
    )
