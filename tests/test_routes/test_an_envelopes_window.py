"""step#7758: an envelope's window says what is left, adds a purchase, and opens each one.

The amount left with its bar, the form that adds a purchase in view, and what was bought, each
purchase pressed whole to change or delete it (ruling#7757).  A purchase saved, deleted or
refused draws the whole window again, since what is left and Close envelope's words move with it.

One example throughout: Groceries, $300.00 on checking.  What the opened purchase's form posts is
``test_the_cc_tick_moves_a_recorded_purchase``'s and ``test_a_matched_items_boxes_are_locked``'s,
and which accounts the adding form offers ``test_cc5_2_purchase_picker``'s.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from tests._cards import add_card, add_savings
from tests._events import bought, purchases_of
from tests._grid_reads import cell_id
from tests._popups import bills_popup
from tests._purchase_list import groceries_envelope
from tests._test_helpers import current_pay_period
from tests._unplanned import set_aside
from tests.figures.page import parsed
from tests.test_routes._undo_button import said

#: A store as long as the longest on record, 33 letters.
_LONG_STORE = "Farmers market stand by the river"


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """A Projected $300.00 Groceries envelope on checking."""
    return groceries_envelope(seed_user)


@pytest.fixture(name="payday")
def _payday(seed_user):
    """The first day of the paycheck the envelope is in."""
    return seed_user["bootstrap_period"].start_date


def _inside(page, class_name):
    """Each element of *page* of the class *class_name*, in page order."""
    return list(parsed(page).inside(class_name))


def _purchases(client, row):
    """Each purchase in *row*'s window, in page order: the button that is its whole line."""
    db.session.commit()
    return _inside(bills_popup(client, row), "item-window__purchase")


def _marks(purchase):
    """What each icon on a purchase's line says, in order."""
    return [
        child.attributes["aria-label"] for child in purchase.children if child.tag == "i"
    ]


def _press(client, row, purchase_id=None):
    """The list as a press on *purchase_id* draws it, or as it is with none open."""
    query = {} if purchase_id is None else {"editing": purchase_id}
    response = client.get(f"/transactions/{row.id}/entries", query_string=query)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _closed(row):
    """Close *row* as Close envelope does, at what was bought from it."""
    transaction_service.apply_requested_status(
        db.session.get(Transaction, row.id), ref_cache.status_id(StatusEnum.DONE),
    )
    db.session.commit()


class TestWhatIsLeft:
    """The figure the cell pressed says, whole, and the bar that draws it."""

    def test_open_it_says_what_is_left_and_how_much_is_used(
        self, auth_client, groceries, payday,
    ):
        """$75.00 of $300.00 is a quarter: 300 - 75 = $225.00 left, and the bar stands at 25."""
        bought(groceries, Decimal("75.00"), payday, description="Kroger")
        db.session.commit()

        page = bills_popup(auth_client, groceries)

        assert "$225.00 left of $300.00" in said(page)
        assert re.search(r'<progress class="item-window__bar" max="100" value="25(\.0+)?"', page)

    @pytest.mark.parametrize("spent, says", [
        ("260.00", "$260.00 spent, $40.00 under plan"),
        ("312.50", "$312.50 spent, $12.50 over plan"),
        ("300.00", "$300.00 spent"),
    ])
    def test_closed_it_says_what_was_spent_beside_the_plan(
        self, auth_client, groceries, payday, spent, says,
    ):
        """300 - 260 = 40 under, 312.50 - 300 = 12.50 over, and neither where they are one."""
        bought(groceries, Decimal(spent), payday, description="Kroger")
        _closed(groceries)

        [amount] = _inside(bills_popup(auth_client, groceries), "item-window__amount")

        assert amount.text() == says


