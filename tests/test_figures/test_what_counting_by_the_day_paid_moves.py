"""What step#6537's module says a reading becomes once money counts by the day it was paid.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up items and a made-up reading
of the version before, on Wednesday, February 4, 2026.  Paychecks come every other Friday from
January 2, so today is in the one of January 30.  Checking's grid is the one he opens, two
paychecks wide.
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from tests._cards import add_savings
from tests._empty import EMPTY_DICT
from tests._events import bought, paid, payment_of, shown, transferred
from tests._held_clock import held_at
from tests._salary_profiles import day_job_profile
from tests._test_helpers import (
    create_transfer,
    generate_row_of,
    one_off_row_of,
    set_default_grid_account,
)
from tests.test_figures._expecting import MODULES, amounts, expect

_SAYS = MODULES / "what_was_paid_stays_in_its_paycheck.py"
_BEFORE, _NOW, _NEXT = "2026-01-16", "2026-01-30", "2026-02-13"
_NONE, _TWO, _SEVEN = "0.00", "0.00, 0.00", ", ".join(["0.00"] * 7)
_NOTHING = (_NONE,) * 4
#: Every item here is of one category; what its row says of itself follows.
_FILED = "Family: Groceries / "


@pytest.fixture(name="held", autouse=True)
def _held():
    """The day the reading is of, for the items made and for the module."""
    with held_at(date(2026, 2, 4)):
        yield


@pytest.fixture(name="owner")
def _owner(seed_user, seed_periods):
    """The owner, whose grid opens on checking, two paychecks wide, and their paychecks."""
    settings = set_default_grid_account(db.session, seed_user["user"].id, seed_user["account"].id)
    settings.grid_default_periods = 2
    return {**seed_user, "paychecks": {str(each.start_date): each for each in seed_periods}}


def _item(owner, payday, name, amount, **more):
    """An open item of *owner*'s planned in the paycheck of *payday*: a bill, or what *more*
    says it is."""
    kind = TxnTypeEnum.INCOME if more.pop("is_income", False) else TxnTypeEnum.EXPENSE
    return one_off_row_of(
        owner["paychecks"][payday], name=name, amount=Decimal(amount), user_id=owner["user"].id,
        account_id=owner["account"].id, scenario_id=owner["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(kind),
        category_id=owner["categories"]["Groceries"].id, **more,
    )


def _buy(envelope, *purchases):
    """Record *purchases* of *envelope*: what each came to, and the day."""
    for amount, day in purchases:
        bought(envelope, Decimal(amount), day)


def _reading(owner, account, totals, **figures):
    """What every reading has, of an *account* whose paychecks come to *totals*.

    *totals* are the income, the expenses, the net and the money that moved in another paycheck, by
    payday; one left out is nothing.  *figures* are any others, by name.
    """
    return {
        "sheet/2026-02-04/assets/total": _NONE, "page/savings": _NONE,
        **{f"income/paycheck-{payday}/called": "a paycheck" for payday in owner["paychecks"]},
        **_totals(account, {payday: _NOTHING for payday in owner["paychecks"]} | totals),
        **figures,
    }


def _totals(account, totals):
    """The four *totals* of each of *account*'s paychecks named."""
    return {
        f"paycheck/{account.id}/{payday}/{total}": amount
        for payday, four in totals.items()
        for total, amount in zip(("income", "expense", "net", "period_timing"), four, strict=True)
    }


def _cell(account, payday, plan, says, shows):
    """What one cell of *account*'s grid says, or ``None`` three times where it is gone."""
    at, name = f"cell/{account.id}/{payday}/{plan}", says and says.partition(":")[0]
    return {f"{at}/says": says, f"{at}/shows": shows, f"{at}/filed": says and _FILED + name}


def _gone(account, payday, plan):
    """What is left of a cell nothing counts in any more."""
    return _cell(account, payday, plan, None, None)


def _said(tmp_path, figures):
    """What the module makes of *figures*: each one that is not as it was, ``None`` if it went."""
    db.session.commit()
    done, written = expect(tmp_path, _SAYS.read_text(encoding="utf-8"), figures)

    assert done.returncode == 0, done.stderr
    became = json.loads(written.read_text(encoding="utf-8"))
    return {
        name: became.get(name) for name in figures.keys() | became.keys()
        if became.get(name) != figures.get(name)
    }


def _changed(was, now):
    """Return those figures of *now* that are not as they were in *was*."""
    return {name: value for name, value in now.items() if was.get(name) != value}


