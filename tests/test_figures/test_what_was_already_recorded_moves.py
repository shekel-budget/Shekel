"""What step#6239's module says each page gains, where it says what was already recorded.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up items of the owner's first
paycheck, and then against the pages themselves: what the module makes of each page as it was is
what it says now.
"""

import json
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import cash_anchor_service
from tests._events import bought, paid
from tests._plans import a_plan, day_of, savings_of
from tests._test_helpers import create_transfer
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.test_figures._expecting import MODULES, amounts, expect

_RECORDED = MODULES / "a_page_says_what_was_already_recorded.py"


def _said(client, url):
    """The amounts on the page at *url* now."""
    answer = client.get(url, headers={"HX-Request": "true"})
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return figures_text(amounts_on(parsed(answer.get_data(as_text=True))))


def _becomes(tmp_path, figures):
    """What the module makes of *figures*."""
    done, written = expect(tmp_path, _RECORDED.read_text(encoding="utf-8"), figures)
    assert done.returncode == 0, done.stderr
    return json.loads(written.read_text(encoding="utf-8"))


def _plan(seed_user, name, amount, **says):
    """An open item of the first paycheck that a companion sees."""
    row = a_plan(seed_user, name, amount, **says)
    row.template.companion_visible = True
    return row


@pytest.fixture(name="items")
def _items(seed_user):
    """What the first paycheck holds, by name.

    Closed with nothing bought: *Groceries* at its $100.00, *Dining* at $87.50 of $90.00 and
    *Fun* at its $60.00, from savings.  *Electric*, a bill of $120.00, is paid at $118.40.  *Gas*
    is open at $80.00 with $12.50 bought, and *Water*, a bill of $45.00, is unpaid.
    """
    items = {
        "Electric": _plan(seed_user, "Electric", "120.00"),
        "Water": _plan(seed_user, "Water", "45.00"),
        **{
            name: _plan(seed_user, name, amount, is_envelope=True) for name, amount in (
                ("Groceries", "100.00"), ("Dining", "90.00"), ("Fun", "60.00"), ("Gas", "80.00"),
            )
        },
    }
    bought(items["Gas"], Decimal("12.50"), day_of(seed_user))
    paid(items["Electric"], on=day_of(seed_user, 1), amount=Decimal("118.40"))
    paid(items["Groceries"], on=day_of(seed_user, 1))
    paid(items["Dining"], on=day_of(seed_user, 1), amount=Decimal("87.50"))
    paid(items["Fun"], on=day_of(seed_user, 1), account=savings_of(seed_user))
    db.session.commit()
    return items


#: What each item was planned at, and what the plans' figures say it counts.
_PLANNED = {
    "Electric": ("120.00", "118.40"), "Groceries": ("100.00", "100.00"),
    "Dining": ("90.00", "87.50"), "Fun": ("60.00", "60.00"),
}


def _plans_of(items):
    """The plans' own figures of each item that is paid."""
    return {
        f"plan/row-{items[name].id}/{figure}": amount for name, both in _PLANNED.items()
        for figure, amount in zip(("budgeted", "counts"), both, strict=True)
    }


def test_the_list_of_whatever_holds_a_payment(auth_client, items, tmp_path):
    """Twice in the note above the add form, and once in the form, after what is left of it.

    Electric's list says so too, though no page opens a bill's.
    """
    lists = {name: f"page/transactions/row-{row.id}/entries" for name, row in items.items()}
    figures = {**_plans_of(items), **{lists[name]: said for name, said in (
        ("Electric", "1.60"), ("Groceries", "0.00"), ("Dining", "2.50"), ("Fun", "0.00"),
        ("Gas", "12.50, 67.50"), ("Water", "45.00"),
    )}}

    becomes = _becomes(tmp_path, figures)

    assert becomes == {
        **figures,
        lists["Electric"]: "1.60, 118.40, 118.40, 118.40",
        lists["Groceries"]: "0.00, 100.00, 100.00, 100.00",
        lists["Dining"]: "2.50, 87.50, 87.50, 87.50",
        lists["Fun"]: "0.00, 60.00, 60.00, 60.00",
    }
    for name, row in items.items():
        assert _said(auth_client, f"/transactions/{row.id}/entries") == becomes[lists[name]], name


