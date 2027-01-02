"""
Shekel Budget App -- a grid draws a bill its account paid, whatever account the bill is on

ruling#7096 (finding#5098): a grid's totals count what moved on its balance account, so a
bill filed on Savings and paid from Checking was in checking's Total Expenses and on no row
of its grid.  It is drawn there now, by the rule the calendar has had since ruling#4938, and
a change that takes the money back off the account reloads the page the row has left.

**The setting** is :mod:`tests._money_moved`'s, every act made through its door on Jan 10.
"""

from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.services.balance_at import BalanceContext, grid_balance_view
from tests import _money_moved as money_moved
from tests._events import events_of
from tests._form_controls import press
from tests._grid_reads import cell_id
from tests.test_routes.test_cc5_4a5b_purchase_and_credit_doors import _edit_form, _list
from tests.test_routes.test_the_cc_tick_moves_a_recorded_purchase import _ticked

_TODAY = date(2026, 1, 10)


@pytest.fixture(name="world")
def _world(auth_client, seed_user, seed_periods, monkeypatch):
    """Checking, Savings and the Visa with its payment, the day held at Jan 10."""
    return money_moved.make_world(
        auth_client, seed_user, seed_periods[0], monkeypatch, today=_TODAY,
    )


def _grid_url(account=None):
    """The address of *account*'s grid, the owner's own one by default."""
    return "/grid" if account is None else f"/grid?account_id={account.id}"


def _cell(world, row, account=None):
    """What *row*'s cell says on *account*'s grid, or ``None`` where no row holds it."""
    page = world.client.get(_grid_url(account)).get_data(as_text=True)
    _, found, after = page.partition(f'id="{cell_id(row)}"')
    return " ".join(after.partition("</td>")[0].split()) if found else None


def _expenses(world, account):
    """The Total Expenses of the Jan 2 paycheck on *account*'s grid."""
    db.session.expire_all()
    ctx = BalanceContext.build(world.seed_user["user"].id, as_of=_TODAY)
    return grid_balance_view(account, ctx).columns[world.period.id].expense


def _asked_from(account=None):
    """The header htmx sends from *account*'s grid."""
    return {"HX-Request": "true", "HX-Current-URL": f"http://localhost{_grid_url(account)}"}


def _saved(world, pressed, account=None):
    """The answer to *pressed*, a popup's button, sent from *account*'s grid."""
    return getattr(world.client, pressed.method)(
        pressed.door, data=MultiDict(pressed.posted), headers=_asked_from(account),
    )


def test_the_checking_grid_draws_the_savings_bill_it_paid(world):
    """$120.00 on Savings: no row of checking's grid until checking pays it, then one.

    Total Expenses reads the same $120.00.  Savings' own grid draws the bill either way
    and counts nothing for it.
    """
    bill = world.bill("Vet", "120.00", account=world.savings)
    assert _cell(world, bill) is None
    assert _cell(world, bill, world.savings) is not None

    world.paid(bill, world.checking)

    assert "$120.00" in _cell(world, bill)
    assert _expenses(world, world.checking) == Decimal("120.00")
    assert "$120.00" in _cell(world, bill, world.savings)
    assert _expenses(world, world.savings) == Decimal("0")


def test_savings_grid_draws_the_checking_bill_it_paid(world):
    """The same the other way round: a $120.00 checking bill paid from Savings."""
    bill = world.bill("Vet", "120.00")
    assert _cell(world, bill, world.savings) is None

    world.paid(bill, world.savings)

    assert "$120.00" in _cell(world, bill, world.savings)
    assert _expenses(world, world.savings) == Decimal("120.00")
    assert "$120.00" in _cell(world, bill)


def test_an_envelope_keeps_its_whole_figure(world):
    """$40.00 of a $200.00 Savings envelope bought from checking: 40 / 200, and 40 counted."""
    envelope = world.envelope("200.00", account=world.savings)
    world.buy(envelope, "40.00", account_id=str(world.checking.id))

    cell = _cell(world, envelope)

    assert "$40.00" in cell and "$200.00" in cell
    assert _expenses(world, world.checking) == Decimal("40.00")


@pytest.mark.parametrize("on_savings_grid, answers", [
    (False, "gridRefresh"), (True, "balanceChanged"),
], ids=["checking's grid loses the row", "Savings' grid keeps it"])
def test_a_payment_put_back_on_savings_reloads_the_grid_it_leaves(
    world, on_savings_grid, answers,
):
    """Paid from checking, then its account set to Savings and saved, from each grid."""
    bill = world.bill("Vet", "120.00", account=world.savings)
    world.paid(bill, world.checking)
    popup = world.client.get(f"/transactions/{bill.id}/full-edit").get_data(as_text=True)

    answer = _saved(
        world, press(popup, "Save", tender_account_id=str(world.savings.id)),
        world.savings if on_savings_grid else None,
    )

    assert answer.status_code == 200
    assert answer.headers["HX-Trigger"] == answers
    assert _cell(world, bill) is None
    assert _cell(world, bill, world.savings) is not None


def test_the_last_checking_purchase_deleted_reloads_the_grid_it_leaves(world):
    """Two checking purchases in a Savings envelope: the first X redraws, the second reloads."""
    envelope = world.envelope("200.00", account=world.savings)
    for amount in ("40.00", "15.00"):
        world.buy(envelope, amount, account_id=str(world.checking.id))
    db.session.refresh(envelope)
    first, second = events_of(envelope)

    answers = [
        world.client.delete(
            f"/transactions/{envelope.id}/entries/{purchase.ref}", headers=_asked_from(),
        ).headers["HX-Trigger"]
        for purchase in (first, second)
    ]

    assert answers == ["balanceChanged", "gridRefresh"]
    assert _cell(world, envelope) is None


def test_a_checking_purchase_ticked_onto_the_card_reloads_the_grid_it_leaves(world):
    """The one checking purchase of a Savings envelope, moved to the Visa by its CC tick."""
    envelope = world.envelope("200.00", account=world.savings)
    world.buy(envelope, "40.00", account_id=str(world.checking.id))
    db.session.refresh(envelope)
    [purchase] = events_of(envelope)
    fields, url = _edit_form(_list(world.client, envelope.id, editing=purchase.ref))

    answer = world.client.patch(url, data=MultiDict(_ticked(fields)), headers=_asked_from())

    assert answer.status_code == 200
    assert answer.headers["HX-Trigger"] == "gridRefresh"
    assert _cell(world, envelope) is None