def _groceries(owner):
    """An envelope of 400.00 this paycheck: 60.00 bought the day before payday, 40.00 since."""
    groceries = _item(owner, _NOW, "Groceries", "400.00", is_envelope=True, companion_visible=True)
    _buy(groceries, ("60.00", date(2026, 1, 29)), ("40.00", date(2026, 2, 2)))
    return f"row-{groceries.id}"


def _grid_before(owner):
    """The name of the envelope, and the reading of the grid's pages that list it.

    100.00 of 400.00 is spent, a quarter.  60.00 left checking before this payday, so the line of
    money that moved in another paycheck has it under both.
    """
    account, plan = owner["account"], _groceries(owner)
    cell = "100.00, 400.00, 300.00, 100.00, 400.00, 300.00, 100.00, 400.00, 25.00"
    of_the_list = amounts(_NONE, "400.00", "100.00, 400.00, 300.00, 100.00, 400.00")
    of_the_plan = amounts(
        _NONE, "400.00", "-400.00", "60.00", "400.00",  # this paycheck's, then the envelope's line
        _NONE, _NONE, _NONE, _NONE,
    )
    return plan, _reading(owner, account, {
        _BEFORE: (_NONE, _NONE, _NONE, "-60.00"), _NOW: (_NONE, "400.00", "-400.00", "60.00"),
    }, **_cell(
        account, _NOW, plan, "Groceries: $100.00 / $400.00 -- $300.00 remaining -- 2 entries",
        "$100 / $400",
    ), **{
        f"page/transactions/{plan}/cell": cell,
        "page/grid": amounts(
            _TWO, cell, "400.00, 0.00", "-400.00, 0.00", "60.00, 0.00",
            of_the_list, "-400.00", "60.00", of_the_plan,
        ),
        f"page/grid/on-{account.id}": amounts(
            _NONE, _TWO, _SEVEN, cell, _TWO, "400.00", _SEVEN, _TWO, "-400.00", _SEVEN,
            _NONE, "-60.00", "60.00", _SEVEN,
            _NONE, _NONE, _NONE,  # the phone's list of January 2's, which has nothing
            of_the_plan,
        ),
    })


def test_a_purchase_made_before_payday_leaves_its_envelopes_paycheck(owner, tmp_path):
    """60.00 is paid in the paycheck before, and 40.00 of the 340.00 left here is spent: 11.76%.

    Both paychecks now have what left checking in them, so no money moved in another.
    """
    plan, reading = _grid_before(owner)
    account = owner["account"]
    own = "40.00, 340.00, 300.00, 40.00, 340.00, 300.00, 40.00, 340.00, 11.76"
    of_the_plan = amounts(_NONE, "340.00", "-340.00", "340.00", _NONE, _NONE, _NONE)

    assert _said(tmp_path, reading) == {
        f"paycheck/{account.id}/{_BEFORE}/expense": "60.00",
        f"paycheck/{account.id}/{_BEFORE}/net": "-60.00",
        f"paycheck/{account.id}/{_BEFORE}/period_timing": _NONE,
        f"paycheck/{account.id}/{_NOW}/expense": "340.00",
        f"paycheck/{account.id}/{_NOW}/net": "-340.00",
        f"paycheck/{account.id}/{_NOW}/period_timing": _NONE,
        **_cell(account, _BEFORE, plan, "Groceries: $60.00 -- Paid -- due 1/30", "$60 ✓"),
        f"cell/{account.id}/{_NOW}/{plan}/says":
            "Groceries: $40.00 / $340.00 -- $300.00 remaining -- 1 entry",
        f"cell/{account.id}/{_NOW}/{plan}/shows": "$40 / $340",
        f"page/transactions/{plan}/cell": own,
        "page/grid": amounts(
            _TWO, own, "340.00, 0.00", "-340.00, 0.00",
            _NONE, "340.00", "40.00, 340.00, 300.00, 40.00, 340.00", "-340.00", of_the_plan,
        ),
        f"page/grid/on-{account.id}": amounts(
            _NONE, _TWO, _SEVEN, "60.00, 60.00, 60.00", own,
            _NONE, "60.00, 340.00", _SEVEN, _NONE, "-60.00, -340.00", _SEVEN,
            _NONE, _NONE, _NONE, of_the_plan,
        ),
    }


