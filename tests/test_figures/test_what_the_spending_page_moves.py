"""What step#6232 says the Spending page and a purchase list become, worked by hand.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up records and a made-up
reading of the version before.
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.models.category import Category
from tests._cards import add_card
from tests._events import bought, paid, transferred
from tests._repo_root import REPO_ROOT
from tests._test_helpers import (
    create_savings_account,
    create_transfer,
    one_off_row_of,
    store_a_day_on_each_side,
)
from tests.test_figures._expecting import expect

_COUNTS = REPO_ROOT / "tests" / "figures" / "moves" / "spending_counts_recorded_money.py"
_JANUARY, _FEBRUARY = "spending/month-2026-01", "spending/month-2026-02"
_PAGE = "page/analytics/spending"
#: What a comparison says where there is nothing before the window to stand against.
_NO_COMPARISON = {"baseline": "None", "delta": "None", "pct": "None"}
#: The plans that take purchases.
_ENVELOPES = ("Returned", "Food", "More food", "Clothes")


@pytest.fixture(name="plans")
def _plans(db, seed_user, seed_periods):
    """What January and February 2026 hold, and each plan's row by its name.

    Held as the version before step#6232 held it, which stored a day on each side of a transfer.

    January, in the paycheck of the 2nd: Rent of 1,000.00, due and paid that day, and an open
    envelope in no category holding a 200.00 refund alone.

    February, in the paycheck of January 30 by its due dates:

    * Rent of 1,000.00, due the 1st and paid the 3rd, 2 days late;
    * Food, closed the 20th from 290.00 of purchases, and More food, open with 85.00;
    * a 25.00 lunch paid on the card the 10th, when it was due;
    * Clothes, open with 30.00 bought and brought back;
    * the car's 50.00, closed at $0.00;
    * 200.00 to savings, due the 15th and sent the 13th, 2 days early;
    * 40.00 paid to the card, and 9.00 savings paid itself, neither of them spending.
    """
    checking, categories = seed_user["account"], seed_user["categories"]
    card = add_card(seed_user)
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("500.00"))
    clothes = Category(user_id=seed_user["user"].id, group_name="Family", item_name="Clothes")
    db.session.add(clothes)
    db.session.flush()

    def plan(name, amount, due, *, category=None, account=checking):
        return one_off_row_of(
            seed_periods[0 if due.month == 1 else 2], name=name, amount=amount,
            user_id=seed_user["user"].id, account_id=account.id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=None if category is None else category.id,
            is_envelope=name in _ENVELOPES, due_date=due,
        )

    held = {
        "January's rent": plan(
            "Rent", "1000.00", date(2026, 1, 2), category=categories["Rent"]),
        "Returned": plan("Returned", "10.00", date(2026, 1, 2)),
        "Rent": plan("Rent", "1000.00", date(2026, 2, 1), category=categories["Rent"]),
        "Lunch": plan("Lunch", "25.00", date(2026, 2, 10), account=card,
                      category=categories["Groceries"]),
        "Car": plan("Car", "50.00", date(2026, 2, 10), category=categories["Car Payment"]),
        "Fee": plan("Fee", "9.00", date(2026, 2, 10), account=savings,
                    category=categories["Rent"]),
        **{name: plan(name, "300.00", date(2026, 2, 5), category=category)
           for name, category in (("Food", categories["Groceries"]),
                                  ("More food", categories["Groceries"]), ("Clothes", clothes))},
    }
    for name, amounts in (("Returned", ("-200.00",)), ("Food", ("150.00", "140.00")),
                          ("More food", ("85.00",)), ("Clothes", ("30.00", "-30.00"))):
        for amount in amounts:
            bought(held[name], Decimal(amount), held[name].due_date)
    paid(held["January's rent"], on=date(2026, 1, 2))
    paid(held["Rent"], on=date(2026, 2, 3))
    paid(held["Food"], on=date(2026, 2, 20))
    paid(held["Car"], on=date(2026, 2, 10), amount=Decimal("0.00"))
    paid(held["Fee"], on=date(2026, 2, 10))
    paid(held["Lunch"], on=date(2026, 2, 10))
    for account, amount in ((savings, "200.00"), (card, "40.00")):
        transferred(create_transfer(
            seed_user, checking, account, seed_periods[2], amount=Decimal(amount),
            due_date=date(2026, 2, 15),
        ), on=date(2026, 2, 13))
    db.session.commit()
    store_a_day_on_each_side(db.session)
    return held


def _under(name, figures):
    """The *figures* of one part, under its *name*."""
    return {f"{name}/{part}": value for part, value in figures.items()}


def _chart(window, *backs):
    """What a report says of its chart: each window's name and total, the shown one first."""
    return {
        figure: value for back, (name, total) in enumerate(backs) for figure, value in (
            (f"{window}/series/{back}-back", total), (f"{window}/series/{back}-back/window", name))
    }


