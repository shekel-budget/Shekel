"""Every page draws an item in the paycheck it is in, and its money in the one it counts in.

Both are the paycheck the item was planned for on every row here (step#6533), so a page that read
the planned one would look right.  Each case moves one rule, or both, a paycheck on
(:mod:`tests._another_paycheck`) and reads a page as its owner or a companion of theirs opens it.

**The example**: a paycheck holding today with Rent, $1,200.00 and not paid; Internet, $60.00 and
paid; and Groceries, a $100.00 envelope with $40.00 bought from it today.  All three are due on
that paycheck's payday, and a companion sees them.
"""

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._another_paycheck import (
    everything_is_one_paycheck_on,
    recorded_money_counts_one_paycheck_on,
    unpaid_items_wait_one_paycheck,
)
from tests._cards import add_card, add_savings
from tests._empty import EMPTY_LIST
from tests._events import bought, paid, paid_in_part
from tests._purchase_list import list_url
from tests._reconcile_ticks import panel_typed_for
from tests._test_helpers import (
    create_transfer,
    generate_row_of,
    make_expense_template,
    outstanding_set_of,
    transfer_amount,
)
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


@dataclass(frozen=True)
class _World:
    """The example: its owner, its three rows, and today's paycheck with the two after it."""

    owner_id: int
    rent: Transaction
    internet: Transaction
    groceries: Transaction
    now: int
    after: int
    then: int

    @property
    def names(self):
        """Each row's name, by its id."""
        return {row.id: row.name for row in (self.rent, self.internet, self.groceries)}

    @property
    def paychecks(self):
        """The paychecks, by the word a case calls each."""
        return {"now": self.now, "after": self.after, "then": self.then}


def _planned(seed_user, period, name, amount, *, is_envelope=False):
    """Return *period*'s row of a new repeating item on checking, which a companion sees."""
    return generate_row_of(
        make_expense_template(
            db.session, seed_user, amount=amount, name=name, is_envelope=is_envelope,
            companion_visible=True,
        ), period,
    )


@pytest.fixture(name="world")
def _world(seed_user, seed_periods_today):
    """The example, in the paycheck holding today."""
    now, after, then = seed_periods_today[_NOW:_NOW + 3]
    rent = _planned(seed_user, now, "Rent", "1200.00")
    internet = _planned(seed_user, now, "Internet", "60.00")
    groceries = _planned(seed_user, now, "Groceries", "100.00", is_envelope=True)
    paid(internet, on=now.start_date)
    bought(groceries, Decimal("40.00"), display_today())
    db.session.commit()
    return _World(
        seed_user["user"].id, rent, internet, groceries, now.id, after.id, then.id,
    )


#: A row's cell, by its item and the paycheck whose column it stands in.
_CELL = re.compile(r"txn-cell-(?P<row>\d+)-(?P<paycheck>\d+)")


def _html(client, url, headers=None):
    """Return the page at *url*, or the part of one that a page asks for with *headers*."""
    answer = client.get(url, headers=headers)
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return answer.get_data(as_text=True)


def _pulse(client):
    """Return the part of the dashboard holding what is still due, as its page asks for it."""
    return _html(client, "/dashboard/pulse", headers={"HX-Request": "true"})


def _desktop(client, world):
    """Return the grid's table as ``{(item, column): what its cell says}``, today's column 0.

    What it says is the label a screen reader reads, which names the day it is due, and then
    what it draws.
    """
    said = {}
    for row in _every(parsed(_html(client, "/grid?periods=2")), "tr"):
        for column, cell in enumerate(held for held in row.children if held.tag == "td"):
            for held in cell.children:
                named = _CELL.fullmatch(held.attributes.get("id") or "")
                if named and int(named["row"]) in world.names:
                    [opener] = [
                        one for one in _every(held, "span")
                        if "txn-open" in (one.attributes.get("class") or "").split()
                    ]
                    said[world.names[int(named["row"])], column] = (
                        f"{opener.attributes['aria-label']} | {held.text()}"
                    )
    return said


def _every(element, *tags):
    """Yield every element of *tags* at any depth inside *element*, in page order."""
    for child in element.children:
        if child.tag in tags:
            yield child
        yield from _every(child, *tags)