def test_a_companion_sees_each_part_in_its_own_paycheck(owner, tmp_path):
    """Groceries' 60.00 goes to the paycheck before, and 20.00 of next paycheck's Gas comes here.

    Each page lists all an envelope's purchases, those of two paychecks under what was spent in
    each (ruling#8058).  What is left of the whole plan is said only where that waits: 300.00 of
    400.00 here, and 60.00 of 80.00 in the next.
    """
    account, plan = owner["account"], _groceries(owner)
    gas = _item(owner, _NEXT, "Gas", "80.00", is_envelope=True, companion_visible=True)
    _buy(gas, ("20.00", date(2026, 2, 3)))
    listed, left = "0.00, 60.00, 40.00", "300.00, 400.00, 100.00"
    headed = "0.00, 60.00, 60.00, 40.00, 40.00"
    gas_listed, gas_left = "0.00, 20.00", "60.00, 80.00, 20.00"
    here = amounts("300.00, 400.00, 300.00, 400.00, 25.00", listed, left)
    here_now = amounts(
        "20.00, 20.00", gas_listed, "300.00, 340.00, 300.00, 340.00, 11.76", headed, left,
    )
    pages = {f"page/companion/period/{payday}/as-2" for payday in owner["paychecks"]}
    reading = _reading(
        owner, account, {},
        **_cell(account, _NOW, plan, "Groceries: $100.00 / $400.00 -- $300.00 remaining -- "
                "2 entries", "$100 / $400"),
        **_cell(account, _NEXT, f"row-{gas.id}", "Gas: $20.00 / $80.00 -- $60.00 remaining -- "
                "1 entry", "$20 / $80"),
        **{page: "no amount" for page in pages} | {
            "page/companion/as-2": here, f"page/companion/period/{_NOW}/as-2": here,
            f"page/companion/period/{_NEXT}/as-2": amounts(
                "60.00, 80.00, 60.00, 80.00, 25.00", gas_listed, gas_left,
            ),
            "page/companion/coming-up/as-2": "60.00, 80.00",
        },
    )

    became = _said(tmp_path, reading)
    assert {page: said for page, said in became.items() if page.startswith("page/")} == {
        "page/companion/as-2": here_now,
        f"page/companion/period/{_BEFORE}/as-2": amounts("60.00, 60.00", headed),
        f"page/companion/period/{_NOW}/as-2": here_now,
        f"page/companion/period/{_NEXT}/as-2": amounts("60.00, 60.00", gas_listed, gas_left),
        "page/companion/coming-up/as-2": "60.00",
    }


def test_an_envelopes_own_page_heads_what_each_paycheck_bought(owner, tmp_path):
    """Groceries' 100.00 was over 15.00, 25.00 and 60.00, the newest first: now 40.00 is over the
    first two, and 60.00 over its own.  Gas, bought from in this paycheck alone, is as it was."""
    groceries = _item(owner, _NOW, "Groceries", "400.00", is_envelope=True)
    _buy(groceries, ("25.00", date(2026, 1, 30)), ("60.00", date(2026, 1, 29)),
         ("15.00", date(2026, 2, 2)))
    gas = _item(owner, _NOW, "Gas", "80.00", is_envelope=True)
    _buy(gas, ("20.00", date(2026, 1, 30)), ("5.00", date(2026, 2, 3)))
    its, other = (f"page/transactions/row-{each.id}" for each in (groceries, gas))
    reading = _reading(owner, owner["account"], {}, **{
        f"{its}/entries": "100.00, 15.00, 25.00, 60.00",
        f"{its}/full-edit": "300.00, 400.00, 25.00, 0.00, 100.00, 15.00, 25.00, 60.00, 400.00",
        f"{other}/entries": "25.00, 5.00, 20.00",
    })

    became = _said(tmp_path, reading)
    assert {page: said for page, said in became.items() if page.startswith("page/")} == {
        f"{its}/entries": "40.00, 15.00, 25.00, 60.00, 60.00",
        f"{its}/full-edit":
            "300.00, 400.00, 25.00, 0.00, 40.00, 15.00, 25.00, 60.00, 60.00, 400.00",
    }


