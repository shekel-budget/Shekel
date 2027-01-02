"""
Shekel Budget App -- a phone's grid shows a change everywhere it draws it (step#4866)

A phone draws one item in several places: its row, its paycheck's totals, and its line and
every later balance on the Plan tab.  After a change ``GET /grid/phone`` draws them all again,
and what it draws must be what loading the page again would draw.  So each case here presses
what the row's own window draws (step#7758), asks the page's own address for the read, and
holds the two answers to each other element by element.

The figures are by hand.  Checking holds $1,000.00.  This paycheck takes in a $500.00
paycheck and plans Groceries at $200.00 (an envelope), Water at $61.00 and $50.00 moved to
savings, so it ends at 1,000 + 500 - 200 - 61 - 50 = $1,189.00.  A $75.00 restaurant is on
the card, and the next paycheck pays it, ending at 1,189 - 75 = $1,114.00.
"""

from decimal import Decimal
from typing import NamedTuple

import pytest
from flask.testing import FlaskClient

from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests._cards import add_savings, payoffs_around_a_charge
from tests._events import event_of
from tests._form_controls import press, rendered_form_choices, rendered_form_controls
from tests._grid_reads import by_id, grid_page, phone_id, read_address, read_again, whole
from tests._popups import bills_popup
from tests._test_helpers import (
    add_txn,
    create_envelope_txn,
    create_transfer,
    current_pay_period,
)
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed

#: What the ids of the pieces the read puts back begin with.
_PIECES = (
    "card-heading-tp-", "mobile-tp-summary-", "mobile-tp-income-total-",
    "mobile-tp-expense-total-",
)


class _World(NamedTuple):
    """The ids a case presses, and the two paychecks it reads.

    Attributes:
        groceries: What the ids of the envelope's row end with.
        water: The bill's.
        savings: The transfer's, seen from checking.
    """

    client: FlaskClient
    card: int
    groceries_id: int
    water_id: int
    groceries: str
    water: str
    savings: str
    this_paycheck: int
    next_paycheck: int


@pytest.fixture(name="world")
def _world(auth_client, seed_user, seed_periods_today):
    """The paycheck of the module's docstring, with a cancelled Gym beside the rest."""
    card, payoffs = payoffs_around_a_charge(
        auth_client, seed_user, seed_periods_today,
    )
    now = current_pay_period(seed_user["user"].id)
    add_txn(db.session, seed_user, now, "Paycheck", "500.00", is_income=True)
    add_txn(
        db.session, seed_user, now, "Gym", "20.00",
        status_enum=StatusEnum.CANCELLED,
    )
    groceries = create_envelope_txn(
        seed_user, db.session, now, "Groceries", "200.00",
    )
    water = add_txn(db.session, seed_user, now, "Water", "61.00")
    transfer = create_transfer(
        seed_user, seed_user["account"], add_savings(seed_user), now,
        Decimal("50.00"),
    )
    db.session.commit()
    return _World(
        client=auth_client, card=card.id, groceries_id=groceries.id,
        water_id=water.id,
        groceries=phone_id(groceries).removeprefix("card-"),
        water=phone_id(water).removeprefix("card-"),
        savings=f"tp-xfer-{transfer.id}-{seed_user['account'].id}",
        this_paycheck=now.id, next_paycheck=payoffs[1].pay_period_id,
    )


# ── Reading the page and its read ───────────────────────────────────


def _shown(html):
    """What *html* draws of a phone's figures: each piece by its id, and the Plan tab."""
    named = dict(by_id(parsed(html)))
    return {
        name: whole(element) for name, element in named.items()
        if name.startswith(_PIECES) or name == "plan-accordion"
    }


def _read(client, page):
    """What the page's own read answers with, asked for at the address *page* gives it."""
    answer = read_again(client, read_address(page, "phone-read"))
    assert answer.status_code == 200
    return answer.get_data(as_text=True)


def _says(html, name):
    """The words of the element of *html* with the id *name*."""
    return dict(by_id(parsed(html)))[name].text()


# ── Pressing what the row's window draws ────────────────────────────


def _pay_the_bill(world):
    """Press Paid in Water's window."""
    window = bills_popup(world.client, db.session.get(Transaction, world.water_id))
    return press(window, "Paid from Checking").send(world.client)


def _save_the_bill(world):
    """Type $64.12 over Water's $61.00 in its window, and save the plan alone."""
    window = bills_popup(world.client, db.session.get(Transaction, world.water_id))
    return press(window, "Only change the plan", estimated_amount="64.12").send(world.client)


