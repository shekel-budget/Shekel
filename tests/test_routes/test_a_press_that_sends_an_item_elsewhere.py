"""step#6537: a press that changes which paychecks an item is in, and what answers it.

What was paid counts in the paycheck it was paid from, and what is left stays where it was
planned, so one press can empty the cell it was made in, fill another, or change two.  The
page then loads again, and the short message says where the item went, or what a move left
behind.  A companion's page shows one paycheck and no message: it loads again only when
nothing of the item is left in it.

**The example**: three paychecks, *before*, *now*, which holds today, and *after*.  Each item is
opened from a cell the page draws and sends what that cell hands down, as a browser does.
"""

import json
from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services.grid_view_service import card_dom_id, cell_dom_id
from app.services.transfer_legs import leg_of
from app.utils.dates import display_today
from tests._act_said import said_by, undo
from tests._another_paycheck import recorded_money_counts_by_its_day
from tests._cards import add_savings
from tests._events import bought
from tests._form_controls import press
from tests._grid_reads import by_id, grid_page
from tests._test_helpers import create_transfer, generate_row_of, make_expense_template
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4

#: The grid with the paycheck before today's on it, and the one after.
_THREE_PAYCHECKS = "?offset=-1&periods=3"

#: What a press on the owner's This Period card, or on a companion's, says of its answer.
_ON_A_CARD = {"render": "mobile_card", "card_prefix": "tp"}


class _Paychecks(NamedTuple):
    """The three, as stored."""

    before: PayPeriod
    now: PayPeriod
    after: PayPeriod


@pytest.fixture(name="paychecks")
def _paychecks(monkeypatch, seed_periods_today):
    """The three, with what was paid counting by the day it was."""
    recorded_money_counts_by_its_day(monkeypatch)
    return _Paychecks(*seed_periods_today[_NOW - 1:_NOW + 2])


def _bill(seed_user, paycheck):
    """Electric, $120.00, planned in *paycheck*."""
    row = generate_row_of(make_expense_template(
        db.session, seed_user, amount="120.00", name="Electric", companion_visible=True,
    ), paycheck)
    db.session.commit()
    return row


def _groceries(seed_user, paycheck, *spent):
    """Groceries, a $200.00 envelope in *paycheck*, with each (amount, day) of *spent* bought."""
    row = generate_row_of(make_expense_template(
        db.session, seed_user, amount="200.00", name="Groceries", is_envelope=True,
        companion_visible=True,
    ), paycheck)
    made = [bought(row, Decimal(amount), day) for amount, day in spent]
    db.session.commit()
    return row, [purchase.ref for purchase in made]


def _the_day_before(paycheck):
    """The last day of the paycheck before *paycheck*."""
    return paycheck.start_date - timedelta(days=1)


def _called(paycheck):
    """What a message calls *paycheck*."""
    return f"the {paycheck.start_date:%b} {paycheck.start_date.day} paycheck"


def _cells(client, item):
    """Each cell the grid draws of *item*: ``{its paycheck's id: what it hands down}``."""
    drawn = dict(by_id(parsed(grid_page(client, _THREE_PAYCHECKS))))
    return {
        int(cell.attributes["data-shown-in"]): json.loads(cell.attributes["hx-vals"])
        for name, cell in drawn.items()
        if "data-shown-in" in cell.attributes
        and name == cell_dom_id(item, int(cell.attributes["data-shown-in"]))
    }


def _opened_from(client, item, paycheck):
    """The window *item* opens from its cell in *paycheck*, and what it hands down."""
    asked = _cells(client, item)[paycheck.id]
    window = client.get(f"/transactions/{item.id}/full-edit", query_string=asked)
    assert window.status_code == 200
    html = window.get_data(as_text=True)
    frame = next(iter(parsed(html).inside("item-window")))
    return html, json.loads(frame.attributes["hx-vals"])


def _press_from(client, item, paycheck, button, **typed):
    """Press *button* in the window *item* opens from its cell in *paycheck*."""
    html, handed_down = _opened_from(client, item, paycheck)
    sent = press(html, button, **typed)
    sent.posted.update({name: [value] for name, value in handed_down.items()})
    return sent.send(client)