def _phone(client, world, url):
    """Return which of the example's cards the phone page at *url* holds, in name order."""
    page = _html(client, url)
    return sorted(
        name for row_id, name in world.names.items()
        if f'id="card-tp-{row_id}"' in page or f'id="card-{row_id}"' in page
    )


def _card_line(client, row, url):
    """Return what the line of *row*'s card says on the phone page at *url*."""
    [line] = [
        held for held in _every(parsed(_html(client, url)), "li")
        if held.attributes.get("id") == f"card-heading-tp-{row.id}"
    ]
    return line.text()


def _plan_tab(client, world):
    """Return what the phone's Plan tab lists in each paycheck of the example."""
    lists = {
        element.attributes["id"]: element.text()
        for element in _every(parsed(_html(client, "/grid")), "div")
        if (element.attributes.get("id") or "").startswith("plan-period-")
    }
    return {
        word: sorted(name for name in world.names.values() if name in lists[f"plan-period-{one}"])
        for word, one in world.paychecks.items()
    }


class TestEverythingAPaycheckOn:
    """What is unpaid waits in the next paycheck, and what is recorded counts there."""

    def test_the_grids_table(self, monkeypatch, auth_client, world):
        """All three stand in the next column, each saying the due day its new column is not.

        In their planned column none says one, since each is due on its payday.
        """
        due = world.rent.due_date
        caption = f" -- due {due.month}/{due.day}"
        before = _desktop(auth_client, world)

        everything_is_one_paycheck_on(monkeypatch, world.owner_id)
        moved = _desktop(auth_client, world)

        assert sorted(before) == [("Groceries", 0), ("Internet", 0), ("Rent", 0)]
        assert [said for said in before.values() if caption in said] == EMPTY_LIST
        assert [said for said in moved.values() if caption not in said] == EMPTY_LIST
        assert sorted(moved) == [("Groceries", 1), ("Internet", 1), ("Rent", 1)]
        assert {key: said.replace(caption, "") for key, said in moved.items()} == {
            (name, 1): said for (name, _column), said in before.items()
        }

    def test_the_phones_page_and_its_plan(self, monkeypatch, auth_client, world):
        """This Period holds all three cards a paycheck later, and so does the Plan tab."""
        this_one, the_next = "/grid?periods=1", "/grid?periods=1&offset=1"
        every = ["Groceries", "Internet", "Rent"]
        assert _phone(auth_client, world, this_one) == every
        assert _plan_tab(auth_client, world) == {"now": every, "after": [], "then": []}

        everything_is_one_paycheck_on(monkeypatch, world.owner_id)

        assert _phone(auth_client, world, this_one) == EMPTY_LIST
        assert _phone(auth_client, world, the_next) == every
        assert _plan_tab(auth_client, world) == {"now": [], "after": every, "then": []}

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companions_page(self, monkeypatch, app, world):
        """The page of the next paycheck holds all three, and today's none."""
        companion = sign_in_seed_companion(app)
        every = ["Groceries", "Internet", "Rent"]
        assert _phone(companion, world, "/companion/") == every

        everything_is_one_paycheck_on(monkeypatch, world.owner_id)

        assert _phone(companion, world, "/companion/") == EMPTY_LIST
        assert _phone(companion, world, f"/companion/period/{world.after}") == every

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companions_list_of_what_is_coming(
        self, monkeypatch, app, seed_user, seed_periods_today, world,
    ):
        """What is unpaid in today's paycheck comes up in the next, beside that one's own.

        The next paycheck's Water comes up in it until then, and in the one after it since.
        """
        _planned(seed_user, seed_periods_today[_NOW + 1], "Water", "45.00")
        db.session.commit()
        companion = sign_in_seed_companion(app)
        now, after, then = seed_periods_today[_NOW:_NOW + 3]
        assert _coming(companion) == [(_heading(after), ["Water $45"])]

        everything_is_one_paycheck_on(monkeypatch, world.owner_id)

        # Internet is paid, so it is not to come.  Each says the day it is due, which is not
        # the payday it is under.
        assert _coming(companion) == [
            (_heading(after), [
                f"Groceries {_for_the_day(now)} $60 left of $100",
                f"Rent {_for_the_day(now)} $1,200",
            ]),
            (_heading(then), [f"Water {_for_the_day(after)} $45"]),
        ]

    def test_what_the_dashboard_says_is_still_due(self, monkeypatch, auth_client, world):
        """$1,200.00 of rent and the $60.00 left of $100.00: $1,260.00, now in the next one.

        The days drawn are today's paycheck's, so with nothing due in it they hold no bill.
        """
        before = _pulse(auth_client)
        everything_is_one_paycheck_on(monkeypatch, world.owner_id)
        moved = _pulse(auth_client)

        assert _still_due(before) == ("$1,260.00", "$0.00")
        assert _still_due(moved) == ("$0.00", "$1,260.00")
        assert "Rent" in before and "Groceries" in before
        assert "Rent" not in moved and "Groceries" not in moved

    def test_the_headings_of_the_reconcile_list(self, monkeypatch, seed_user, world):
        """Each block names the next paycheck: a bill, an open envelope and a transfer."""
        create_transfer(
            seed_user, seed_user["account"], add_savings(seed_user, "Car fund"),
            world.rent.pay_period, amount=Decimal("25.00"),
        )
        db.session.commit()

        assert _headings(seed_user) == {
            "Rent": world.now, "Groceries": world.now, "Transfer to Car fund": world.now,
        }

        everything_is_one_paycheck_on(monkeypatch, world.owner_id)

        assert _headings(seed_user) == {
            "Rent": world.after, "Groceries": world.after, "Transfer to Car fund": world.after,
        }


