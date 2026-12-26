"""
Shekel Budget App -- a phone's grid shows a change everywhere it draws it (step#4866)

A phone draws one item in several places: its card, its paycheck's totals, and its line and
every later balance on the Plan tab.  After a change ``GET /grid/phone`` draws them all again,
and what it draws must be what loading the page again would draw.  So each case here presses
the page's own controls, asks the page's own address for the read, and holds the two answers
to each other element by element.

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
from tests._form_controls import rendered_form_controls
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
    "card-heading-tp-", "card-detail-tp-", "mobile-tp-summary-",
    "mobile-tp-income-total-", "mobile-tp-expense-total-",
)
#: Where a piece says it goes to its place by its id, which the page's own does not.
_BY_ITS_ID = "hx-swap-oob"


class _World(NamedTuple):
    """The ids a case presses, and the two paychecks it reads.

    Attributes:
        groceries: What the ids of the envelope's card end with.
        water: The bill's.
        savings: The transfer's, seen from checking.
    """

    client: FlaskClient
    card: int
    groceries_id: int
    water_id: int
    transfer_id: int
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
        water_id=water.id, transfer_id=transfer.id,
        groceries=f"tp-{groceries.id}", water=f"tp-{water.id}",
        savings=f"tp-xfer-{transfer.id}-{seed_user['account'].id}",
        this_paycheck=now.id, next_paycheck=payoffs[1].pay_period_id,
    )


# ── Reading the page and its read ───────────────────────────────────


def _by_id(element):
    """Yield every element inside *element* with an id, and the id."""
    for child in element.children:
        if child.attributes.get("id"):
            yield child.attributes["id"], child
        yield from _by_id(child)


def _whole(element):
    """All of *element*: its tag, attributes and what it holds, each run of space one space."""
    held = []
    for part in element.held:
        if isinstance(part, str):
            words = " ".join(part.split())
            if words:
                held.append(words)
        else:
            held.append(_whole(part))
    attributes = {
        name: value for name, value in element.attributes.items()
        if name != _BY_ITS_ID
    }
    return element.tag, attributes, held


def _shown(html):
    """What *html* draws of a phone's figures: each piece by its id, and the Plan tab."""
    named = dict(_by_id(parsed(html)))
    return {
        name: _whole(element) for name, element in named.items()
        if name.startswith(_PIECES) or name == "plan-accordion"
    }


def _page(client, query=""):
    """The grid's page as it loads."""
    answer = client.get(f"/grid{query}")
    assert answer.status_code == 200
    return answer.get_data(as_text=True)


def _read(client, page):
    """What the page's own read answers with, asked for at the address *page* gives it."""
    address = dict(_by_id(parsed(page)))["phone-read"].attributes["hx-get"]
    answer = client.get(address, headers={"HX-Request": "true"})
    assert answer.status_code == 200
    return answer.get_data(as_text=True)


def _says(html, name):
    """The words of the element of *html* with the id *name*."""
    return dict(_by_id(parsed(html)))[name].text()


# ── Pressing what the page draws ────────────────────────────────────


def _card(page, name):
    """The markup of one card of *page*, up to the next."""
    start = page.index(f'id="{name}"')
    end = page.find('class="mobile-card-wrapper"', start)
    return page[start:end if end != -1 else page.index('id="mobile-plan"', start)]


def _pay_the_bill(world, page):
    """Press Mark Paid on Water's card."""
    return _mark_paid(world, page, world.water, f"/transactions/{world.water_id}/mark-done")


def _pay_the_transfer(world, page):
    """Press Mark Paid on the savings transfer's card."""
    return _mark_paid(
        world, page, world.savings, f"/transfers/instance/{world.transfer_id}/mark-done",
    )


def _mark_paid(world, page, card, door):
    """Send what the one form of *card* holds to *door*, which it must post to."""
    markup = _card(page, f"card-{card}")
    assert f'hx-post="{door}"' in markup
    return world.client.post(door, data=rendered_form_controls(markup, None))


def _buy(amount, **ticked):
    """Add a purchase of *amount* in the Groceries card's own list."""
    def press(world, _page_before):
        """Send what the list's add form holds, with the amount and a store typed."""
        address = f"/transactions/{world.groceries_id}/entries?host=tp"
        form = world.client.get(address).get_data(as_text=True)
        return world.client.post(address, data={
            **rendered_form_controls(form, None),
            "amount": amount, "description": "Store", **ticked,
        })
    return press


def _the_purchase(world):
    """The id of the one purchase of Groceries."""
    return event_of(db.session.get(Transaction, world.groceries_id)).ref


