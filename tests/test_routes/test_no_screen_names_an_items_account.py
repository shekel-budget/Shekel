"""
Shekel Budget App -- the grid, the dashboard and the calendar name no account on an item

ruling#6211 (step#6210): an item on the grid, among the dashboard's upcoming
bills or on the analytics calendar never says which account its money is on.  It
did, by a badge, on each item whose money was on another account than the one
whose balance the screen shows.

**How it is held: by the bytes, not by a spelling.**  Each screen is rendered, the
owner's accounts are renamed, and each is rendered again: the markup of every item
below must be the same bytes, so its account's name fails here whatever markup or
producer brings it.  The purchase list inside an item names the account each
purchase is on (ruling R-CC15): it is cut out of each phone card, and is the
control, which the rename does change.

**The items**, on :mod:`tests._money_moved`'s calendar with the day held at Jan 10,
seen from checking and from the card: bills and envelopes on checking, on the card
and on Savings whose money is, or moved, on another of the three, and a monthly
bill on the card estimated past the last saved paycheck.  None is a transfer, whose
side is NAMED for the account across from it: the last case holds a payment to the
card, seen from checking, and ``test_transfer_leg_cells`` one seen from another
card (ruling R-CC38).  The companion's page is
``test_grid/test_accounts_and_cards``'s.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests import _money_moved as money_moved
from tests._cards import add_card, add_savings
from tests._test_helpers import (
    bare_expense_template,
    create_transfer,
    freeze_today,
    make_cadence_rule,
    state_template_price,
    leftover_answer_for,
)
from tests.oracles.recurrence_baseline import MONTHLY

_TODAY = date(2026, 1, 10)

#: Checking's, the card's and Savings' names, before the rename and after it.
_NAMES = ("Checking", "Visa", "Savings")
_RENAMED = ("Quokka", "Wombat", "Numbat")

_CC_MARK = '<span class="badge-credit'

#: The card's payment by its own name: whole, or as the label of its grid row,
#: its phone card or its Plan line.
_OWN_NAME = re.compile(
    r'Transfer to Visa|(row-label"[^>]*>|text-truncate me-2">)\s*Visa\b',
)


@pytest.fixture(name="world")
def _world(auth_client, seed_user, seed_periods, monkeypatch):
    """The module's world, committed, with the day held at Jan 10."""
    freeze_today(monkeypatch, date(2026, 1, 3))
    card, savings = add_card(seed_user), add_savings(seed_user)
    water = bare_expense_template(db.session, seed_user, name="Water", account=card)
    state_template_price(water, Decimal("30.00"))
    make_cadence_rule(water, MONTHLY, fires_on_day=10)
    db.session.commit()
    freeze_today(monkeypatch, _TODAY)
    world = money_moved.World(auth_client, seed_user, seed_periods[0], card, savings)
    world.bill("Phone", "45.00", account=card)
    money_moved.swiped_in_an_open_envelope(world)
    money_moved.put_on_the_card(world)
    money_moved.savings_bill_paid_from_checking(world)
    world.paid(world.bill("Internet", "60.00", account=card), world.checking)
    world.paid(world.bill("Haircut", "25.00"), savings)
    world.buy(
        world.envelope("90.00", name="Hobbies", account=card), "40.00",
        account_id=str(world.checking.id),
    )
    return world


def _name_accounts(world, names):
    """Name checking, the card and Savings *names*, in that order."""
    accounts = (world.checking, world.card, world.savings)
    for account, name in zip(accounts, names, strict=True):
        account.name = name
    db.session.commit()


def _body(response, status=200):
    """The response's text, once it answered *status*."""
    body = response.get_data(as_text=True)
    assert response.status_code == status, body[:500]
    return body


def _between(html, start, end):
    """The one stretch of *html* from *start* up to the first *end* after it."""
    assert html.count(start) == 1, (start, html.count(start))
    at = html.index(start)
    return html[at:html.index(end, at)]


