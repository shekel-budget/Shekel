"""Each cell, card and popup says which paycheck it is in, and is answered for it (step#6533).

A plan can come to have something in two paychecks, so a cell is named by its plan and its
paycheck, and a press says which it came from.  The element around a cell or a card, and a popup,
carries the paycheck once, and htmx sends it with every request made inside.  The scripts' half is
driven in a browser by ``tests/manual/verify_a_press_in_its_paycheck.py``.

**The example**: the paycheck holding today with Rent, $1,200.00 and not paid, and Groceries, a
$100.00 envelope with $40.00 bought from it today, which a companion sees.  Where a case has the
money count a paycheck later (:mod:`tests._another_paycheck`), Groceries has two parts: $40.00
paid in the next paycheck, and the $60.00 left of it open in today's.
"""

import json
import re
from decimal import Decimal
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.routes._grid_cells import boxes_at
from app.services.account_resolver import resolve_cash_flow_set
from app.services.balance_at import BalanceContext
from app.services.grid_box import BoxKey
from app.services.grid_view_service import row_of
from app.utils.dates import display_today
from tests._another_paycheck import (
    everything_is_one_paycheck_on,
    recorded_money_counts_one_paycheck_on,
)
from tests._cards import add_savings
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import bought, paid
from tests._grid_reads import cell_id, phone_id
from tests._test_helpers import (
    create_transfer,
    generate_row_of,
    make_expense_template,
)
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4

#: What a press on the owner's This Period card says of where to answer it.
_ON_A_CARD = {"render": "mobile_card", "card_prefix": "tp"}


class _World(NamedTuple):
    """The example's two rows, and the ids of today's paycheck and the two after it."""

    rent: Transaction
    groceries: Transaction
    purchase: int
    now: int
    after: int
    then: int


@pytest.fixture(name="world")
def _world(seed_user, seed_periods_today):
    """The example, in the paycheck holding today."""
    now, after, then = seed_periods_today[_NOW:_NOW + 3]
    rent, groceries = (
        generate_row_of(
            make_expense_template(
                db.session, seed_user, amount=amount, name=name, is_envelope=is_envelope,
                companion_visible=True,
            ), now,
        ) for name, amount, is_envelope in (
            ("Rent", "1200.00", False), ("Groceries", "100.00", True),
        )
    )
    purchase = bought(groceries, Decimal("40.00"), display_today())
    db.session.commit()
    return _World(rent, groceries, purchase.ref, now.id, after.id, then.id)


def _transfer(seed_user, world):
    """A $25.00 transfer from checking to Savings, in today's paycheck."""
    made = create_transfer(
        seed_user, seed_user["account"], add_savings(seed_user), world.rent.pay_period,
        amount=Decimal("25.00"),
    )
    db.session.commit()
    return made


def _html(answer):
    """Return what *answer* holds, refusing one that is not a 200."""
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return answer.get_data(as_text=True)


def _saying(element):
    """Yield every element inside *element* that says a paycheck, in page order."""
    for child in element.children:
        if "data-shown-in" in child.attributes:
            yield child
        yield from _saying(child)


def _said(html):
    """Return ``{an element's id: the paycheck it says}``, each saying it to htmx too.

    Whether it says the item has another is graded in
    ``test_a_press_that_sends_an_item_elsewhere.py``.
    """
    said = {}
    for element in _saying(parsed(html)):
        paycheck = element.attributes["data-shown-in"]
        assert json.loads(element.attributes["hx-vals"])["shown_in"] == paycheck
        said[element.attributes["id"]] = int(paycheck)
    return said


def _targets(html):
    """Return the elements that an item window's presses land in, but for its purchases'.

    A purchase saved or deleted draws the window again, and one pressed open its list.
    """
    return {
        target for target in re.findall(r'hx-target="([^"]*)"', html)
        if "entry-list" not in target and "txn-full-edit" not in target
    }