def _bill_before(owner):
    """The name of a 50.00 bill due January 30, paid two days before and posted on February 2,
    and the reading of each page that counts it: three days late, by the bank's day."""
    account = owner["account"]
    water = _item(owner, _NOW, "Water", "50.00")
    paid(water, on=date(2026, 1, 28))
    shown(payment_of(water), Decimal("-50.00"), date(2026, 2, 2))
    chart, hero = f"category-Expense-{water.category_id}", "spending/month-2026-01/hero"
    statements = "page/analytics/income-statement"
    return f"row-{water.id}", chart, _reading(owner, account, {
        _BEFORE: _NOTHING, _NOW: (_NONE, "50.00", "-50.00", _NONE),
    }, **_cell(account, _NOW, f"row-{water.id}", "Water: $50.00 -- Paid", "$50 ✓"), **{
        f"line/linked-Asset-{account.id}/2026-02-02/{_NOW}": "-50.00, -7.00",
        f"line/{chart}/2026-02-02/{_NOW}": "50.00",
        **_income(_BEFORE, _NONE), **_income(_NOW, "50.00"),
        **{name: value for window in (f"paycheck-{_NOW}", "month-2026-02") for name, value in {
            f"income/{window}/expense/{chart}": "50.00",
            f"income/{window}/expense/{chart}/called": "Family: Groceries",
        }.items()},
        f"{statements}/opens-on": f"paycheck-{_NOW}",
        statements: "-50.00, 0.00, 50.00, 0.00, 50.00, 50.00",
        f"{statements}/paycheck-{_BEFORE}": "no amount",
        f"{statements}/paycheck-{_NOW}": "-50.00, 0.00, 50.00, 0.00, 50.00, 50.00",
        f"spending/paycheck-{_NOW}/hero/spent_total": "50.00",
        f"{hero}/spent_total": "50.00",
        **{f"{hero}/vs_{against}/{figure}": "None" for against in ("prior", "average")
           for figure in ("delta", "baseline")},
        **_timing(hero, "-3.00", late="1", on_time="0"),
        f"{hero}/payment_timing/total_bills_paid": "1",
        "page/analytics/spending/opens-on": "month-2026-01",
        "page/analytics/spending": "50.00, 3.00, 50.00",
        "page/analytics/spending/month-2026-01": "50.00, 3.00, 50.00",
    })


def _income(payday, spent):
    """The totals of the income statement of *payday*'s paycheck, with no income and *spent*."""
    at, net = f"income/paycheck-{payday}", spent if spent == _NONE else f"-{spent}"
    return {
        f"{at}/net_income": net, f"{at}/comprehensive_income": net, f"{at}/income/total": _NONE,
        f"{at}/expense/total": spent,
    }


def _timing(hero, days, *, late, on_time):
    """How many *days* before they were due the bills were paid, and how many *late* and not."""
    return {
        f"{hero}/payment_timing/avg_days_before_due": days,
        f"{hero}/payment_timing/paid_late": late, f"{hero}/payment_timing/paid_on_time": on_time,
    }


def test_a_bill_paid_before_payday_leaves_the_paycheck_it_was_planned_in(owner, tmp_path):
    """Water's 50.00 goes to the paycheck before, in the books too, and was two days early.

    The ledger keeps the day its bank posted it, so February's statement is as it was, and the
    7.00 posted that day too stays where it is.
    """
    plan, chart, reading = _bill_before(owner)
    account, statements = owner["account"], "page/analytics/income-statement"
    linked, hero = f"line/linked-Asset-{account.id}/2026-02-02", "spending/month-2026-01/hero"

    assert _said(tmp_path, reading) == _changed(reading, {
        **_totals(account, {
            _BEFORE: (_NONE, "50.00", "-50.00", "50.00"), _NOW: (_NONE, _NONE, _NONE, "-50.00"),
        }),
        **_gone(account, _NOW, plan),
        **_cell(account, _BEFORE, plan, "Water: $50.00 -- Paid -- due 1/30", "$50 ✓"),
        f"{linked}/{_NOW}": "-7.00", f"{linked}/{_BEFORE}": "-50.00",
        f"line/{chart}/2026-02-02/{_NOW}": None, f"line/{chart}/2026-02-02/{_BEFORE}": "50.00",
        **_income(_BEFORE, "50.00"), **_income(_NOW, _NONE),
        f"income/paycheck-{_NOW}/expense/{chart}": None,
        f"income/paycheck-{_NOW}/expense/{chart}/called": None,
        f"income/paycheck-{_BEFORE}/expense/{chart}": "50.00",
        f"income/paycheck-{_BEFORE}/expense/{chart}/called": "Family: Groceries",
        statements: "no amount", f"{statements}/paycheck-{_NOW}": "no amount",
        f"{statements}/paycheck-{_BEFORE}": "-50.00, 0.00, 50.00, 0.00, 50.00, 50.00",
        f"spending/paycheck-{_NOW}/hero/spent_total": None,
        **_timing(hero, "2.00", late="0", on_time="1"),
        "page/analytics/spending": "50.00, 2.00, 50.00",
        "page/analytics/spending/month-2026-01": "50.00, 2.00, 50.00",
    })