class TestAPurchasesLine:
    """The store, its marks, the day and the amount, on one line that is one press."""

    def test_the_newest_is_first(self, auth_client, groceries, payday):
        """Bought on the payday, the day after and the day after that, and drawn backwards."""
        for days, store in enumerate(("Kroger", "Aldi", "Publix")):
            bought(
                groceries, Decimal("10.00"), payday + timedelta(days=days), description=store,
            )

        assert [
            next(line.inside("item-window__store")).text()
            for line in _purchases(auth_client, groceries)
        ] == ["Publix", "Aldi", "Kroger"]

    def test_a_long_store_is_said_whole(self, auth_client, groceries, payday):
        """The store tells one purchase from another, so nothing cuts it (ruling#6691)."""
        bought(groceries, Decimal("8.00"), payday, description=_LONG_STORE)

        [line] = _purchases(auth_client, groceries)

        assert line.text() == f"{_LONG_STORE} {payday:%b} {payday.day} $8.00"
        store = next(line.inside("item-window__store"))
        assert not [name for name in store.classes if name.startswith(("text-truncate", "w-"))]

    def test_it_says_what_is_not_the_usual(self, auth_client, seed_user, groceries, payday):
        """On the card, posted, and bought the day before the payday; Aldi has none of them."""
        visa = add_card(seed_user, "Visa")
        bought(
            groceries, Decimal("8.00"), payday - timedelta(days=1), account=visa,
            bank_day=payday, description="Kroger",
        )
        bought(groceries, Decimal("5.00"), payday, description="Aldi")

        aldi, kroger = _purchases(auth_client, groceries)

        assert not _marks(aldi)
        assert _marks(kroger) == [
            "On Visa", "Marked as posted", "Bought outside this paycheck's days",
        ]

    def test_an_account_is_named_where_no_mark_says_which(
        self, auth_client, seed_user, groceries, payday,
    ):
        """Savings always, a card only where there are two of them, and never its own checking."""
        savings, visa = add_savings(seed_user), add_card(seed_user, "Visa")
        for store, account in (("Aldi", None), ("Kroger", visa), ("Publix", savings)):
            bought(groceries, Decimal("8.00"), payday, account=account, description=store)

        def named():
            """The store and the account each line names, where it names one."""
            return {
                next(line.inside("item-window__store")).text()
                for line in _purchases(auth_client, groceries)
            }

        assert named() == {"Aldi", "Kroger", "PublixSavings"}
        add_card(seed_user, "Amex")
        assert named() == {"Aldi", "KrogerVisa", "PublixSavings"}


class TestAPressOpensIt:
    """The list drawn again with the purchase open under its own line, and shut by its line."""

    def test_it_opens_in_place_and_the_same_press_shuts_it(
        self, auth_client, groceries, payday,
    ):
        """Kroger open, Aldi not, and what Kroger's line asks for next has nothing open."""
        kroger = bought(groceries, Decimal("12.34"), payday, description="Kroger").ref
        aldi = bought(groceries, Decimal("5.00"), payday, description="Aldi").ref
        db.session.commit()

        page = _press(auth_client, groceries, kroger)

        lines = {
            line.attributes["id"]: line for line in parsed(page).inside("item-window__purchase")
        }
        assert {name: line.attributes["aria-expanded"] for name, line in lines.items()} == {
            f"purchase-{kroger}": "true", f"purchase-{aldi}": "false",
        }
        assert page.index(f'id="purchase-{kroger}"') < page.index(f'id="purchase-{kroger}-form"')
        shuts = lines[f"purchase-{kroger}"].attributes["hx-get"]
        assert shuts == f"/transactions/{groceries.id}/entries"
        assert "<form" not in auth_client.get(shuts).get_data(as_text=True)

    def test_not_posted_it_says_its_budget_is_still_held(
        self, auth_client, seed_user, groceries, payday,
    ):
        """On checking the envelope holds it back; on a card the balance typed counts it."""
        checking = bought(groceries, Decimal("12.34"), payday, description="Kroger").ref
        card = bought(
            groceries, Decimal("5.00"), payday, account=add_card(seed_user), description="Aldi",
        ).ref
        db.session.commit()

        assert "Not seen on a statement yet, so its budget is still held back." in said(
            _press(auth_client, groceries, checking))
        assert (
            "Not seen to post yet, so it counts on top of the balance you type for the card."
        ) in said(_press(auth_client, groceries, card))

    def test_delete_stands_outside_the_form(self, auth_client, groceries, payday):
        """Inside, htmx would send the form's boxes with it, and Enter in a box is Save's."""
        kroger = bought(groceries, Decimal("12.34"), payday, description="Kroger").ref
        db.session.commit()

        page = _press(auth_client, groceries, kroger)

        form = page[page.index(f'id="purchase-{kroger}-form"'):page.index("</form>")]
        assert "hx-delete" not in form
        assert f'<button type="submit" form="purchase-{kroger}-form"' in page