class TestEachCellAndCardSaysItsPaycheck:
    """The grid, both ways it is drawn, and a companion's page."""

    @pytest.mark.parametrize("moved", (False, True))
    def test_the_grid(self, monkeypatch, auth_client, seed_user, world, moved):
        """Each cell is named by the paycheck whose column it is in, and each card says its own.

        Moved a paycheck on, every cell is the next one's; This Period's cards are gone from it.
        """
        xfer = _transfer(seed_user, world)
        checking = seed_user["account"].id
        if moved:
            everything_is_one_paycheck_on(monkeypatch, seed_user["user"].id)
        paycheck = world.after if moved else world.now
        cells = {
            cell_id(world.rent, paycheck): paycheck,
            cell_id(world.groceries, paycheck): paycheck,
            f"xfer-leg-{xfer.id}-{checking}-{paycheck}": paycheck,
        }
        cards = {} if moved else {
            phone_id(world.rent): world.now,
            phone_id(world.groceries): world.now,
            f"card-tp-xfer-{xfer.id}-{checking}": world.now,
        }

        assert _said(_html(auth_client.get("/grid?periods=2"))) == cells | cards

    def test_a_cells_mark_paid_lands_in_the_cell_it_is_in(self, auth_client, seed_user, world):
        """The check names no cell: it lands in the element around it, a row's and a side's."""
        checking = seed_user["account"].id
        xfer = _transfer(seed_user, world)

        page = parsed(_html(auth_client.get("/grid?periods=1")))

        checks = {
            check.attributes["hx-post"]: check.attributes["hx-target"]
            for check in page.inside("paybtn")
        }
        assert checks == dict.fromkeys((
            f"/transactions/{world.rent.id}/mark-done",
            f"/transactions/{world.groceries.id}/mark-done",
            f"/transfers/instance/{xfer.id}/mark-done",
        ), "closest [data-shown-in]")
        assert f'hx-vals=\'{{"leg_account_id": "{checking}"}}\'' in _html(
            auth_client.get("/grid?periods=1"),
        )

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companions_page(self, app, world):
        """Each card of today's paycheck says so."""
        assert _said(_html(sign_in_seed_companion(app).get("/companion/"))) == {
            f"card-tp-{world.rent.id}": world.now,
            f"card-tp-{world.groceries.id}": world.now,
        }


