"""Unplanned on the grid: its cell, its popup, a phone's card, and what a change draws again.

ruling#7572 (step#6129): the cell says what is left, a tap on it lists where the rest went,
and "Put $X back" closes it.  $350.00 is set aside in the running paycheck, and every figure
is worked by hand from that.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._carried_envelopes import envelope_item, press_carry_forward, spend_on_payday
from tests._events import paid, purchases_of
from tests._form_controls import press
from tests._grid_reads import by_id, grid_page, read_address, read_again, whole
from tests._popups import bills_popup
from tests._test_helpers import generate_row_of
from tests._unplanned import bought_once, set_aside
from tests.figures.page import parsed

_RUNNING = 4


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods_today):
    """The $350.00 set aside in the running paycheck."""
    _item, (row,) = set_aside(seed_user, seed_periods_today[_RUNNING])
    return row


def _groceries(seed_user, period):
    """An ordinary envelope of $100.00 in *period*, committed."""
    row = generate_row_of(envelope_item(seed_user, name="Groceries"), period)
    db.session.commit()
    return row


def _cell_id(row):
    """The id of *row*'s cell in its own paycheck."""
    return f"txn-cell-{row.id}-{row.pay_period_id}"


def _pieces(html):
    """``{id: element}`` of a page or of a read's answer."""
    return dict(by_id(parsed(html)))


def _classes(element):
    """Every CSS class inside *element*."""
    return {
        name for child in element.children for name in child.classes | _classes(child)
    }


def _ordered(seed_user, unplanned, amount):
    """An order of *amount*, bought whole, that comes out of the money *unplanned* holds."""
    return bought_once(seed_user, unplanned.pay_period, "Order", amount, planned=amount)


def _refunded(seed_user, unplanned):
    """$34.40 back for an order of an earlier paycheck, on a row of its own, committed."""
    paid(bought_once(seed_user, unplanned.pay_period, "Refund", "-34.40"))
    db.session.commit()


class TestItsCell:
    """What is left of how much, once anything has come out of it."""

    @pytest.mark.parametrize("used, says", [
        ((None, None), ("$350", "$350.00 left of $350.00")),
        # 350 - 80 = $270.00.
        ((None, "80.00"), ("$270 left of $350", "$270.00 left of $350.00")),
        # 350 - 20 - 80 = $250.00.
        (("20.00", "80.00"), ("$250 left of $350",
                              "$250.00 left of $350.00 -- $20.00 bought straight from it")),
        ((None, "350.00"), ("$0 left of $350", "$0.00 left of $350.00")),
        # 400 - 350 = $50.00 too much.
        ((None, "400.00"), ("$0 $50 over $350", "$50.00 over $350.00")),
    ])
    def test_while_it_is_open(self, auth_client, seed_user, unplanned, used, says):
        """Its words, and its title to the cent: *used* is bought straight, then ordered."""
        (straight, order), (words, title) = used, says
        if straight:
            spend_on_payday(unplanned, straight)
        if order:
            _ordered(seed_user, unplanned, order)

        page = grid_page(auth_client)

        assert _pieces(page)[_cell_id(unplanned)].text() == words
        assert f'title="{title} -- Projected"' in page

    def test_with_more_back_than_was_bought(self, auth_client, seed_user, unplanned):
        """A refund alone: 350 + 34.40 = $384.40."""
        _refunded(seed_user, unplanned)

        page = grid_page(auth_client)

        assert _pieces(page)[_cell_id(unplanned)].text() == "$384 left with refunds"
        assert 'title="$384.40 left of $350.00, with refunds -- Projected"' in page

    def test_once_it_is_closed(self, auth_client, seed_user, unplanned):
        """$20.00 is what it recorded, and 20 + 80 = $100.00 of it was used."""
        spend_on_payday(unplanned, "20.00")
        _ordered(seed_user, unplanned, "80.00")
        paid(unplanned)
        db.session.commit()

        cell = _pieces(grid_page(auth_client))[_cell_id(unplanned)]

        assert cell.text() == "$20 ✓ $100 of $350 used"

    def test_closed_after_more_came_back_than_was_bought(
        self, auth_client, seed_user, unplanned,
    ):
        """$34.40 back and nothing bought: it recorded nothing, and none of it was used."""
        _refunded(seed_user, unplanned)
        paid(unplanned)
        db.session.commit()

        page = grid_page(auth_client)

        assert _pieces(page)[_cell_id(unplanned)].text() == "$0 ✓ none of $350 used"
        assert 'title="none of $350.00 used -- Paid"' in page

    def test_it_has_no_one_click_tick(self, auth_client, seed_user, unplanned):
        """Paid would read as $350.00 spent.  Groceries, beside it, has its tick."""
        groceries = _groceries(seed_user, unplanned.pay_period)

        pieces = _pieces(grid_page(auth_client))

        assert "paybtn" in _classes(pieces[_cell_id(groceries)])
        assert "paybtn" not in _classes(pieces[_cell_id(unplanned)])