def _coming(client):
    """Return each paycheck a companion's list heads, and the items under it, in its order."""
    listed = []
    for held in _every(parsed(_html(client, "/companion/coming-up")), "h2", "a"):
        if "card-header" in held.classes:
            listed.append((held.text(), []))
        elif "list-group-item" in held.classes:
            listed[-1][1].append(held.text())
    return listed


def _heading(period):
    """Return what the companion's list heads *period* with."""
    return f"{period.start_date.strftime('%a, %b')} {period.start_date.day} paycheck"


def _for_the_day(period):
    """Return what that list says of an item due on *period*'s payday, under another's."""
    return f"for {period.start_date.strftime('%b')} {period.start_date.day}"


def _still_due(page):
    """Return what the dashboard's fragment says is still due: today's paycheck, then the next."""
    said = parsed(page).text()
    return (
        said.partition("Still due this period ")[2].split()[0],
        said.partition("next period ")[2].split()[0],
    )


def _headings(seed_user):
    """Return the paycheck each block of checking's list names, its balance typed for today."""
    offered = outstanding_set_of(panel_typed_for(seed_user, observed_on=display_today()))
    return {group.name: group.period.period_id for group in offered.groups}


class TestTheMoneyAlone:
    """What is recorded counts in the next paycheck; what is unpaid stays."""

    def test_the_grid_draws_an_open_envelope_in_both(self, monkeypatch, auth_client, world):
        """Groceries is open in today's column, and its $40 is in the next; so is Internet.

        Its $100.00 divides between the two: $40.00 paid in the one, drawn as anything paid is,
        and 100 - 40 = $60.00 still planned in the other.
        """
        recorded_money_counts_one_paycheck_on(monkeypatch, world.owner_id)
        moved = _desktop(auth_client, world)

        assert sorted(moved) == [
            ("Groceries", 0), ("Groceries", 1), ("Internet", 1), ("Rent", 0),
        ]
        assert moved["Groceries", 0].startswith("Groceries: $60.00 -- Projected | $60")
        assert moved["Groceries", 1].startswith("Groceries: $40.00 -- Paid -- due ")
        assert moved["Groceries", 1].endswith(" | $40 ✓")

    def test_the_phone_draws_it_so_too(self, monkeypatch, auth_client, world):
        """The card of each paycheck, and the Plan tab's line under each."""
        recorded_money_counts_one_paycheck_on(monkeypatch, world.owner_id)
        this_one, the_next = (
            _card_line(auth_client, world.groceries, f"/grid?periods=1&offset={offset}")
            for offset in (0, 1)
        )
        planned = {
            element.attributes["id"]: element.text()
            for element in _every(parsed(_html(auth_client, "/grid")), "div")
            if (element.attributes.get("id") or "").startswith("plan-period-")
        }

        assert (this_one, the_next) == ("Groceries $60", "Groceries ✓ $40")
        assert this_one in planned[f"plan-period-{world.now}"]
        assert the_next in planned[f"plan-period-{world.after}"]

    def test_only_what_waits_can_be_paid(self, monkeypatch, auth_client, seed_user, world):
        """$70.00 of $120.00 Electric was paid: Paid and Credit are on the $50.00 alone."""
        add_card(seed_user)
        electric = _planned(seed_user, world.rent.pay_period, "Electric", "120.00")
        paid_in_part(electric, Decimal("70.00"), on=world.rent.pay_period.start_date)
        db.session.commit()

        recorded_money_counts_one_paycheck_on(monkeypatch, world.owner_id)

        offered = {
            paycheck: (
                cell.text().split()[0], "paybtn" in drawn, "data-can-credit" in drawn,
            )
            for paycheck in (world.now, world.after)
            for drawn in [_html(
                auth_client, f"/transactions/{electric.id}/cell?shown_in={paycheck}",
            )]
            for cell in [parsed(drawn)]
        }
        assert offered == {
            world.now: ("$50", True, True), world.after: ("$70", False, False),
        }

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companions_page_holds_only_what_is_in_its_paycheck(self, monkeypatch, app, world):
        """The database finds more than a page's own (``may_count_in``), and it leaves the rest.

        Asked for today's paycheck it finds Internet too, whose money counts in the next.
        """
        companion = sign_in_seed_companion(app)

        recorded_money_counts_one_paycheck_on(monkeypatch, world.owner_id)

        assert _phone(companion, world, "/companion/") == ["Groceries", "Rent"]
        assert _phone(companion, world, f"/companion/period/{world.after}") == [
            "Groceries", "Internet",
        ]

    @pytest.mark.usefixtures("seed_companion", "world")
    def test_what_is_coming_is_what_is_still_unpaid(
        self, monkeypatch, app, seed_user, seed_periods_today,
    ):
        """The next paycheck's Snacks, $30.00 with $12.00 bought already, comes up in it alone.

        Its $12.00 was bought in today's, and leaves 30 - 12 = $18.00 of it planned there.  Were
        the $12.00 counted in the paycheck after today's, where Snacks is planned, the line would
        say so: it is what is left of the whole, and no second line of it comes up.
        """
        after = seed_periods_today[_NOW + 1]
        bought(
            _planned(seed_user, after, "Snacks", "30.00", is_envelope=True),
            Decimal("12.00"), display_today(),
        )
        db.session.commit()
        companion = sign_in_seed_companion(app)
        assert _coming(companion) == [(_heading(after), ["Snacks $18"])]

        recorded_money_counts_one_paycheck_on(monkeypatch, seed_user["user"].id)

        assert _coming(companion) == [(_heading(after), ["Snacks $18 left of $30"])]

    def test_a_paid_envelopes_purchase_is_headed_by_where_it_counts(
        self, monkeypatch, seed_user, world,
    ):
        """Closed, Groceries waits nowhere: its $40.00 the bank has not shown names its own.

        Rent is unpaid, so its heading is not this rule's to move.
        """
        paid(world.groceries)
        db.session.commit()
        assert _headings(seed_user) == {"Rent": world.now, "Groceries": world.now}

        recorded_money_counts_one_paycheck_on(monkeypatch, world.owner_id)

        assert _headings(seed_user) == {"Rent": world.now, "Groceries": world.after}