def _phone_cards(html):
    """*html*'s phone cards, all a tap opens among it, less each one's purchase list.

    The list is the one part that names accounts.  It runs to the card's row of
    buttons, which every card holding a list draws after it.
    """
    lists = html.count('<div id="entry-list-')
    rest, cut = re.subn(
        r'<div id="entry-list-.*?(?=<div class="d-flex gap-2 px-3 py-2 bg-surface-raised)',
        "", html, flags=re.DOTALL,
    )
    assert cut == lists
    assert 'class="mobile-card-wrapper"' in rest
    return rest


def _grid_parts(html):
    """The grid page's three drawings of its items: the desktop table and the phone's two tabs."""
    return {
        "desktop": _between(html, '<table class="table table-bordered', "</table>"),
        "this period": _phone_cards(
            _between(html, 'id="mobile-this-period"', 'id="mobile-plan"'),
        ),
        "plan": _between(
            html, '<div class="accordion" id="plan-accordion">', '<div id="txn-popover"',
        ),
    }


def _screens(world):
    """Every surface an item is drawn on, keyed by what it is and whose balance it shows."""
    client, surfaces = world.client, {}
    rows = {
        row.name: row.id for row in
        db.session.query(Transaction).filter_by(user_id=world.seed_user["user"].id)
    }
    htmx = {"HX-Request": "true"}
    for seen_from, account in (("checking", world.checking), ("card", world.card)):
        page = f"/grid?periods=1&offset=0&account_id={account.id}"
        for part, html in _grid_parts(_body(client.get(page))).items():
            surfaces[part, seen_from] = html
        for name in ("Phone", "Groceries", "Dining"):
            surfaces[f"cell {name}", seen_from] = _body(client.get(
                f"/transactions/{rows[name]}/cell",
                headers={**htmx, "HX-Current-URL": f"http://localhost{page}"},
            ))
        for month in (1, 6):
            calendar = _body(client.get(
                f"/analytics/calendar?view=month&year=2026&month={month}"
                f"&account_id={account.id}", headers=htmx,
            ))
            surfaces[f"days {month}", seen_from] = _between(
                calendar, '<div class="calendar-grid', '<div class="calendar-legend',
            )
            surfaces[f"day detail {month}", seen_from] = "".join(
                re.findall(r"<template data-detail-day.*?</template>", calendar, re.DOTALL)
            )
    street = _body(client.get("/dashboard/pulse", headers=htmx))
    surfaces["street", "checking"] = street[street.index('<div class="street"'):]
    return surfaces


#: What each surface must be drawing for its bytes to say anything: each item with
#: its figure.  The bill on Savings is on the calendar alone, seen from checking.
_DRAWN = {
    "desktop": (
        "Phone", "$45", "Groceries", "165 / $500", "Dining", "$75", _CC_MARK,
        "Internet", "$60", "Haircut", "$25", "Hobbies", "40 / $90",
    ),
    "this period": (
        "Phone", "$45", "Groceries", "$165 / $500", "Dining", "$75", _CC_MARK,
        "Internet", "$60", "Haircut", "$25", "Hobbies", "$40 / $90",
        "$335 left", "Mark Phone as paid",
    ),
    "plan": (
        "Phone", "$45", "Groceries", "$500", "Dining", "$75", _CC_MARK,
        "Internet", "$60", "Haircut", "$25", "Hobbies", "$90",
    ),
    "cell Phone": ("Phone", "$45"),
    "cell Groceries": ("Groceries", "165 / $500"),
    "cell Dining": ("Dining", "$75", _CC_MARK),
    "days 1": ("Groceries", "$500", "Hobbies", "$90", "Dining", "$75"),
    "day detail 1": (
        "Phone", "$45.00", "Groceries", "$500.00", "Dining", "$75.00", "Credit",
        "Internet", "$60.00", "Haircut", "$25.00", "Hobbies", "$90.00",
    ),
    "days 6": ("Water", "$30"),
    "day detail 6": ("Water", "$30.00"),
    "street": (
        "Phone", "$45.00", "Groceries", "$165.00 / $500.00", "Hobbies", "$40.00 / $90.00",
    ),
}