def _transfers_window(world):
    """The savings transfer's window, asked for as its row asks."""
    row = dict(by_id(parsed(grid_page(world.client))))[f"card-heading-{world.savings}"]
    drawn = world.client.get(
        f"/transfers/{row.attributes['data-xfer-id']}/full-edit",
        query_string={"leg_account_id": row.attributes["data-leg-account-id"]},
    )
    assert drawn.status_code == 200
    return drawn.get_data(as_text=True)


def _save_the_transfer(world):
    """Type $60.00 over its $50.00, and save the plan alone."""
    return press(
        _transfers_window(world), "Only change the plan", amount="60.00",
    ).send(world.client)


def _buy(amount, on_card=False):
    """Add a purchase of *amount* in the Groceries window, on the card where *on_card*."""
    def add(world):
        """Send what the window's own form holds, with the amount and a store typed."""
        address = f"/transactions/{world.groceries_id}/entries"
        window = bills_popup(world.client, db.session.get(Transaction, world.groceries_id))
        assert f'hx-post="{address}"' in window
        form = _form(window, f"buy-{world.groceries_id}")
        typed = {"amount": amount, "description": "Store"}
        if on_card:
            assert str(world.card) in rendered_form_choices(form, None)["account_id"]
            typed["account_id"] = str(world.card)
        return world.client.post(address, data={**rendered_form_controls(form, None), **typed})
    return add


def _form(page, form_id):
    """The one form of *page* with the id *form_id*."""
    start = page.rindex("<form", 0, page.index(f'id="{form_id}"'))
    return page[start:page.index("</form>", start) + len("</form>")]


def _the_purchase(world):
    """The id of the one purchase of Groceries."""
    return event_of(db.session.get(Transaction, world.groceries_id)).ref


def _change_the_purchase_to(amount):
    """Edit the one purchase of Groceries to *amount*, in the window."""
    def change(world):
        """Press the purchase's line, and save what opens with the amount typed over."""
        lists = f"/transactions/{world.groceries_id}/entries"
        bought = _the_purchase(world)
        opened = world.client.get(f"{lists}?editing={bought}").get_data(as_text=True)
        assert f'hx-patch="{lists}/{bought}"' in opened
        return world.client.patch(f"{lists}/{bought}", data={
            **rendered_form_controls(_form(opened, f"purchase-{bought}-form"), None),
            "amount": amount,
        })
    return change


def _delete_the_purchase(world):
    """Press Delete in the one purchase of Groceries, opened."""
    lists = f"/transactions/{world.groceries_id}/entries"
    bought = _the_purchase(world)
    opened = world.client.get(f"{lists}?editing={bought}").get_data(as_text=True)
    assert f'hx-delete="{lists}/{bought}"' in opened
    return world.client.delete(f"{lists}/{bought}")