def test_a_transfer_paid_early_goes_on_both_its_accounts(owner, tmp_path):
    """75.00 planned next paycheck and sent yesterday is in this one, on checking and on savings.

    Three paychecks have begun and 30.00 had left checking in them, 21.67 a month at 26 a year;
    with the 75.00 it is 105.00, 75.83 a month.
    """
    account, savings = owner["account"], add_savings(owner)
    paid(_item(owner, _NOW, "Rent", "30.00"), on=date(2026, 1, 30))
    sent = create_transfer(
        owner, account, savings, owner["paychecks"][_NEXT], Decimal("75.00"),
    )
    transferred(sent, on=date(2026, 2, 3))
    sides = [(
        each, f"transfer-{sent.id}-on-{each.id}", f"{words}: $75.00 -- Paid", four, still,
    ) for each, words, four, still in (
        (account, "Transfer to Savings", (_NONE, "75.00", "-75.00", _NONE),
         (_NONE, "30.00", "-30.00", _NONE)),
        (savings, "Transfer from Checking", ("75.00", _NONE, "75.00", _NONE), _NOTHING),
    )]
    reading = {
        name: value for each, plan, says, four, still in sides for name, value in _reading(
            owner, each, {_NOW: still, _NEXT: four}, **_cell(each, _NEXT, plan, says, "$75 ✓"),
        ).items()
    } | {"page/savings": "500.00, 22.00, 22.00"}

    assert _said(tmp_path, reading) == _changed(reading, {
        **{name: value for each, plan, says, *_ in sides for name, value in {
            **_gone(each, _NEXT, plan),
            **_cell(each, _NOW, plan, f"{says} -- due 2/13", "$75 ✓"),
        }.items()},
        **_totals(account, {
            _NOW: (_NONE, "105.00", "-105.00", "75.00"), _NEXT: (_NONE, _NONE, _NONE, "-75.00"),
        }),
        **_totals(savings, {
            _NOW: ("75.00", _NONE, "75.00", "-75.00"), _NEXT: (_NONE, _NONE, _NONE, "75.00"),
        }),
        "page/savings": "500.00, 22.00, 76.00",
    })


def test_pay_stays_in_the_paycheck_it_is_for(owner, tmp_path):
    """Pay that landed the day before payday stays, and a 20.00 refund of that day does not."""
    account = owner["account"]
    pay = generate_row_of(day_job_profile(owner).template, owner["paychecks"][_NOW])
    paid(pay, on=date(2026, 1, 29))
    db.session.commit()
    figures = _reading(
        owner, account, {_NOW: ("2000.00", _NONE, "2000.00", _NONE)},
        **_cell(account, _NOW, f"row-{pay.id}", "Day Job: $2,000.00 -- Received", "$2,000 ✓"),
    )
    assert _said(tmp_path, figures) == EMPTY_DICT

    refund = _item(owner, _NOW, "Refund", "20.00", is_income=True)
    paid(refund, on=date(2026, 1, 29))
    plan, says = f"row-{refund.id}", "Refund: $20.00 -- Received"
    figures |= _cell(account, _NOW, plan, says, "$20 ✓")
    assert _said(tmp_path, figures) == _changed(figures, {
        **_gone(account, _NOW, plan),
        **_cell(account, _BEFORE, plan, f"{says} -- due 1/30", "$20 ✓"),
        **_totals(account, {
            _BEFORE: ("20.00", _NONE, "20.00", "-20.00"),
            _NOW: ("1980.00", _NONE, "1980.00", "20.00"),
        }),
    })


@pytest.mark.parametrize("figure, says, refusal", [
    ("page/analytics/income-statement/paycheck-2026-01-30", "50.00",
     "does not say what its statement does"),
    ("spending/month-2026-01/hero/payment_timing/paid_late", "2", "counts other bills"),
])
def test_a_page_that_says_something_else_is_refused(owner, tmp_path, figure, says, refusal):
    """A page the earlier reading's own figures do not come to is no base to change, so no
    reading is written."""
    *_, reading = _bill_before(owner)
    db.session.commit()
    done, written = expect(
        tmp_path, _SAYS.read_text(encoding="utf-8"), reading | {figure: says},
    )

    assert done.returncode != 0
    assert refusal in done.stderr
    assert not written.exists()


def test_a_grid_that_says_something_else_is_refused(owner, tmp_path):
    """The grid's page has to say what its cells and totals do, each in its place."""
    _, reading = _grid_before(owner)
    db.session.commit()
    done, written = expect(
        tmp_path, _SAYS.read_text(encoding="utf-8"), reading | {"page/grid": "400.00, 100.00"},
    )

    assert done.returncode != 0
    assert "the page does not say" in done.stderr
    assert not written.exists()