class TestTheItemLeavesTheCellPressed:
    """It was all in the cell, and is all in another: the message says which."""

    def test_paid_early(self, auth_client, seed_user, paychecks):
        """Planned in the next paycheck and paid today; its Undo puts it back there."""
        bill = _bill(seed_user, paychecks.after)

        answer = _press_from(auth_client, bill, paychecks.after, "Paid from Checking")

        assert answer.headers["HX-Trigger"] == "gridRefresh"
        said = said_by(auth_client, answer)
        assert said.says == (
            f"Electric paid, $120.00. It now shows in {_called(paychecks.now)}."
        )
        assert set(_cells(auth_client, bill)) == {paychecks.now.id}
        assert said_by(auth_client, undo(auth_client, said)).says == "Electric is open again."
        assert set(_cells(auth_client, bill)) == {paychecks.after.id}

    def test_paid_early_on_a_phone(self, auth_client, seed_user, paychecks):
        """The card's own Mark Paid, which a bill of today's paycheck answers in place."""
        bill, todays = _bill(seed_user, paychecks.after), _bill(seed_user, paychecks.now)

        answers = {
            row.pay_period_id: auth_client.post(
                f"/transactions/{row.id}/mark-done",
                data={**_ON_A_CARD, "shown_in": row.pay_period_id},
            ) for row in (bill, todays)
        }

        assert {
            paycheck: answer.headers["HX-Trigger"] for paycheck, answer in answers.items()
        } == {paychecks.after.id: "gridRefresh", paychecks.now.id: "balanceChanged"}

    def test_undone_from_where_it_was_paid(self, auth_client, seed_user, paychecks):
        """Opened from the paycheck it was paid in, it goes back to the one it is planned in."""
        bill = _bill(seed_user, paychecks.after)
        _press_from(auth_client, bill, paychecks.after, "Paid from Checking")

        answer = _press_from(auth_client, bill, paychecks.now, "Undo")

        assert answer.headers["HX-Trigger"] == "gridRefresh"
        assert said_by(auth_client, answer).says == (
            f"Electric is open again. It now shows in {_called(paychecks.after)}."
        )

    def test_the_day_he_paid_corrected(self, auth_client, seed_user, paychecks):
        """Marked Paid today, and put right to the last day of the paycheck before."""
        bill = _bill(seed_user, paychecks.now)
        _press_from(auth_client, bill, paychecks.now, "Paid from Checking")

        answer = _press_from(
            auth_client, bill, paychecks.now, "Save",
            settled_on=_the_day_before(paychecks.now).isoformat(),
        )

        assert answer.headers["HX-Trigger"] == "gridRefresh"
        assert said_by(auth_client, answer).says == (
            f"Saved. It now shows in {_called(paychecks.before)}."
        )

    def test_an_envelope_closed_that_was_all_spent_early(
        self, auth_client, seed_user, paychecks,
    ):
        """Its one purchase was made in the paycheck before, where it then shows alone."""
        groceries, _made = _groceries(
            seed_user, paychecks.now, ("60.00", _the_day_before(paychecks.now)),
        )

        answer = _press_from(auth_client, groceries, paychecks.now, "Close it now")

        assert answer.headers["HX-Trigger"] == "gridRefresh"
        assert said_by(auth_client, answer).says == (
            f"Groceries closed. It now shows in {_called(paychecks.before)}."
        )


class TestTheItemIsInTwoPaychecks:
    """A press on either cell changes what the other says."""

    def test_a_purchase_made_in_the_paycheck_before(self, auth_client, seed_user, paychecks):
        """It draws a second cell, and one made today changes the envelope's own alone."""
        groceries, _made = _groceries(seed_user, paychecks.now)
        triggers = []
        for day in (display_today(), _the_day_before(paychecks.now)):
            _html, handed_down = _opened_from(auth_client, groceries, paychecks.now)
            answer = auth_client.post(f"/transactions/{groceries.id}/entries", data={
                **handed_down, "amount": "60.00", "direction": "charge",
                "description": "Shop", "purchased_on": day.isoformat(),
            })
            assert answer.status_code == 200
            triggers.append(answer.headers["HX-Trigger"])

        assert triggers == ["balanceChanged", "gridRefresh"]
        assert set(_cells(auth_client, groceries)) == {paychecks.before.id, paychecks.now.id}

    def test_its_one_early_purchase_deleted(self, auth_client, seed_user, paychecks):
        """All of it is in the cell he opened it from, and the other cell is still drawn."""
        groceries, (shop,) = _groceries(
            seed_user, paychecks.now, ("60.00", _the_day_before(paychecks.now)),
        )
        _html, handed_down = _opened_from(auth_client, groceries, paychecks.now)

        answer = auth_client.delete(
            f"/transactions/{groceries.id}/entries/{shop}", query_string=handed_down,
        )

        assert answer.status_code == 200
        assert answer.headers["HX-Trigger"] == "gridRefresh"
        assert set(_cells(auth_client, groceries)) == {paychecks.now.id}

    def test_closed_from_the_cell_of_its_purchase(self, auth_client, seed_user, paychecks):
        """It is all in that cell now, and the one that waited is still drawn.

        The message names no paycheck: the item is in the cell he pressed.
        """
        groceries, _made = _groceries(
            seed_user, paychecks.now, ("60.00", _the_day_before(paychecks.now)),
        )

        answer = _press_from(auth_client, groceries, paychecks.before, "Close it now")

        assert answer.headers["HX-Trigger"] == "gridRefresh"
        assert said_by(auth_client, answer).says == "Groceries closed."
        assert set(_cells(auth_client, groceries)) == {paychecks.before.id}

    def test_moved_on(self, auth_client, seed_user, paychecks):
        """What he has bought stays, and the message says how much and where."""
        groceries, _made = _groceries(seed_user, paychecks.now, ("60.00", display_today()))
        payday = paychecks.after.start_date

        answer = _press_from(
            auth_client, groceries, paychecks.now, f"{payday:%b} {payday.day}",
        )

        assert said_by(auth_client, answer).says == (
            f"Groceries moved to {_called(paychecks.after)}. What was already spent stays "
            f"where it was: $60.00 in {_called(paychecks.now)}."
        )
        assert set(_cells(auth_client, groceries)) == {paychecks.now.id, paychecks.after.id}

    def test_each_cell_says_the_item_has_another(self, auth_client, seed_user, paychecks):
        """And the cell of an item in one paycheck does not."""
        groceries, _made = _groceries(
            seed_user, paychecks.now, ("60.00", _the_day_before(paychecks.now)),
        )
        bill = _bill(seed_user, paychecks.now)

        assert _cells(auth_client, groceries) == {
            paycheck.id: {"shown_in": str(paycheck.id), "divided": "1"}
            for paycheck in (paychecks.before, paychecks.now)
        }
        assert _cells(auth_client, bill) == {
            paychecks.now.id: {"shown_in": str(paychecks.now.id)},
        }