class TestWhatIsUnpaidAlone:
    """What is unpaid waits in the next paycheck; what is recorded stays."""

    def test_the_grid_leaves_what_was_bought(self, monkeypatch, auth_client, world):
        """Rent and the $60 open of Groceries wait; its $40 and Internet are where they were."""
        unpaid_items_wait_one_paycheck(monkeypatch, world.owner_id)
        moved = _desktop(auth_client, world)

        assert sorted(moved) == [
            ("Groceries", 0), ("Groceries", 1), ("Internet", 0), ("Rent", 1),
        ]
        assert moved["Groceries", 0] == "Groceries: $40.00 -- Paid | $40 ✓"
        assert moved["Groceries", 1].startswith("Groceries: $60.00 -- Projected -- due ")

    def test_what_the_dashboard_says_is_still_due(self, monkeypatch, auth_client, world):
        """What is left waits whole: $1,200.00 and $60.00, wherever the $40.00 counts."""
        unpaid_items_wait_one_paycheck(monkeypatch, world.owner_id)

        assert _still_due(_pulse(auth_client)) == ("$0.00", "$1,260.00")


class TestOneItemDrawnAlone:
    """What a press sends back is drawn by the same function as the page."""

    def test_a_cell_says_its_due_day_in_the_column_it_is_in(
        self, monkeypatch, auth_client, world,
    ):
        """Rent's cell says no due day in its own paycheck, and says it in the next."""
        due = world.rent.due_date
        caption = f" -- due {due.month}/{due.day}\""
        url = f"/transactions/{world.rent.id}/cell"
        assert caption not in _html(auth_client, url)

        unpaid_items_wait_one_paycheck(monkeypatch, world.owner_id)

        assert caption in _html(auth_client, url)

    def test_a_transfers_side_just_paid_says_it_too(
        self, monkeypatch, auth_client, seed_user, world,
    ):
        """Mark Paid sends back checking's side of a transfer, in the column its money counts in.

        Each is dated on its payday, so its own paycheck's column says no day.
        """
        checking, savings = seed_user["account"], add_savings(seed_user)
        due = world.rent.due_date
        first, second = (
            create_transfer(
                seed_user, checking, savings, world.rent.pay_period, due_date=due,
                amount=Decimal(amount),
            ) for amount in ("100.00", "101.00")
        )
        db.session.commit()

        def says_a_day(moved):
            """Press Mark Paid on *moved*'s cell, and say whether what comes back names its day."""
            answer = auth_client.post(
                f"/transfers/instance/{moved.id}/mark-done",
                data={"leg_account_id": checking.id}, headers={"HX-Request": "true"},
            )
            assert answer.status_code == 200
            cell = answer.get_data(as_text=True)
            assert f"${transfer_amount(moved):.0f}" in cell
            return f" -- due {due.month}/{due.day}\"" in cell

        assert not says_a_day(first)

        recorded_money_counts_one_paycheck_on(monkeypatch, world.owner_id)

        assert says_a_day(second)

    def test_an_envelopes_window_is_the_whole_of_it_from_either_paycheck(
        self, monkeypatch, auth_client, world,
    ):
        """Opened where it waits or where its $40.00 counts: that purchase, and $60.00 left."""
        def says(paycheck):
            """Return what the window opened from *paycheck*'s cell says of its money."""
            window = parsed(_html(
                auth_client, f"/transactions/{world.groceries.id}/full-edit?shown_in={paycheck}",
            ))
            [amount] = [
                held for held in _every(window, "div") if "item-window__amount" in held.classes
            ]
            [bought_from_it] = [
                held for held in _every(window, "div")
                if held.attributes.get("id") == f"purchases-{world.groceries.id}"
            ]
            return amount.text(), "Bought so far $40.00" in bought_from_it.text()

        assert says(world.now) == ("$60.00 left of $100.00", True)

        recorded_money_counts_one_paycheck_on(monkeypatch, world.owner_id)

        assert says(world.now) == says(world.after) == ("$60.00 left of $100.00", True)


def test_a_purchase_is_marked_by_the_paycheck_its_envelope_was_planned_for(
    monkeypatch, auth_client, world,
):
    """A purchase made the day before the payday is marked outside, wherever the envelope is.

    The mark asks whether a purchase was made in the paycheck its envelope was planned for, a
    typing slip it warns of, so moving the envelope marks nothing and unmarks nothing.
    """
    early = world.groceries.pay_period.start_date - timedelta(days=1)
    bought(world.groceries, Decimal("5.00"), early)
    db.session.commit()
    before = _html(auth_client, list_url(world.groceries))

    everything_is_one_paycheck_on(monkeypatch, world.owner_id)

    assert _html(auth_client, list_url(world.groceries)) == before
