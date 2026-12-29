"""What step#7082's module says a companion's pages and the grid's phone list become.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up items of the paycheck today
is in and the ones after it, and a made-up reading of the version before.
"""

import json
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.services.one_off import place_row_of
from app.services.one_time_answer import NOT_ASKED
from tests._cadences import ANNUAL, MONTHLY
from tests._card_items import cash_back_item_for
from tests._cards import add_card
from tests._events import bought, paid
from tests._test_helpers import (
    bare_expense_template,
    derived_span,
    generate_row_of,
    make_cadence_rule,
    one_off_row_of,
    row_to_place,
)
from tests.test_figures._expecting import MODULES, amounts, expect

_LEFT = MODULES / "a_companions_page_says_what_is_left.py"
_HERS, _COMING = "page/companion/as-7", "page/companion/coming-up/as-7"


@pytest.fixture(name="items")
def _items(seed_user, seed_periods_today):
    """Each item's row by its name, all hers to see but Old, Secret and Cash back.

    This paycheck: an Allowance of 25.00 comes in.  Gas of 50.00 is closed from 45.25 of
    purchases, Food of 100.00 is open with 37.50 bought, 12.00 of it on a card, Phone is a bill of
    60.00, Gifts of 80.00 is open with nothing bought, and Lunch of 22.00 was closed at one figure,
    20.00.  Secret is an open envelope of 30.00, and Cash back is what a card has given back.

    The next: Birthday is an open envelope of 75.50, Trip one of 50.00 with 60.00 bought, and
    Early a bill of 15.00 paid already.  Zoo is a yearly bill of 90.00 and Bus a monthly one of
    40.00.  Old is an open envelope of 40.00 in the first paycheck of the ten.
    """
    first, now, later = (seed_periods_today[at] for at in (0, 4, 5))
    settings, checking = seed_user["settings"], seed_user["account"]
    settings.default_grid_account_id, settings.grid_default_periods = checking.id, 2

    def item(name, period, *, category=None, kind=TxnTypeEnum.EXPENSE, **more):
        return one_off_row_of(
            period, name=name, amount="50.00", user_id=seed_user["user"].id,
            account_id=checking.id, scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(kind),
            category_id=category and seed_user["categories"][category].id,
            **{"is_envelope": True, "companion_visible": True, **more},
        )

    def repeats(name, cadence):
        definition = bare_expense_template(db.session, seed_user, name)
        definition.companion_visible = True
        make_cadence_rule(definition, cadence, starts_on=later.start_date)
        return generate_row_of(definition, later)

    items = {
        "Allowance": item(
            "Allowance", now, category="Salary", kind=TxnTypeEnum.INCOME, is_envelope=False),
        "Gas": item("Gas", now, category="Car Payment"),
        "Food": item("Food", now, category="Groceries"),
        "Phone": item("Phone", now, category="Rent", is_envelope=False),
        "Secret": item("Secret", now, category="Rent", companion_visible=False),
        "Gifts": item("Gifts", now), "Lunch": item("Lunch", now),
        "Birthday": item("Birthday", later), "Trip": item("Trip", later),
        "Early": item("Early", later, is_envelope=False),
        "Zoo": repeats("Zoo", ANNUAL), "Bus": repeats("Bus", MONTHLY),
        "Old": item("Old", first, companion_visible=False),
        "Cash back": place_row_of(
            cash_back_item_for(add_card(seed_user)), derived_span(now),
            row_to_place(terms=NOT_ASKED),
            scenario_id=seed_user["scenario"].id),
    }
    db.session.flush()
    for name in ("Gas", "Food", "Trip"):
        bought(items[name], Decimal("5.00"), now.start_date)
    paid(items["Gas"], on=now.start_date)
    for name in ("Lunch", "Early"):
        paid(items[name], on=now.start_date, amount=Decimal("20.00"))
    db.session.commit()
    return items