def _before(account):
    """What the version before said: closed plans alone, a line for the car's $0.00 included.

    Of the figures worked out again it holds a few, each of which must go or be put right.
    """
    return {
        f"{_JANUARY}/scope/account_id": str(account.id),
        f"{_JANUARY}/scope/settled_only": "True",
        **_under(f"{_JANUARY}/hero", {"spent_total": "1000.00", "moved_total": "1000.00"}),
        **_chart(_JANUARY, ("month-2026-01", "1000.00"), ("month-2025-12", "0.00"),
                 ("month-2025-11", "None")),
        f"{_JANUARY}/surprises/net": "0.00",
        f"{_FEBRUARY}/scope/account_id": str(account.id),
        f"{_FEBRUARY}/scope/settled_only": "True",
        **_under(f"{_FEBRUARY}/hero/payment_timing", {
            "total_bills_paid": "4", "paid_on_time": "2", "paid_late": "2",
            "avg_days_before_due": "-3.75"}),
        **_under(f"{_FEBRUARY}/breakdown/group-Auto", {"amount": "0.00", "is_new": "True"}),
        **_under(f"{_FEBRUARY}/changes/category-999", {"current": "0.00", "is_new": "True"}),
        **_chart(_FEBRUARY, ("month-2026-02", "1515.00"), ("month-2026-01", "1000.00"),
                 ("month-2025-12", "0.00")),
        f"{_FEBRUARY}/surprises/row-7/delta": "-50.00",
        f"{_FEBRUARY}/surprises/net": "-50.00",
        f"{_PAGE}/month-2026-01": "1000.00, 1000.00",
        f"{_PAGE}/month-2026-02": "1515.00, 515.00, 1000.00, -50.00, -50.00, 50.00, 0.00",
        f"{_PAGE}/opens-on": "month-2026-01", _PAGE: "1000.00, 1000.00",
        "balance/1/x": "610.00",
    }


def _row(amount, share, delta, is_new):
    """What the breakdown says of one group, or of one category beside its name."""
    return {"amount": amount, "share": share, "delta": delta, "is_new": str(is_new)}


def _change(names, current, prior, delta, is_new):
    """What the changes say of one category."""
    group, item = names
    return {"group_name": group, "item_name": item, "current": current, "prior": prior,
            "delta": delta, "is_new": str(is_new)}


def _asked(db, tmp_path, figures):
    """Ask step#6232's module what *figures* become."""
    done, written = expect(db, tmp_path, _COUNTS.read_text(encoding="utf-8"), figures)
    assert done.returncode == 0, done.stderr
    return json.loads(written.read_text(encoding="utf-8"))


def _category(name):
    """The id of the category called *name*."""
    return Category.query.filter_by(item_name=name).one().id