@pytest.mark.parametrize("surface", ({}, _ON_A_CARD), ids=("desktop", "phone"))
def test_a_transfer_paid_early(auth_client, seed_user, paychecks, surface):
    """$50.00 to savings, planned in the next paycheck: both its sides are in today's now."""
    checking = seed_user["account"]
    xfer = create_transfer(
        seed_user, checking, add_savings(seed_user), paychecks.after, Decimal("50.00"),
        name="To savings",
    )
    db.session.commit()
    side = leg_of(xfer, checking.id)
    handed_down = _cells(auth_client, side)[paychecks.after.id]

    answer = auth_client.post(f"/transfers/instance/{xfer.id}/mark-done", data={
        **surface, **handed_down, "leg_account_id": checking.id,
    })

    assert answer.headers["HX-Trigger"] == "gridRefresh"
    assert said_by(auth_client, answer).says == (
        f"To savings paid, $50.00. It now shows in {_called(paychecks.now)}."
    )
    assert set(_cells(auth_client, side)) == {paychecks.now.id}


def _companions_card(companion, row, paycheck):
    """What *row*'s card on a companion's page for *paycheck* hands down."""
    page = companion.get(f"/companion/period/{paycheck.id}")
    assert page.status_code == 200
    drawn = dict(by_id(parsed(page.get_data(as_text=True))))
    return {
        **_ON_A_CARD, **json.loads(drawn[card_dom_id(row, "tp")].attributes["hx-vals"]),
    }


@pytest.mark.usefixtures("seed_companion")
class TestACompanionsPage:
    """Their card is drawn again in its place, and the page loads again once it has left."""

    def test_a_purchase_made_in_the_paycheck_before(self, app, seed_user, paychecks):
        """The envelope still waits on the card in front of them."""
        groceries, _made = _groceries(seed_user, paychecks.now)
        companion = sign_in_seed_companion(app)

        answer = companion.post(f"/transactions/{groceries.id}/entries?host=tp", data={
            **_companions_card(companion, groceries, paychecks.now),
            "amount": "60.00", "direction": "charge", "description": "Shop",
            "purchased_on": _the_day_before(paychecks.now).isoformat(),
        })

        assert answer.status_code == 200
        assert "HX-Trigger" not in answer.headers
        assert "$140.00" in answer.get_data(as_text=True), "200.00 less the 60.00"

    def test_closed_and_reopened(self, app, seed_user, paychecks):
        """All of it was bought in the paycheck before, where its card goes and comes back from."""
        groceries, _made = _groceries(
            seed_user, paychecks.now, ("60.00", _the_day_before(paychecks.now)),
        )
        companion = sign_in_seed_companion(app)

        closed = companion.post(f"/transactions/{groceries.id}/close", data={
            **_companions_card(companion, groceries, paychecks.now),
            "plan": "200.00", "spent": "60.00",
        })

        assert closed.status_code == 200
        assert closed.headers["HX-Trigger"] == "gridRefresh"
        db.session.expire_all()
        reopened = companion.post(f"/transactions/{groceries.id}/reopen", data={
            **_companions_card(companion, groceries, paychecks.before),
            "version_id": groceries.version_id,
        })
        assert reopened.status_code == 200
        assert "HX-Trigger" not in reopened.headers, "what was bought is still on that card"

    def test_a_bill_paid_early(self, app, seed_user, paychecks):
        """Marked paid today on the next paycheck's page, it leaves that page."""
        bill = _bill(seed_user, paychecks.after)
        companion = sign_in_seed_companion(app)

        answer = companion.post(
            f"/transactions/{bill.id}/mark-done",
            data=_companions_card(companion, bill, paychecks.after),
        )

        assert answer.status_code == 200
        assert answer.headers["HX-Trigger"] == "gridRefresh"
