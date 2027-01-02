"""An envelope's list has a heading for each paycheck it was bought from in (ruling#8058).

A purchase counts in the paycheck holding the day it was made (ruling#7991), so one envelope's
can show in several cells of the grid while its page lists them all, whichever cell it was
opened from.  Each heading says what its paycheck's own cell says was spent.

**The example**: Groceries, $300.00, planned for the paycheck holding today and seen by a
companion.  $40.00 at Kroger and then $25.50 at Aldi were bought in the paycheck before, and
$12.00 at Publix on this one's payday: 40 + 25.50 = $65.50 there, $12.00 here.
"""

from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from tests._another_paycheck import recorded_money_counts_one_paycheck_on
from tests._events import Event, bought, purchases_of
from tests._grid_reads import by_id, shown_in_each_paycheck
from tests._purchase_list import list_lines, list_page, list_url
from tests._statement_forms import form_fields
from tests._test_helpers import generate_row_of, make_expense_template
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


class _World(NamedTuple):
    """The example: the envelope, the two paychecks with the one after them, and Publix's."""

    groceries: Transaction
    before: PayPeriod
    now: PayPeriod
    after: PayPeriod
    publix: Event


@pytest.fixture(name="world")
def _world(seed_user, seed_periods_today):
    """The example, bought from in two paychecks."""
    before, now, after = seed_periods_today[_NOW - 1:_NOW + 2]
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="300.00", name="Groceries", is_envelope=True,
            companion_visible=True,
        ), now,
    )
    bought(row, Decimal("40.00"), before.start_date, description="Kroger")
    bought(row, Decimal("25.50"), before.start_date + timedelta(days=1), description="Aldi")
    publix = bought(row, Decimal("12.00"), now.start_date, description="Publix")
    db.session.commit()
    return _World(row, before, now, after, publix)


def _day(day):
    """*day* as the owner's window writes it, and a heading everywhere: Dec 3."""
    return f"{day:%b} {day.day}"


def _headed(paycheck, spent):
    """The heading of *paycheck*'s purchases, which come to *spent*."""
    return f"{_day(paycheck.start_date)} paycheck {spent}"


def _said_in(page, world):
    """What each line of the owner's list on *page* says, in order."""
    return list_lines(dict(by_id(parsed(page)))[f"entry-list-{world.groceries.id}"])


def _window(client, world, paycheck):
    """What the list says in the window *paycheck*'s cell opens."""
    answer = client.get(
        f"/transactions/{world.groceries.id}/full-edit?shown_in={paycheck.id}",
    )
    assert answer.status_code == 200
    return _said_in(answer.get_data(as_text=True), world)


def _as_bought(world):
    """What the owner's list says of the example: the newest paycheck and purchase first."""
    bought_first = world.before.start_date
    return [
        _headed(world.now, "$12.00"),
        f"Publix {_day(world.now.start_date)} $12.00",
        _headed(world.before, "$65.50"),
        f"Aldi {_day(bought_first + timedelta(days=1))} $25.50",
        f"Kroger {_day(bought_first)} $40.00",
    ]


class TestTheOwnersWindow:
    """The list in the window a cell of the grid opens."""

    def test_it_is_one_list_from_either_cell(self, auth_client, world):
        """Opened in the paycheck before or in this one: both headings, each over its own."""
        assert _window(auth_client, world, world.before) == _as_bought(world)
        assert _window(auth_client, world, world.now) == _as_bought(world)

    def test_each_total_is_what_that_paychecks_cell_says(self, auth_client, world):
        """$65.50 in the cell before; $12.00 of the 300 - 65.50 = $234.50 left for this one."""
        cells = shown_in_each_paycheck(auth_client, "?periods=2&offset=-1")

        [before], [now] = cells[world.before.id], cells[world.now.id]
        assert before.startswith("Groceries: $65.50 -- Paid")
        assert now.startswith("Groceries: $12.00 / $234.50 -- ")

    def test_bought_from_in_one_paycheck_it_has_the_one_heading(self, auth_client, world):
        """With Publix's gone all of it is in the paycheck before: Bought so far, and no day."""
        answer = auth_client.delete(
            f"/transactions/{world.groceries.id}/entries/{world.publix.ref}?version_id=1",
        )
        assert answer.status_code == 200

        headed, *_purchases = _window(auth_client, world, world.now)

        assert headed == "Bought so far $65.50"

    def test_a_corrected_day_moves_a_purchase_under_the_other_heading(self, auth_client, world):
        """Publix's was the day before the payday: 65.50 + 12 = $77.50 there, and one heading."""
        door = f"/transactions/{world.groceries.id}/entries/{world.publix.ref}"
        opened = auth_client.get(
            f"/transactions/{world.groceries.id}/entries?editing={world.publix.ref}",
        ).get_data(as_text=True)
        the_day_before = world.now.start_date - timedelta(days=1)
        typed = dict(form_fields(opened, door, attribute="hx-patch"))
        assert typed["purchased_on"] == world.now.start_date.isoformat()
        typed["purchased_on"] = the_day_before.isoformat()

        answer = auth_client.patch(door, data=typed)

        assert answer.status_code == 200
        assert {one.happened_on for one in purchases_of(world.groceries)} == {
            world.before.start_date, world.before.start_date + timedelta(days=1), the_day_before,
        }
        assert _said_in(answer.get_data(as_text=True), world)[:2] == [
            "Bought so far $77.50", f"Publix {_day(the_day_before)} $12.00",
        ]

    def test_it_asks_the_rule_the_cells_ask(self, monkeypatch, auth_client, world):
        """The money counted a paycheck on: each heading names the one after its own."""
        recorded_money_counts_one_paycheck_on(monkeypatch, world.groceries.user_id)

        said = _window(auth_client, world, world.now)

        assert [said[0], said[2]] == [
            _headed(world.after, "$12.00"), _headed(world.now, "$65.50"),
        ]


def test_a_companions_card_has_the_same_headings_oldest_first(companion_client, world):
    """The card lists its purchases as they were made, and each heading's total is the same."""
    first = world.before.start_date

    said = list_lines(list_page(companion_client, list_url(world.groceries)))

    assert said == [
        _headed(world.before, "$65.50"),
        f"Kroger $40.00 {first:%m/%d} Still outstanding",
        f"Aldi $25.50 {first + timedelta(days=1):%m/%d} Still outstanding",
        _headed(world.now, "$12.00"),
        f"Publix $12.00 {world.now.start_date:%m/%d} Still outstanding",
    ]