class TestThePopupLandsInTheCellThatOpenedIt:
    """A popup is told the paycheck of the cell that opened it, and its presses land there.

    The page may be older than a move made in another tab: the row is in today's paycheck, and
    the cell on the page is the one after's.
    """

    @pytest.mark.parametrize("state", ("planned", "paid", "cancelled"))
    def test_a_bills(self, auth_client, world, state):
        """Every press of each of the three bodies, and the card says it for what it asks next."""
        if state == "paid":
            paid(world.rent)
            db.session.commit()
        if state == "cancelled":
            _html(auth_client.post(f"/transactions/{world.rent.id}/cancel"))
        cell = cell_id(world.rent, world.after)

        popup = _html(auth_client.get(
            f"/transactions/{world.rent.id}/full-edit?shown_in={world.after}",
        ))

        assert _targets(popup) == {f"#{cell}"}
        assert _said(popup) == {f"txn-full-edit-{world.rent.id}": world.after}

    @pytest.mark.parametrize("state", ("planned", "paid", "cancelled"))
    def test_a_transfers(self, auth_client, seed_user, world, state):
        """The same of a transfer opened from checking's side."""
        xfer, checking = _transfer(seed_user, world), seed_user["account"].id
        if state != "planned":
            wanted = StatusEnum.DONE if state == "paid" else StatusEnum.CANCELLED
            _html(auth_client.patch(
                f"/transfers/instance/{xfer.id}",
                data={"status_id": ref_cache.status_id(wanted)},
            ))

        popup = _html(auth_client.get(
            f"/transfers/{xfer.id}/full-edit?leg_account_id={checking}&shown_in={world.after}",
        ))

        assert _targets(popup) == {f"#xfer-leg-{xfer.id}-{checking}-{world.after}"}
        assert _said(popup) == {f"xfer-full-edit-{xfer.id}": world.after}

    def test_a_transfers_opened_from_the_transfers_page(self, auth_client, seed_user, world):
        """That page has no paycheck's cell: the popup lands in its own and says none."""
        xfer = _transfer(seed_user, world)

        popup = _html(auth_client.get(
            f"/transfers/{xfer.id}/full-edit?shown_in={world.after}",
        ))

        assert _targets(popup) == {f"#xfer-cell-{xfer.id}"}
        assert _said(popup) == EMPTY_DICT

    @pytest.mark.parametrize("sent", ("", "?shown_in=", "?shown_in=junk", "?shown_in={theirs}"))
    def test_one_told_no_paycheck_of_the_owners(
        self, auth_client, seed_second_periods, seed_user, world, sent,
    ):
        """None, junk or another owner's: the cell of the paycheck the item is in."""
        query = sent.format(theirs=seed_second_periods[0].id)
        xfer, checking = _transfer(seed_user, world), seed_user["account"].id

        bills = _html(auth_client.get(f"/transactions/{world.rent.id}/full-edit{query}"))
        side = _html(auth_client.get(
            f"/transfers/{xfer.id}/full-edit{query or '?'}&leg_account_id={checking}",
        ))

        assert _targets(bills) == {f"#{cell_id(world.rent, world.now)}"}
        assert _targets(side) == {f"#xfer-leg-{xfer.id}-{checking}-{world.now}"}

    def test_one_drawn_again_after_a_refused_press(self, auth_client, world):
        """A Delete whose question named no purchase is refused, and the card is drawn again.

        Groceries holds one, so the page was out of date.  The new card keeps the old one's cell.
        """
        answer = auth_client.delete(
            f"/transactions/{world.groceries.id}"
            f"?shown_lines=&shown_money=&shown_in={world.after}",
        )

        assert answer.status_code == 400
        drawn = answer.get_data(as_text=True)
        assert _targets(drawn) == {f"#{cell_id(world.groceries, world.after)}"}
        assert _said(drawn) == {f"txn-full-edit-{world.groceries.id}": world.after}

    def test_a_purchase_added_in_it_draws_that_cell_again(self, auth_client, world):
        """$5.00 more: $45 of $100, for the cell on the page, though the row is not in it now."""
        answer = _html(auth_client.post(
            f"/transactions/{world.groceries.id}/entries",
            data={
                "amount": "5.00", "description": "Milk", "shown_in": world.after,
                "purchased_on": display_today().isoformat(),
            },
        ))

        cell = cell_id(world.groceries, world.after)
        assert _said(answer) == {
            cell: world.after, f"txn-full-edit-{world.groceries.id}": world.after,
        }
        assert f'<div id="{cell}" hx-swap-oob="true"' in answer
        assert "$45 / $100" in answer


class TestACardDrawnAgainIsTheCardOnThePage:
    """A phone's page, older than a move made in another tab: its cards are the one after's.

    The card drawn again says so still, or the popup it opens would land in a cell that page
    does not hold, and its Save would do nothing.
    """

    @pytest.mark.parametrize("cancelled, status", ((False, 200), (True, 400)))
    def test_a_bills(self, auth_client, world, cancelled, status):
        """Mark Paid answered, and refused where the bill was cancelled too."""
        if cancelled:
            _html(auth_client.post(f"/transactions/{world.rent.id}/cancel"))

        answer = auth_client.post(
            f"/transactions/{world.rent.id}/mark-done",
            data={**_ON_A_CARD, "shown_in": world.after},
        )

        assert answer.status_code == status
        assert _said(answer.get_data(as_text=True)) == {phone_id(world.rent): world.after}

    def test_a_transfers(self, auth_client, seed_user, world):
        """The same of checking's side of a transfer."""
        xfer, checking = _transfer(seed_user, world), seed_user["account"].id

        card = _html(auth_client.post(f"/transfers/instance/{xfer.id}/mark-done", data={
            **_ON_A_CARD, "shown_in": world.after, "leg_account_id": checking,
        }))

        assert _said(card) == {f"card-tp-xfer-{xfer.id}-{checking}": world.after}

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companions(self, app, world):
        """A purchase corrected on it: the card is drawn whole, and says the paycheck sent."""
        card = _html(sign_in_seed_companion(app).patch(
            f"/transactions/{world.groceries.id}/entries/{world.purchase}?host=tp",
            data={"amount": "41.00", "direction": "charge", "shown_in": world.after},
        ))

        assert _said(card) == {f"card-tp-{world.groceries.id}": world.after}