#: What each item's card says above its purchases, and a grid's phone list too.
_ALLOWANCE, _GAS, _PHONE = "25.00, 25.00", "45.25, 45.00", "60.00, 60.00"
_FOOD = "37.50, 100.00, 62.50, 12.00, 38.00, 100.00, 37.50, 62.00"
_SECRET, _GIFTS, _LUNCH = "30.00, 30.00", "80.00, 80.00", "20.00, 20.00"
#: What each list of purchases says asked for alone: the purchases, then what remains.
_LISTS = {
    "Gas": "45.25, 4.75", "Food": "37.50, 62.50", "Secret": "30.00", "Gifts": "80.00",
    "Lunch": "2.00", "Cash back": "-5.00", "Old": "40.00",
}
#: The grid as it opens before: Gifts in its table, the totals of this paycheck and the next, two
#: balances, then the phone's list, with the cash back between Secret and Gifts, and its foot.
_TABLE = amounts(
    "1000.00", _GIFTS, "80.00", "390.00, 280.00", "-365.00, -280.00", "635.00, 355.00")
#: The whole schedule: Old in its table, ten totals of the expenses, then ten of the net.
_WHOLE_TABLE = amounts(
    "1000.00", "40.00, 40.00, 40.00",
    "40.00", *["0.00"] * 3, "390.00, 280.00", *["0.00"] * 4,
    "-40.00", *["0.00"] * 3, "-365.00, -280.00", *["0.00"] * 4,
)


@pytest.fixture(name="ask")
def _ask(tmp_path):
    """Ask step#7082's module what a reading becomes: the finished process, and its file."""
    return lambda figures: expect(tmp_path, _LEFT.read_text(encoding="utf-8"), figures)


@pytest.fixture(name="before")
def _before(seed_user, seed_periods_today, items):
    """The reading of the version before: what the plans say, and every page this step redraws."""
    periods = seed_periods_today
    checking = seed_user["account"].id
    first, now, later = (periods[at].start_date for at in (0, 4, 5))
    plan = {name: f"plan/row-{row.id}" for name, row in items.items()}
    expenses, nets = {first: "40.00", now: "390.00", later: "280.00"}, {
        first: "-40.00", now: "-365.00", later: "-280.00"}
    this_paycheck = amounts(
        _ALLOWANCE, _GAS, _LISTS["Gas"], _FOOD, _LISTS["Food"], _PHONE, _GIFTS, _LISTS["Gifts"],
        _LUNCH, _LISTS["Lunch"])
    return {
        **{f"{plan[name]}/budgeted": amount for name, amount in (
            ("Allowance", "25.00"), ("Gas", "50.00"), ("Food", "100.00"), ("Phone", "60.00"),
            ("Secret", "30.00"), ("Gifts", "80.00"), ("Lunch", "22.00"), ("Birthday", "75.50"),
            ("Trip", "50.00"), ("Early", "15.00"), ("Zoo", "90.00"), ("Bus", "40.00"),
            ("Old", "40.00"), ("Cash back", "0.00"))},
        f"{plan['Gas']}/counts": "45.25", f"{plan['Lunch']}/counts": "20.00",
        f"{plan['Early']}/counts": "15.00",
        f"{plan['Food']}/spent": "37.50", f"{plan['Food']}/spent-on-cards": "12.00",
        f"{plan['Food']}/left": "62.50",
        f"{plan['Trip']}/spent": "60.00", f"{plan['Trip']}/spent-on-cards": "0.00",
        f"{plan['Trip']}/left": "-10.00",
        **{f"cell/{checking}/{day}/row-{items[name].id}/says": name for day, names in (
            (first, ["Old"]),
            (now, ["Allowance", "Gas", "Food", "Phone", "Secret", "Cash back", "Gifts", "Lunch"]),
        ) for name in names},
        **{f"paycheck/{checking}/{period.start_date}/{total}": of.get(period.start_date, "0.00")
           for total, of in (("expense", expenses), ("net", nets)) for period in periods},
        **{f"page/transactions/row-{items[name].id}/entries": said
           for name, said in _LISTS.items()},
        **{_her_page(period): "no amount" for period in periods},
        _HERS: this_paycheck, _her_page(periods[4]): this_paycheck,
        _her_page(periods[5]): amounts(
            "40.00, 40.00", "90.00, 90.00", "75.50, 76.00, 75.50", "15.00, 15.00",
            "60.00, 50.00, 10.00, 60.00, 50.00, 100.00, 10.00", "60.00, -10.00"),
        "page/grid": amounts(
            _TABLE, "25.00", _ALLOWANCE, "390.00", _GAS, _LISTS["Gas"], _FOOD, _LISTS["Food"],
            _PHONE, _SECRET, _LISTS["Secret"], "-5.00, -5.00, -5.00", _GIFTS, _LISTS["Gifts"],
            _LUNCH, _LISTS["Lunch"], "-365.00, 635.00"),
        f"page/grid/on-{checking}": amounts(
            _WHOLE_TABLE, "0.00", "40.00", "40.00, 40.00", _LISTS["Old"], "-40.00, 960.00"),
        "balance/1/x": "635.00",
    }