class TestTheReadSaysWhatThePageSays:
    """After each change a row's window can make, every place the phone draws it."""

    @pytest.mark.parametrize(("already", "change", "item", "heading", "this_ends", "next_ends"), [
        # Paid at what was planned: the balances stand, and the line has its tick.
        pytest.param(
            None, _pay_the_bill, "water", "Water ✓ $61", "$1,189.00", "$1,114.00",
            id="a bill paid",
        ),
        # $3.12 more than planned: 1,189 - 3.12, and every balance after it.
        pytest.param(
            None, _save_the_bill, "water", "Water $64", "$1,185.88", "$1,110.88",
            id="a bill planned at more",
        ),
        # $10.00 more: 1,189 - 10.
        pytest.param(
            None, _save_the_transfer, "savings", "Savings $60", "$1,179.00", "$1,104.00",
            id="a transfer planned at more",
        ),
        # $30.00 over: 1,189 - 30, and every balance after it.
        pytest.param(
            None, _buy("230.00"), "groceries", "Groceries $230 / $200", "$1,159.00", "$1,084.00",
            id="a purchase past the budget",
        ),
        pytest.param(
            _buy("230.00"), _change_the_purchase_to("80.00"),
            "groceries", "Groceries $80 / $200", "$1,189.00", "$1,114.00",
            id="a purchase edited",
        ),
        pytest.param(
            _buy("230.00"), _delete_the_purchase,
            "groceries", "Groceries $200", "$1,189.00", "$1,114.00",
            id="a purchase deleted",
        ),
        # $30.00 of the $200.00 leaves checking a paycheck later, with the card's $75.00:
        # 1,189 + 30 = 1,219, then 1,219 - 105.
        pytest.param(
            None, _buy("30.00", on_card=True),
            "groceries", "Groceries $30 / $200", "$1,219.00", "$1,114.00",
            id="a purchase on the card",
        ),
    ])
    def test_after_a_change(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, app, world, already, change, item, heading, this_ends, next_ends,
    ):
        """The read draws every piece the page would, and says the figures worked by hand.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (9/5) -- a case's
        press and what it must read, each named in its row above.
        """
        with app.app_context():
            if already is not None:
                assert already(world).status_code == 200
            before = grid_page(world.client)
            answer = change(world)
            assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
            assert answer.headers.get("HX-Trigger") == "balanceChanged"

            read = _read(world.client, before)
            page = grid_page(world.client)
        assert _shown(page) != _shown(before), "the change moved nothing, so this grades nothing"
        assert _shown(read) == _shown(page)

        assert _says(read, f"card-heading-{getattr(world, item)}") == heading
        assert f"{this_ends} Projected" in _says(read, f"plan-toggle-{world.this_paycheck}")
        assert f"{next_ends} Projected" in _says(read, f"plan-toggle-{world.next_paycheck}")
        assert f"Projected Balance {this_ends}" in _says(
            read, f"mobile-tp-summary-{world.this_paycheck}",
        )

    def test_a_transfer_paid_loads_the_page(self, app, world):
        """Its other side is another cell of a computer's table, so its door asks for the page.

        The page then says what was planned was paid: the balances stand.
        """
        with app.app_context():
            answer = press(_transfers_window(world), "Mark paid").send(world.client)
            assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
            assert answer.headers.get("HX-Trigger") == "gridRefresh"
            page = grid_page(world.client)
        assert _says(page, f"card-heading-{world.savings}") == "Savings ✓ $50"
        assert "$1,189.00 Projected" in _says(page, f"plan-toggle-{world.this_paycheck}")
        assert "$1,114.00 Projected" in _says(page, f"plan-toggle-{world.next_paycheck}")

    @pytest.mark.parametrize("seen", [
        "?periods=1&offset=1", "?periods=3&offset=2&show_all=1", "?account_id={card}",
        "?periods=1&offset=1&account_id={card}",
    ])
    def test_wherever_the_page_is(self, app, world, seen):
        """Another paycheck, or the card's own grid: the read is of what this page shows."""
        with app.app_context():
            page = grid_page(world.client, seen.format(card=world.card))
            assert _shown(_read(world.client, page)) == _shown(page)


class TestWhatTheReadLeavesAlone:
    """What stays where it is while the figures are drawn again."""

    def test_a_row_keeps_its_place_and_its_refusal(self, app, world):
        """The read draws the row's own line, never the wrapper that holds a refusal over it."""
        with app.app_context():
            page = grid_page(world.client)
            read = _read(world.client, page)
        for name in (world.groceries, world.water, world.savings):
            assert f'id="card-{name}"' in page
            assert f'id="card-{name}"' not in read
            assert f'id="card-heading-{name}"' in read

    def test_what_asks_for_it_is_in_nothing_it_draws_again(self, app, world):
        """An element its own answer replaces loses the change made while it was asking."""
        with app.app_context():
            named = dict(by_id(parsed(grid_page(world.client))))
        asks = named["phone-read"].attributes
        assert asks["hx-target"] == "#mobile-plan"
        assert asks["hx-sync"] == "this:replace"
        for name, element in named.items():
            if name.startswith(_PIECES) or name == "mobile-plan":
                assert "phone-read" not in dict(by_id(element)), name


class TestWhenThereIsNothingToDraw:
    """A read that cannot answer leaves the page as it is, and says nothing of why."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_no_paycheck_named(self, app, auth_client):
        """204, with nothing in it."""
        with app.app_context():
            answer = auth_client.get("/grid/phone")
        assert (answer.status_code, answer.data) == (204, b"")

    def test_no_paycheck_covers_today(self, app, auth_client, seed_periods):
        """The page is the one that says so, and it asks for no read."""
        with app.app_context():
            assert 'id="phone-read"' not in grid_page(auth_client)
            answer = auth_client.get(f"/grid/phone?period_id={seed_periods[0].id}")
        assert (answer.status_code, answer.data) == (204, b"")

    @pytest.mark.usefixtures("seed_periods_today", "seed_companion")
    def test_a_companion_is_not_answered(self, app, seed_periods_today):
        """The owner's figures are the owner's alone; the address is there for the owner."""
        period = seed_periods_today[4].id
        answer = sign_in_seed_companion(app).get(f"/grid/phone?period_id={period}")
        assert answer.status_code == 404
        assert answer.data != b""