class TestAfterAChange:
    """A one-time expense moves what is left in a cell its own button knows nothing of."""

    @staticmethod
    def _read(client, page):
        """The pieces the page is given again after a change."""
        answer = read_again(client, read_address(page, "unplanned-read"))
        assert answer.status_code == 200
        return _pieces(answer.get_data(as_text=True))

    def test_the_cell_is_drawn_again_as_the_page_draws_it(self, auth_client, seed_user, unplanned):
        """The order is added after the page loaded: 350 - 80 = $270.00."""
        page = grid_page(auth_client)
        assert _pieces(page)[_cell_id(unplanned)].text() == "$350"
        _ordered(seed_user, unplanned, "80.00")

        again = self._read(auth_client, page)[_cell_id(unplanned)]

        assert again.text() == "$270 left of $350"
        assert again.attributes["hx-swap-oob"] == "true"
        assert whole(again) == whole(_pieces(grid_page(auth_client))[_cell_id(unplanned)])

    def test_every_one_the_page_shows_and_no_other(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Three columns are shown of the five paychecks that have one."""
        _item, rows = set_aside(seed_user, *seed_periods_today[3:8])

        drawn = self._read(auth_client, grid_page(auth_client, "?periods=3"))

        assert [name for name in drawn if name.startswith("txn-cell-")] == [
            _cell_id(row) for row in rows[1:4]
        ]

    def test_a_later_ones_cell_follows_what_was_carried_into_it(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Last paycheck's $350.00 went on into this one: an order found late takes from both.

        350 + 350 = $700.00 here, and $80.00 less of it once the order is filed there.
        """
        before, running = seed_periods_today[3:5]
        _item, (_last, now) = set_aside(
            seed_user, before, running, left_over=LeftoverAnswerEnum.CARRIES_OVER,
        )
        press_carry_forward(seed_user, before, running)
        page = grid_page(auth_client)
        assert _pieces(page)[_cell_id(now)].text() == "$700"

        bought_once(seed_user, before, "Order", "80.00", planned="80.00")

        assert self._read(auth_client, page)[_cell_id(now)].text() == "$620"

    def test_not_one_on_an_account_the_page_does_not_show(
        self, auth_client, seed_user, unplanned,
    ):
        """The grid of a savings account draws no cell for checking's, and is sent none."""
        savings = add_savings(seed_user)
        db.session.commit()
        page = grid_page(auth_client, f"?account_id={savings.id}")
        assert _cell_id(unplanned) not in page
        assert "unplanned-read" not in page

        address = read_address(grid_page(auth_client), "unplanned-read")
        answer = read_again(
            auth_client,
            address.replace(f"account_id={unplanned.account_id}", f"account_id={savings.id}"),
        )

        assert "txn-cell" not in answer.get_data(as_text=True)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_page_with_none_asks_for_nothing(self, auth_client):
        """An owner who sets nothing aside pays for no read."""
        assert "unplanned-read" not in grid_page(auth_client)

    def test_another_owners_paycheck_is_answered_nothing(
        self, auth_client, second_auth_client, unplanned,
    ):
        """The same address, asked by someone else."""
        address = read_address(grid_page(auth_client), "unplanned-read")
        assert _cell_id(unplanned) in read_again(auth_client, address).get_data(as_text=True)

        answer = read_again(second_auth_client, address)

        assert (answer.status_code, answer.data) == (204, b"")

    @pytest.mark.parametrize("left_off", ["period_id", "periods"])
    def test_an_address_that_names_no_columns_leaves_the_page_alone(
        self, auth_client, unplanned, left_off,
    ):
        """Without the first paycheck, or without how many."""
        asked = {"period_id": unplanned.pay_period_id, "periods": 3}
        del asked[left_off]

        answer = auth_client.get("/grid/unplanned", query_string=asked)

        assert (answer.status_code, answer.data) == (204, b"")


class TestItsPopup:
    """Where it went, over the box its amount is changed in."""

    @staticmethod
    def _panel(client, row):
        """The words of the part that says where the money went."""
        return _pieces(bills_popup(client, row))[f"unplanned-{row.id}"].text()

    def test_where_it_went(self, auth_client, seed_user, unplanned):
        """350 - 20 - 80 = $250.00, over the order it lists."""
        spend_on_payday(unplanned, "20.00")
        order = _ordered(seed_user, unplanned, "80.00")

        day = order.payday.strftime("%-m/%-d")
        assert self._panel(auth_client, unplanned) == (
            "Put $250.00 back Set aside $350.00 Came out of it $80.00 "
            f"Bought straight from it $20.00 Left $250.00 Came out of it Order {day} $80.00"
        )

    def test_more_than_was_set_aside(self, auth_client, seed_user, unplanned):
        """$400.00 of $350.00: nothing to put back, and what the other $50.00 did."""
        _ordered(seed_user, unplanned, "400.00")

        says = self._panel(auth_client, unplanned)

        assert "Over $50.00 Later balances fell by the $50.00 that $350.00 didn't cover." in says
        assert "back" not in says

    def test_the_seventh_and_on_are_behind_a_press(self, auth_client, seed_user, unplanned):
        """Eight orders: the six largest are drawn, and two wait."""
        for dollars in range(11, 19):
            bought_once(
                seed_user, unplanned.pay_period, f"Order {dollars}", f"{dollars}.00",
                planned=f"{dollars}.00",
            )

        shown, waiting = self._panel(auth_client, unplanned).split("Show 2 more")

        assert "Order 13" in shown and "Order 12" not in shown
        assert "Order 12" in waiting and "Order 11" in waiting

    def test_one_whose_paycheck_has_not_begun(self, auth_client, seed_user, seed_periods_today):
        """Nothing to put back yet; it says what will come out of it and what will not."""
        _item, (ahead,) = set_aside(seed_user, seed_periods_today[_RUNNING + 1])

        says = self._panel(auth_client, ahead)

        assert says.startswith("Set aside $350.00")
        assert "Once this paycheck begins, any one-time expense you add or import will." in says

    def test_put_it_back(self, auth_client, seed_user, unplanned):
        """Closed with nothing recorded, and its cell says how much of it was used."""
        _ordered(seed_user, unplanned, "80.00")

        answer = press(bills_popup(auth_client, unplanned), "Put $270.00 back").send(auth_client)

        assert answer.status_code == 200, answer.data[:400]
        db.session.expire_all()
        row = db.session.get(Transaction, unplanned.id)
        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert "$80 of $350 used" in " ".join(answer.get_data(as_text=True).split())

    def test_closed_it_says_where_the_rest_went_and_reopens(
        self, auth_client, seed_user, unplanned,
    ):
        """$270.00 went back to checking, and Reopen holds it back once more."""
        _ordered(seed_user, unplanned, "80.00")
        paid(unplanned)
        db.session.commit()
        popup = bills_popup(auth_client, unplanned)

        assert "Went back to Checking $270.00" in self._panel(auth_client, unplanned)
        assert "Reopen Unplanned? The $270.00 left of it is held back again." in popup
        assert "name=\"settled_amount\"" not in popup
        answer = press(popup, "Reopen").send(auth_client)

        assert answer.status_code == 200, answer.data[:400]
        db.session.expire_all()
        row = db.session.get(Transaction, unplanned.id)
        assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)

    def test_carried_on_it_names_the_paycheck(self, auth_client, seed_user, seed_periods_today):
        """The $270.00 left of last paycheck's is in this one, and a reopen takes it out."""
        before, running = seed_periods_today[3:5]
        _item, (last, _now) = set_aside(
            seed_user, before, running, left_over=LeftoverAnswerEnum.CARRIES_OVER,
        )
        bought_once(seed_user, before, "Order", "80.00", planned="80.00")
        press_carry_forward(seed_user, before, running)

        payday = running.start_date.strftime("%b %-d")
        assert f"Went into the {payday} paycheck $270.00" in self._panel(auth_client, last)
        assert (
            f"The $270.00 left of it is held back again. The $270.00 it carried into the {payday} "
            "paycheck comes out of that paycheck."
        ) in bills_popup(auth_client, last)

    def test_an_ordinary_envelopes_popup_has_no_such_part(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Groceries is paid, as it was."""
        groceries = _groceries(seed_user, seed_periods_today[_RUNNING])

        popup = bills_popup(auth_client, groceries)

        assert "unplanned-" not in popup
        assert press(
            popup, "All spent, nothing to list",
        ).send(auth_client).status_code == 200


class TestAPurchaseStraightFromIt:
    """Recorded in the popup's own list, under the figures it changes."""

    @staticmethod
    def _buy(client, row, amount="12.34"):
        """What the window answers a purchase with."""
        answer = client.post(f"/transactions/{row.id}/entries", data={
            "amount": amount, "description": "Farm stand",
            "entry_date": display_today().isoformat(),
        })
        assert answer.status_code == 200, answer.data[:400]
        assert [bought.amount for bought in purchases_of(row)] == [Decimal(amount)]
        return _pieces(answer.get_data(as_text=True))

    def test_the_figures_over_the_list_follow(self, auth_client, unplanned):
        """350 - 12.34 = $337.66, in the window, drawn whole, and in the cell under it."""
        drawn = self._buy(auth_client, unplanned)

        panel = drawn[f"unplanned-{unplanned.id}"]
        assert "hx-swap-oob" not in panel.attributes
        assert "Put $337.66 back" in panel.text()
        assert "Bought straight from it $12.34 Left $337.66" in panel.text()
        assert drawn[_cell_id(unplanned)].text() == "$338 left of $350"

    def test_another_envelope_has_no_such_figures(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Groceries' window says what is left of it, by its own bar."""
        groceries = _groceries(seed_user, seed_periods_today[_RUNNING])

        drawn = self._buy(auth_client, groceries)

        assert not [name for name in drawn if name.startswith("unplanned-")]


class TestOnAPhone:
    """The card says what is left, and a tap opens the popup rather than the card."""

    def test_its_card(self, auth_client, seed_user, unplanned):
        """It names the popup a tap opens and holds nothing to unfold; Groceries unfolds."""
        _ordered(seed_user, unplanned, "80.00")
        groceries = _groceries(seed_user, unplanned.pay_period)
        pieces = _pieces(grid_page(auth_client))

        heading = pieces[f"card-heading-tp-{unplanned.id}"]
        assert heading.text() == "Unplanned $270 left of $350"
        assert heading.attributes["data-txn-id"] == str(unplanned.id)
        assert heading.attributes["aria-label"].startswith(
            "Unplanned: $270.00 left of $350.00",
        )
        assert "aria-expanded" not in heading.attributes
        assert f"card-expansion-tp-{unplanned.id}" not in pieces

        ordinary = pieces[f"card-heading-tp-{groceries.id}"]
        assert "data-txn-id" not in ordinary.attributes
        assert ordinary.attributes["aria-expanded"] == "false"
        assert f"card-expansion-tp-{groceries.id}" in pieces

    def test_a_change_draws_it_again_in_its_place(self, auth_client, seed_user, unplanned):
        """Each piece the phone is sent for it has the element it replaces on the page."""
        page = grid_page(auth_client)
        _ordered(seed_user, unplanned, "80.00")

        read = _pieces(
            read_again(auth_client, read_address(page, "phone-read")).get_data(as_text=True),
        )

        mine = [name for name in read if name.endswith(f"-tp-{unplanned.id}")]
        assert f"card-heading-tp-{unplanned.id}" in mine
        assert set(mine) <= set(_pieces(page))
        assert read[f"card-heading-tp-{unplanned.id}"].text() == "Unplanned $270 left of $350"

    def test_the_plan_tab(self, auth_client, seed_user, seed_periods_today):
        """A later paycheck's, once an expense its owner says comes out of it is planned there."""
        ahead = seed_periods_today[_RUNNING + 1]
        set_aside(seed_user, ahead)
        bought_once(seed_user, ahead, "Order", planned="80.00")

        plan = [
            line.text() for line in parsed(grid_page(auth_client)).inside("list-group-item")
            if line.text().startswith("Unplanned") and "mobile-txn-card" not in line.classes
        ]

        assert plan == ["Unplanned $270 left of $350"]


def test_a_companion_sees_what_is_left_and_never_what_it_went_on(
    companion_client, seed_user, unplanned,
):
    """$270 left of $350 with no order named, on her page and in what her purchase answers."""
    unplanned.template.companion_visible = True
    _ordered(seed_user, unplanned, "80.00")

    page = companion_client.get("/companion/").get_data(as_text=True)
    answer = companion_client.post(f"/transactions/{unplanned.id}/entries", data={
        "amount": "12.34", "description": "Farm stand",
        "entry_date": display_today().isoformat(),
    }).get_data(as_text=True)

    heading = _pieces(page)[f"card-heading-tp-{unplanned.id}"]
    assert "$270" in heading.text() and "$350" in heading.text()
    assert "aria-expanded" in heading.attributes
    assert "Farm stand" in answer
    for shown in (page, answer):
        assert "Order" not in shown
        assert "unplanned-" not in shown