def _her_page(period):
    """The name of her page of *period*'s paycheck."""
    return f"page/companion/period/{period.start_date}/as-7"


def test_an_envelope_says_what_is_left_and_asks_before_it_is_closed(
    seed_user, seed_periods_today, before, ask,
):
    """Her two pages, "Coming up" and both grids; every other figure is as it was.

    **This paycheck.**  Allowance and Phone say what they did.  Gas, closed from its purchases,
    has the form, an empty box, above its 45.25, and no 4.75 under it.  Food says 62.50 left of
    100.00, in whole dollars 62 of 100, a bar 37.50 full and the form; under its 37.50 the question
    gives 62.50 back, and its answer posts the plan and what was spent.  Gifts has the form, and
    asks whether its whole 80.00 was spent.  Lunch, closed at one figure, has no form.

    **The next.**  Trip is 10.00 over 50.00, so its bar is full and its question names no money
    left.  "Coming up" lists what comes round less than monthly first: Birthday at 76 dollars,
    Trip, 10 over of 50, and Zoo; then Bus.  Early is paid, so it is not coming.

    **The grid's phone list** gains the form on Gas, Food, Secret and Gifts, below a table that
    says 80.00 three times too, and on neither Lunch nor the cash back.  The whole schedule's list
    is the first paycheck's, so Old's.
    """
    whole = f"page/grid/on-{seed_user['account'].id}"

    done, written = ask(before)

    assert done.returncode == 0, done.stderr
    said = json.loads(written.read_text(encoding="utf-8"))
    moved = {name: words for name, words in said.items() if before.get(name) != words}
    this_paycheck = amounts(
        _ALLOWANCE, _GAS, "0.00", "45.25",
        "62.50, 100.00, 62.00, 100.00, 37.50", "0.00", "37.50", "62.50, 100.00, 37.50",
        _PHONE, _GIFTS, "0.00", "80.00, 80.00", _LUNCH)
    assert set(before) <= set(said)
    assert moved == {
        _HERS: this_paycheck, _her_page(seed_periods_today[4]): this_paycheck,
        _her_page(seed_periods_today[5]): amounts(
            "40.00, 40.00", "90.00, 90.00", "75.50, 76.00", "0.00", "75.50, 75.50",
            "15.00, 15.00",
            "10.00, 50.00, 10.00, 50.00, 100.00", "0.00", "60.00", "50.00, 60.00"),
        _COMING: "76.00, 10.00, 50.00, 90.00, 40.00",
        "page/grid": amounts(
            _TABLE, "25.00", _ALLOWANCE, "390.00", _GAS, "0.00", _LISTS["Gas"],
            _FOOD, "0.00", _LISTS["Food"], _PHONE, _SECRET, "0.00", _LISTS["Secret"],
            "-5.00, -5.00, -5.00", _GIFTS, "0.00", _LISTS["Gifts"], _LUNCH, _LISTS["Lunch"],
            "-365.00, 635.00"),
        whole: amounts(
            _WHOLE_TABLE, "0.00", "40.00", "40.00, 40.00", "0.00", _LISTS["Old"],
            "-40.00, 960.00"),
    }


@pytest.mark.parametrize(("page", "says"), [
    ("61.00, 61.00", "does not say [Decimal('25.00'), Decimal('25')] after its first 0 amounts"),
    (amounts("1.00", _ALLOWANCE), "right after its first 0 amounts"),
    (amounts("no amount"), "does not say [Decimal('25.00'), Decimal('25')]"),
])
def test_a_page_of_hers_that_says_anything_else_ends_the_run(
    seed_periods_today, before, ask, page, says,
):
    """What the statement does not know of on her page is refused, never carried along."""
    done, written = ask({**before, _her_page(seed_periods_today[4]): page})

    assert done.returncode == 1, done.stderr
    assert says in done.stderr
    assert not written.exists()