@pytest.mark.usefixtures("plans")
def test_january_spent_less_than_nothing_in_one_category(db, seed_user, tmp_path):
    """1,000.00 - 200.00 = 800.00 spent and 1,200.00 moved, against a December of nothing.

    Shares are of what moved: 1,000 / 1,200 and -200 / 1,200.  Nothing is a percent of $0.00.
    """
    said = _asked(db, tmp_path, _before(seed_user["account"]))

    rent = f"category-{_category('Rent')}"
    all_rent = _row("1000.00", "0.8333333333333333333333333333", "1000.00", True)
    returned = _row("-200.00", "-0.1666666666666666666666666667", "-200.00", True)
    nothing = {"baseline": "0.00", "delta": "800.00", "pct": "None"}
    assert _part(said, _JANUARY) == {
        "scope/account_id": str(seed_user["account"].id),
        "hero/spent_total": "800.00", "hero/moved_total": "1200.00",
        **_under("hero/vs_prior", nothing), **_under("hero/vs_average", nothing),
        **_under("hero/payment_timing", {
            "total_bills_paid": "1", "paid_on_time": "1", "paid_late": "0",
            "avg_days_before_due": "0.00"}),
        "series/0-back": "800.00", "series/0-back/window": "month-2026-01",
        "series/1-back": "0.00", "series/1-back/window": "month-2025-12",
        "series/2-back": "None", "series/2-back/window": "month-2025-11",
        **_under("breakdown/group-Home", all_rent),
        **_under(f"breakdown/{rent}", {"item_name": "Rent", **all_rent}),
        **_under("breakdown/group-Uncategorized", returned),
        **_under("breakdown/category-0", {"item_name": "Uncategorized", **returned}),
        **_under(f"changes/{rent}", _change(
            ("Home", "Rent"), "1000.00", "0.00", "1000.00", True)),
        **_under("changes/category-0", _change(
            ("Uncategorized", "Uncategorized"), "-200.00", "0.00", "-200.00", True)),
        "surprises/net": "0.00",
    }
    # Spent and moved; twice 800.00 more than 0.00; 0.0 days; the chart's two months and its
    # average; each group's bar, change and amount; then each change, its bar half as long.
    assert said[f"{_PAGE}/month-2026-01"] == ", ".join((
        "800.00, 1200.00", "800.00, 0.00, 800.00, 0.00", "0.00", "0.00, 800.00, 0.00",
        "100.00, 1000.00, 1000.00", "0.00, -200.00, -200.00",
        "50.00, 1000.00, 1000.00", "10.00, -200.00, -200.00",
    ))
    # It is the month the page opens on.
    assert said[_PAGE] == said[f"{_PAGE}/month-2026-01"]


@pytest.mark.usefixtures("plans")
def test_february_counts_the_open_envelopes_and_lists_no_car(db, seed_user, tmp_path):
    """1,000.00 + (290.00 + 85.00 + 25.00) + 0.00 + 200.00 = 1,600.00 spent.

    Against January's 800.00 it is 800.00 more, 100%; against (800 + 0) / 2 = 400.00, 1,200.00
    more, 300%.  Rent was 2 days late, the lunch on the day, the transfer 2 early: 0.00.
    """
    said = _asked(db, tmp_path, _before(seed_user["account"]))

    rent, food, clothes = (f"category-{_category(name)}"
                           for name in ("Rent", "Groceries", "Clothes"))
    all_rent = _row("1000.00", "0.625", "0.00", False)
    all_food = _row("400.00", "0.25", "400.00", True)
    elsewhere = _row("200.00", "0.125", "400.00", False)
    assert _part(said, _FEBRUARY) == {
        "scope/account_id": str(seed_user["account"].id),
        "hero/spent_total": "1600.00", "hero/moved_total": "1600.00",
        **_under("hero/vs_prior", {"baseline": "800.00", "delta": "800.00", "pct": "100.00"}),
        **_under("hero/vs_average", {"baseline": "400.00", "delta": "1200.00", "pct": "300.00"}),
        **_under("hero/payment_timing", {
            "total_bills_paid": "3", "paid_on_time": "2", "paid_late": "1",
            "avg_days_before_due": "0.00"}),
        "series/0-back": "1600.00", "series/0-back/window": "month-2026-02",
        "series/1-back": "800.00", "series/1-back/window": "month-2026-01",
        "series/2-back": "0.00", "series/2-back/window": "month-2025-12",
        **_under("breakdown/group-Home", all_rent),
        **_under(f"breakdown/{rent}", {"item_name": "Rent", **all_rent}),
        **_under("breakdown/group-Family", all_food),
        **_under(f"breakdown/{food}", {"item_name": "Groceries", **all_food}),
        **_under(f"breakdown/{clothes}", {
            "item_name": "Clothes", **_row("0.00", "0.00", "0.00", True)}),
        **_under("breakdown/group-Uncategorized", elsewhere),
        **_under("breakdown/category-0", {"item_name": "Uncategorized", **elsewhere}),
        **_under(f"changes/{rent}", _change(
            ("Home", "Rent"), "1000.00", "1000.00", "0.00", False)),
        **_under(f"changes/{food}", _change(
            ("Family", "Groceries"), "400.00", "0.00", "400.00", True)),
        **_under(f"changes/{clothes}", _change(
            ("Family", "Clothes"), "0.00", "0.00", "0.00", True)),
        **_under("changes/category-0", _change(
            ("Uncategorized", "Uncategorized"), "200.00", "-200.00", "400.00", False)),
        "surprises/row-7/delta": "-50.00", "surprises/net": "-50.00",
    }
    # Family holds two categories, so each is said under it.  A change of nothing draws no bar.
    # The surprises end the page as they did.
    assert said[f"{_PAGE}/month-2026-02"] == ", ".join((
        "1600.00", "800.00, 800.00, 1200.00, 400.00", "0.00", "0.00, 800.00, 1600.00, 400.00",
        "100.00, 0.00, 1000.00", "40.00, 400.00, 400.00",
        "40.00, 400.00, 400.00", "0.00, 0.00, 0.00", "20.00, 400.00, 200.00",
        "50.00, 400.00, 400.00", "50.00, 400.00, 200.00", "0.00, 1000.00", "0.00, 0.00",
        "-50.00, -50.00, 50.00, 0.00",
    ))
    assert said["balance/1/x"] == "610.00"