def test_renaming_the_accounts_changes_no_items_markup(world):
    """Every surface is the same bytes under both sets of names; the purchase list is not."""
    groceries = db.session.query(Transaction).filter_by(name="Groceries").one().id
    purchases = f"/transactions/{groceries}/entries"

    before = _screens(world)
    listed_before = _body(world.client.get(purchases))
    _name_accounts(world, _RENAMED)
    after = _screens(world)
    listed_after = _body(world.client.get(purchases))

    for (surface, seen_from), html in before.items():
        missing = [text for text in _DRAWN[surface] if text not in html]
        assert not missing, (surface, seen_from, missing)
    assert "Vet" in before["days 1", "checking"]
    assert "Vet" in before["day detail 1", "checking"]
    assert [key for key, html in before.items() if after[key] != html] == []
    assert "Visa" in listed_before
    assert "Wombat" in listed_after


def _answers(world, bill):
    """What the grid's presses answer: Mark Paid refused, then taken, and a bill made in a cell.

    Each names the row it drew, so its id is taken out: two rows alike in all but
    the id answer alike.
    """
    form = {"render": "mobile_card", "card_prefix": "tp", "can_edit": "1"}
    door = f"/transactions/{bill}/mark-done"
    refused = _phone_cards(_body(world.client.post(
        door, data={**form, "settled_amount": "not money"},
    ), 422))
    paid = _phone_cards(_body(world.client.post(door, data=form)))
    made = _body(world.client.post("/transactions/inline", data={
        "estimated_amount": "33.00", "account_id": str(world.card.id),
        "category_id": world.seed_user["categories"]["Groceries"].id,
        "pay_period_id": world.period.id,
        "scenario_id": world.seed_user["scenario"].id,
        "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        "leftover_answer_id": leftover_answer_for(),
    }), 201)
    newest = db.session.query(db.func.max(Transaction.id)).scalar()
    assert "Gym" in refused and 'role="alert"' in refused
    assert "Gym" in paid and _CC_MARK in paid
    assert "$33" in made
    return [
        re.sub(rf"(?<=[-/\"]){drawn}(?=[-/\"])", "ID", body)
        for body, drawn in ((refused, bill), (paid, bill), (made, newest))
    ]


def test_what_a_press_on_the_grid_answers_names_no_account(world):
    """Two $20.00 bills on the card, one pressed under each set of names: the same answers."""
    first, second = (world.bill("Gym", "20.00", account=world.card).id for _ in range(2))

    before = _answers(world, first)
    _name_accounts(world, _RENAMED)

    assert _answers(world, second) == before


def test_a_transfers_side_holds_the_accounts_name_in_its_own_name_alone(
    auth_client, seed_user, seed_periods, monkeypatch,
):
    """The card's payment is "Transfer to Visa" from checking; neither account is named else.

    A side is named for the account across from it, which is its name and not a
    badge; the grid's row label is that name less "Transfer to".  An undated
    transfer to the card fills the dashboard's "Anytime this period" line, which
    only a transfer can.
    """
    world = money_moved.make_world(
        auth_client, seed_user, seed_periods[0], monkeypatch, today=_TODAY,
    )
    money_moved.put_on_the_card(world)
    create_transfer(
        seed_user, world.checking, world.card, world.period,
        amount=Decimal("25.00"), due_date=None,
    )
    db.session.commit()
    htmx = {"HX-Request": "true"}

    calendar = _body(world.client.get(
        "/analytics/calendar?view=month&year=2026&month=1", headers=htmx,
    ))
    street = _body(world.client.get("/dashboard/pulse", headers=htmx))
    surfaces = {
        **_grid_parts(_body(world.client.get("/grid?periods=2&offset=0"))),
        "calendar": calendar[calendar.index('<div class="calendar-grid'):],
        "shelf": street[street.index('<div class="street__shelf">'):],
    }

    for surface, html in surfaces.items():
        rest, drawn = _OWN_NAME.subn(r"\1", html)
        assert drawn, surface
        for name in ("Visa", "Checking"):
            at = rest.find(name)
            assert at < 0, (surface, name, rest[max(at - 200, 0):at + 100])