def _change_the_purchase_to(amount):
    """Edit the one purchase of Groceries to *amount*, in the card's own list."""
    def press(world, _page_before):
        """Open the purchase's edit row, and save it with the amount typed over."""
        lists = f"/transactions/{world.groceries_id}/entries"
        bought = _the_purchase(world)
        form = world.client.get(f"{lists}?host=tp&editing={bought}").get_data(as_text=True)
        edit = form[form.index("hx-patch="):]
        return world.client.patch(f"{lists}/{bought}?host=tp", data={
            **rendered_form_controls(f"<form {edit[:edit.index('</form>')]}</form>", None),
            "amount": amount,
        })
    return press


def _delete_the_purchase(world, _page_before):
    """Press the X beside the one purchase of Groceries."""
    bought = _the_purchase(world)
    return world.client.delete(
        f"/transactions/{world.groceries_id}/entries/{bought}?host=tp",
    )


class TestTheReadSaysWhatThePageSays:
    """After each change a card can make, every place the phone draws it."""

    @pytest.mark.parametrize(("already", "change", "item", "heading", "this_ends", "next_ends"), [
        # Paid at what was planned: the balances stand, and the line has its tick.
        pytest.param(
            None, _pay_the_bill, "water", "Water ✓ $61", "$1,189.00", "$1,114.00",
            id="a bill paid",
        ),
        pytest.param(
            None, _pay_the_transfer, "savings", "Savings ✓ $50", "$1,189.00", "$1,114.00",
            id="a transfer paid",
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
            None, _buy("30.00", is_credit="true"),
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
                assert already(world, _page(world.client)).status_code == 200
            before = _page(world.client)
            answer = change(world, before)
            assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
            assert answer.headers.get("HX-Trigger") == "balanceChanged"

            read = _read(world.client, before)
            page = _page(world.client)
        assert _shown(page) != _shown(before), "the change moved nothing, so this grades nothing"
        assert _shown(read) == _shown(page)

        assert _says(read, f"card-heading-{getattr(world, item)}") == heading
        assert f"{this_ends} Projected" in _says(read, f"plan-toggle-{world.this_paycheck}")
        assert f"{next_ends} Projected" in _says(read, f"plan-toggle-{world.next_paycheck}")
        assert f"Projected Balance {this_ends}" in _says(
            read, f"mobile-tp-summary-{world.this_paycheck}",
        )

    @pytest.mark.parametrize("seen", [
        "?periods=1&offset=1", "?periods=3&offset=2&show_all=1", "?account_id={card}",
        "?periods=1&offset=1&account_id={card}",
    ])
    def test_wherever_the_page_is(self, app, world, seen):
        """Another paycheck, or the card's own grid: the read is of what this page shows."""
        with app.app_context():
            page = _page(world.client, seen.format(card=world.card))
            assert _shown(_read(world.client, page)) == _shown(page)


class TestWhatTheReadLeavesAlone:
    """A card may be open with a purchase half typed: nothing in the read is in its way."""

    def test_no_list_form_or_whole_card_is_in_it(self, app, world):
        """The page draws all three; the read, none."""
        with app.app_context():
            assert _buy("30.00")(world, None).status_code == 200
            page = _page(world.client)
            read = _read(world.client, page)
        for drawn in (f'id="entry-list-{world.groceries}"', f'id="card-{world.groceries}"',
                      f'id="card-expansion-{world.groceries}"', "<form", "hx-post="):
            assert drawn in page
            assert drawn not in read

    def test_what_asks_for_it_is_in_nothing_it_draws_again(self, app, world):
        """An element its own answer replaces loses the change made while it was asking."""
        with app.app_context():
            named = dict(_by_id(parsed(_page(world.client))))
        asks = named["phone-read"].attributes
        assert asks["hx-target"] == "#mobile-plan"
        assert asks["hx-sync"] == "this:replace"
        for name, element in named.items():
            if name.startswith(_PIECES) or name == "mobile-plan":
                assert "phone-read" not in dict(_by_id(element)), name


class TestWhenThereIsNothingToDraw:
    """A read that cannot answer leaves the page as it is, and says nothing of why."""

    def test_no_paycheck_named(self, app, auth_client, seed_user, seed_periods_today):
        """204, with nothing in it."""
        with app.app_context():
            answer = auth_client.get("/grid/phone")
        assert (answer.status_code, answer.data) == (204, b"")

    def test_no_paycheck_covers_today(self, app, auth_client, seed_user, seed_periods):
        """The page is the one that says so, and it asks for no read."""
        with app.app_context():
            assert 'id="phone-read"' not in _page(auth_client)
            answer = auth_client.get(f"/grid/phone?period_id={seed_periods[0].id}")
        assert (answer.status_code, answer.data) == (204, b"")

    def test_a_companion_is_not_answered(
        self, app, seed_user, seed_periods_today, seed_companion,
    ):
        """The owner's figures are the owner's alone; the address is there for the owner."""
        period = seed_periods_today[4].id
        answer = sign_in_seed_companion(app).get(f"/grid/phone?period_id={period}")
        assert answer.status_code == 404
        assert answer.data != b""