@pytest.mark.usefixtures("plans")
def test_a_paycheck_holds_the_plans_filed_in_it(db, seed_user, tmp_path):
    """January 30's holds all of February's, and stands against no paycheck before it.

    January 16's holds nothing, and says so: no category, and no bill to time.
    """
    paycheck, empty = "spending/paycheck-2026-01-30", "spending/paycheck-2026-01-16"
    account = {"scope/account_id": str(seed_user["account"].id), "surprises/net": "0.00"}
    said = _asked(db, tmp_path, {
        **_under(paycheck, account), **_under(empty, account),
        **_chart(paycheck, ("paycheck-2026-01-30", "1515.00"), ("None", "None")),
        **_chart(empty, ("paycheck-2026-01-16", "0.00"), ("None", "None")),
    })

    january_30 = _part(said, paycheck)
    assert january_30["series/0-back"] == january_30["hero/spent_total"] == "1600.00"
    assert january_30["series/1-back"] == "None"
    assert _part(january_30, "hero/vs_prior") == _NO_COMPARISON
    assert _part(january_30, "hero/vs_average") == _NO_COMPARISON
    assert january_30["breakdown/group-Home/is_new"] == "True"
    assert _part(said, empty) == {
        **account, "hero/spent_total": "0.00", "hero/moved_total": "0.00",
        **_under("hero/vs_prior", _NO_COMPARISON), **_under("hero/vs_average", _NO_COMPARISON),
        "series/0-back": "0.00", "series/0-back/window": "paycheck-2026-01-16",
        "series/1-back": "None", "series/1-back/window": "None",
    }


def test_remaining_takes_off_a_payment(db, tmp_path, plans):
    """A 25.00 lunch paid whole has nothing left; Food, closed from purchases, says what it did.

    What a list says after Remaining stays, and a list that is not there is not made up.
    """
    def entries(name):
        return f"page/transactions/row-{plans[name].id}/entries"

    kept = {
        f"plan/row-{plans['Lunch'].id}/budgeted": "25.00",
        entries("Food"): "150.00, 140.00, 10.00",
    }
    assert _asked(db, tmp_path, {**kept, entries("Lunch"): "25.00, 0.50"}) == {
        **kept, entries("Lunch"): "0.00, 0.50",
    }


def test_remaining_on_a_companions_page_takes_off_a_payment(db, seed_user, seed_periods, tmp_path):
    """A 60.00 envelope closed on one payment of 41.60 has 18.40 left, on its paycheck's page.

    The page says 41.60 paid, 42.00 in whole dollars, then Remaining, which was the 60.00.  The
    60.00 of another item on it stays, and so does the page of the paycheck after, and one of the
    same paycheck by a companion who may not see it.
    """
    gifts = one_off_row_of(
        seed_periods[0], name="Gifts", amount="60.00", user_id=seed_user["user"].id,
        account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE), category_id=None,
        is_envelope=True, due_date=date(2026, 1, 5),
    )
    paid(gifts, on=date(2026, 1, 5), amount=Decimal("41.60"))
    db.session.commit()
    page = "page/companion/period/2026-01-02"
    kept = {
        f"plan/row-{gifts.id}/budgeted": "60.00", f"{page}/as-8": "60.00, 60.00, 5.00",
        "page/companion/period/2026-01-16/as-7": "41.60, 42.00, 60.00",
    }

    assert _asked(db, tmp_path, {**kept, f"{page}/as-7": "60.00, 41.60, 42.00, 60.00, 60.00"}) == {
        **kept, f"{page}/as-7": "60.00, 41.60, 42.00, 18.40, 60.00",
    }


def _part(figures, name):
    """The figures under *name*, by the rest of their names."""
    return {
        figure.removeprefix(f"{name}/"): value for figure, value in figures.items()
        if figure.startswith(f"{name}/")
    }