@pytest.mark.usefixtures("seed_companion")
def test_a_companions_card_of_an_envelope_closed_at_one_amount(app, seed_user, items, tmp_path):
    """The $100.00 they may undo is twice in the note, and the $87.50 and the $60.00 once.

    The paycheck's own page and, while it is today's, their first page say the same.  A companion
    who sees no item is told of none.
    """
    payday = day_of(seed_user).isoformat()
    theirs = [f"page/companion/period/{payday}/as-2", "page/companion/as-2"]
    others = [f"page/companion/period/{payday}/as-3", "page/companion/as-3"]
    # A card says its amount and then that to the dollar.  Gas's is $67.50 left of $80.00, 15.63
    # percent used, then an amount box, what was bought and what is left.
    electric, water = "118.40, 118.00", "45.00, 45.00"
    gas = "67.50, 80.00, 68.00, 80.00, 15.63, 0.00, 12.50, 67.50, 80.00, 12.50"
    figures = {
        **_plans_of(items), "balance/1/x": "118.40", **dict.fromkeys(others, "no amount"),
        **{
            f"page/transactions/row-{items[name].id}/entries": "0.00" for name in _PLANNED
        },
        **dict.fromkeys(theirs, amounts(
            "87.50, 88.00", electric, "60.00, 60.00", gas, "100.00, 100.00", water,
        )),
    }

    becomes = _becomes(tmp_path, figures)

    now = amounts(
        "87.50, 88.00, 87.50, 87.50, 0.00", electric, "60.00, 60.00, 60.00, 60.00, 0.00", gas,
        "100.00, 100.00, 100.00, 100.00, 100.00, 0.00", water,
    )
    assert {
        name: said for name, said in becomes.items() if not name.endswith("/entries")
    } == {
        **{name: said for name, said in figures.items() if not name.endswith("/entries")},
        **dict.fromkeys(theirs, now),
    }
    assert _said(
        sign_in_seed_companion(app), f"/companion/period/{items['Gas'].pay_period_id}",
    ) == now


@pytest.fixture(name="to_tick")
def _to_tick(seed_user):
    """$2,000.00 typed for checking on the tenth day, over what is still to tick, by plan.

    *Groceries* has $60.00 and $40.00 bought and not posted, and *Gas* $12.50 that has.
    *Electric* is $120.00 and *Water* $45.00, and $120.00 goes to savings.
    """
    groceries, gas = (
        _plan(seed_user, name, amount, is_envelope=True)
        for name, amount in (("Groceries", "100.00"), ("Gas", "50.00"))
    )
    electric = _plan(seed_user, "Electric", "120.00", due_date=day_of(seed_user, 2))
    water = _plan(seed_user, "Water", "45.00", due_date=day_of(seed_user, 3))
    bought(groceries, Decimal("60.00"), day_of(seed_user))
    bought(groceries, Decimal("40.00"), day_of(seed_user, 1))
    bought(gas, Decimal("12.50"), day_of(seed_user), bank_day=day_of(seed_user, 1))
    transfer = create_transfer(
        seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
        Decimal("120.00"), due_date=day_of(seed_user, 4),
    )
    db.session.commit()
    cash_anchor_service.apply_anchor_true_up(
        account=seed_user["account"], new_balance=Decimal("2000.00"),
        observed_on=day_of(seed_user, 9),
    )
    return {
        f"row-{groceries.id}": ("100.00", "None"), f"row-{gas.id}": ("12.50", "0.00"),
        f"row-{electric.id}": ("120.00", "None"), f"row-{water.id}": ("45.00", "None"),
        f"transfer-{transfer.id}-on-{seed_user['account'].id}": ("120.00", "None"),
    }


def _ticks(account, plans):
    """The figures of what each of *plans* books at its tick, and what then leaves *account*."""
    return {
        f"outstanding/{account}/{plan}/settle/{figure}": amount for plan, both in plans.items()
        for figure, amount in zip(("amount", "cash_amount"), both, strict=True)
    }


def test_a_row_to_tick_holds_what_it_shows(auth_client, seed_user, to_tick, tmp_path):
    """The list says $2,000.00, the purchases' $100.00 and the five ticks' $397.50.

    Then Groceries: its purchases' total, each of them and what its tick books.  $0.00 leaves with
    Gas's tick.  The transfer is for as much as Electric and holds nothing.  The account's page
    draws the list among the rest.  A list with a transfer alone, and none, say what they said.
    """
    account = seed_user["account"].id
    page, a_list = (f"page/accounts/{account}/{part}" for part in ("details", "reconcile"))
    top = "2000.00, 100.00, 397.50, 100.00, 60.00, 40.00"
    said = amounts(top, "100.00", "0.00, 12.50", "120.00", "45.00", "120.00")
    figures = {
        **_ticks(account, to_tick), **_ticks(7, {"transfer-9-on-7": ("20.00", "None")}),
        a_list: said, page: amounts("987.50, 120.00", said, "120.00, 45.00"),
        "page/accounts/7/reconcile": "300.00, 20.00, 20.00",
        "page/accounts/8/reconcile": "answered 404",
    }

    becomes = _becomes(tmp_path, figures)

    now = amounts(
        top, "100.00, 100.00", "12.50, 0.00, 12.50", "120.00, 120.00", "45.00, 45.00", "120.00",
    )
    assert becomes == {
        **figures, a_list: now, page: amounts("987.50, 120.00", now, "120.00, 45.00"),
    }
    assert _said(auth_client, f"/accounts/{account}/reconcile") == now
    assert f", {now}, " in _said(auth_client, f"/accounts/{account}/details")