class TestAPlanInTwoPaychecksIsAnsweredForTheOneAsked:
    """Groceries, open in today's paycheck, its $40.00 counting in the next."""

    @pytest.fixture(autouse=True)
    def _the_money_a_paycheck_on(self, monkeypatch, seed_user, world):
        """The example's money counts in the paycheck after today's."""
        del world
        recorded_money_counts_one_paycheck_on(monkeypatch, seed_user["user"].id)

    def test_its_cell(self, auth_client, world):
        """The next paycheck's says $40.00 was paid; today's, the 100 - 40 = $60.00 that waits."""
        now, after = (
            _html(auth_client.get(
                f"/transactions/{world.groceries.id}/cell?shown_in={paycheck}",
            )) for paycheck in (world.now, world.after)
        )

        assert "Groceries: $40.00 -- Paid" in after
        assert "Groceries: $60.00 -- Projected" in now

    def test_a_box_read_by_itself_is_the_pages(self, seed_user, world):
        """Asked for one paycheck alone, its box holds what the page's would, and no other's.

        Groceries is still open in today's, so the next one finds it by its $40.00 alone; and
        finding it for today's finds that $40.00 too, which is another box's.
        """
        row = row_of(world.groceries)
        read_pass = BalanceContext.build(seed_user["user"].id)
        cash_flow = resolve_cash_flow_set(seed_user["user"].id, seed_user["settings"], None)

        now, after = (
            [
                (box.key, [part.spent for part in box.parts])
                for box in boxes_at({BoxKey(row, paycheck)}, cash_flow, read_pass)
            ] for paycheck in (world.now, world.after)
        )

        assert now == [(BoxKey(row, world.now), [Decimal("0")])]
        assert after == [(BoxKey(row, world.after), [Decimal("40.00")])]

    def test_its_purchase_list(self, auth_client, world):
        """Each opens onto the whole envelope's: the $40.00, wherever it counts."""
        now, after = (
            _html(auth_client.get(
                f"/transactions/{world.groceries.id}/entries?shown_in={paycheck}",
            )) for paycheck in (world.now, world.after)
        )

        assert "$40.00" in now
        assert "$40.00" in after

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companions_card(self, app, world):
        """The purchase corrected to $41.00 on the next paycheck's card draws that one again."""
        card = _html(sign_in_seed_companion(app).patch(
            f"/transactions/{world.groceries.id}/entries/{world.purchase}?host=tp",
            data={"amount": "41.00", "direction": "charge", "shown_in": world.after},
        ))

        assert _said(card) == {f"card-tp-{world.groceries.id}": world.after}
        assert "$41.00" in card
        assert "$59" not in card, "what is left stands on today's card, where it waits"

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companions_close_asks_of_the_whole_envelope(self, app, world):
        """One asked with nothing bought is out of date on either card: $40.00 was.

        Asked of the $40.00 and answered Yes on today's card, it closes.
        """
        companion = sign_in_seed_companion(app)
        asked = {"plan": "100.00", "render": "mobile_card", "card_prefix": "tp"}
        close = f"/transactions/{world.groceries.id}/close"

        for paycheck in (world.now, world.after):
            stale = companion.post(close, data={**asked, "spent": "", "shown_in": paycheck})
            assert stale.status_code == 409
        answer = companion.post(close, data={**asked, "spent": "40.00", "shown_in": world.now})

        assert answer.status_code == 200, answer.get_data(as_text=True)[:300]


def test_nothing_is_drawn_for_a_paycheck_a_list_leaves_out(auth_client, world):
    """A paycheck the item has nothing in is answered with what the item has.

    The page was opened before the item moved: its cell still says something true.
    """
    said = _html(auth_client.get(
        f"/transactions/{world.groceries.id}/cell?shown_in={world.then}",
    ))

    assert "$40 / $100" in said
    assert list(_saying(parsed(said))) == EMPTY_LIST