class TestTheWholeWindowAnswers:
    """What is left, the list and the grid's cell are one save's, so one answer draws them."""

    def _buy(self, client, row, **typed):
        """Send what the adding form sends."""
        db.session.commit()
        return client.post(f"/transactions/{row.id}/entries", data={
            "amount": "50.00", "description": "Kroger", **typed,
        })

    def test_a_purchase_added_draws_it_and_the_cell(self, auth_client, groceries):
        """$50.00 bought: $250.00 left in the window, and the cell sent beside it."""
        answer = self._buy(auth_client, groceries)

        assert answer.status_code == 200
        page = answer.get_data(as_text=True)
        assert page.lstrip().startswith(
            f'<div class="txn-full-edit-content item-window" id="txn-full-edit-{groceries.id}"')
        assert "$250.00 left of $300.00" in said(page)
        cell = cell_id(groceries)
        assert f'<div id="{cell}" hx-swap-oob="true"' in page

    def test_one_deleted_draws_it_too(self, auth_client, groceries, payday):
        """The $75.00 taken off again: all $300.00 left."""
        kroger = bought(groceries, Decimal("75.00"), payday, description="Kroger").ref
        db.session.commit()

        answer = auth_client.delete(f"/transactions/{groceries.id}/entries/{kroger}")

        assert "$300.00 left of $300.00" in said(answer.get_data(as_text=True))

    def test_a_refused_one_is_told_at_the_top_and_nothing_is_saved(self, auth_client, groceries):
        """No store: the window as it is, with the reason where every refused press says it."""
        answer = self._buy(auth_client, groceries, description="")

        assert answer.status_code == 422
        assert answer.headers["Shekel-Designed-Fragment"] == "1"
        page = answer.get_data(as_text=True)
        refusal = page[page.index('<div id="popup-refusal">'):page.index("item-window__figure")]
        assert 'role="alert"' in refusal and "description" in said(refusal).lower()
        assert "$300.00 left of $300.00" in said(page)
        assert not purchases_of(groceries)

    def test_one_changed_in_another_tab_is_told_so(self, auth_client, groceries, payday):
        """A form drawn at one version and saved at the next: nothing written over."""
        kroger = bought(groceries, Decimal("12.34"), payday, description="Kroger")
        db.session.commit()

        answer = auth_client.patch(
            f"/transactions/{groceries.id}/entries/{kroger.ref}",
            data={"version_id": "999", "description": "Aldi"},
        )

        assert answer.status_code == 409
        assert (
            "This purchase was changed after this page was drawn, so nothing was saved."
        ) in said(answer.get_data(as_text=True))
        assert [one.description for one in purchases_of(groceries)] == ["Kroger"]


class TestAddingOneWhereItIsRare:
    """On a closed envelope the form is one press away, and a skipped one takes none."""

    def test_open_the_form_is_in_view(self, auth_client, groceries):
        """An open envelope is opened to add to."""
        page = parsed(bills_popup(auth_client, groceries))

        assert "Add a purchase" not in page.text()
        assert not list(page.inside("item-window__act--opens"))

    def test_closed_a_button_opens_it(self, auth_client, groceries, payday):
        """The button names the fold that holds the form, which is drawn shut."""
        bought(groceries, Decimal("75.00"), payday, description="Kroger")
        _closed(groceries)

        page = bills_popup(auth_client, groceries)

        [button] = _inside(page, "item-window__act--opens")
        assert button.text() == "Add a purchase"
        holds = f"txn-full-edit-{groceries.id}-add"
        assert button.attributes["data-fold"] == holds
        fold = page[page.index(f'id="{holds}"'):]
        assert fold[:fold.index(">")].endswith("data-fold-body hidden")
        assert f'id="buy-{groceries.id}"' in fold

    def test_skipped_it_takes_none(self, auth_client, groceries):
        """Put it back is what a skipped one is opened for."""
        db.session.commit()
        assert auth_client.post(
            f"/transactions/{groceries.id}/cancel").status_code == 200

        page = bills_popup(auth_client, groceries)

        assert "Skipped" in said(page)
        assert f'id="buy-{groceries.id}"' not in page


def test_buying_straight_from_the_money_set_aside_is_one_press_away(
    auth_client, seed_user, seed_periods_today,
):
    """$350.00 for one-time expenses, which come out of it by themselves: the top says how much."""
    _item, [row] = set_aside(seed_user, current_pay_period(seed_user["user"].id))
    assert row.pay_period in seed_periods_today

    page = bills_popup(auth_client, row)

    assert "Set aside $350.00 Came out of it $0.00 Left $350.00" in said(page)
    [button] = _inside(page, "item-window__act--opens")
    assert button.text() == "Add a purchase"
    fold = page[page.index(f'id="txn-full-edit-{row.id}-add"'):]
    assert f'id="buy-{row.id}"' in fold


def test_with_no_card_the_other_cash_is_behind_the_link(auth_client, seed_user, groceries):
    """Checking and Savings: nothing is asked at once, and checking is picked behind the link."""
    savings = add_savings(seed_user)
    db.session.commit()

    page = bills_popup(auth_client, groceries)

    shown, behind = page.split(f'id="buy-{groceries.id}-more"')
    assert 'name="account_id"' not in shown
    assert re.findall(r'name="account_id" value="(\d+)" id="[^"]*"( checked)?>', behind) == [
        (str(groceries.account_id), " checked"), (str(savings.id), ""),
    ]
    assert "Refund, another day or another account" in said(page)
