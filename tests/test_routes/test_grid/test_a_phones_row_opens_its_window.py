"""step#7758: on the owner's phone each row of This Period is one line, whose tap opens its window.

A row used to unfold on a tap, and an "Open Full" under it opened the pop-over: two taps to
reach anything but Mark Paid.  What the script opens a window by is what the row carries
(``static/js/grid_edit.js``): a transaction's id, or a transfer's with the account whose side
the row is.  A companion has no window for an item, so theirs unfold as they did.

What a tap itself does is measured in a browser (``tests/manual/verify_popup_over_a_card.py``).
"""

from decimal import Decimal
from typing import NamedTuple

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._cards import add_card, add_savings
from tests._events import bought
from tests._grid_reads import by_id, grid_page
from tests._hand_paid_bills import monthly_bill
from tests._test_helpers import (
    add_txn,
    create_envelope_txn,
    create_transfer,
    current_pay_period,
    generate_row_of,
    make_expense_template,
)
from tests._unplanned import set_aside
from tests.figures.page import parsed


class _Rows(NamedTuple):
    """One of each kind of item, in each state a row can be in, all in today's paycheck."""

    transactions: dict[str, Transaction]
    transfer: Transfer


@pytest.fixture(name="rows")
def _rows(seed_user, seed_periods_today):
    """Nine transactions and a transfer to savings."""
    now = current_pay_period(seed_user["user"].id)
    assert now in seed_periods_today
    groceries = create_envelope_txn(seed_user, db.session, now, "Groceries", "200.00")
    bought(groceries, Decimal("30.00"), now.start_date)
    _item, (unplanned,) = set_aside(seed_user, now)
    transactions = {
        "a bill": add_txn(db.session, seed_user, now, "Water", "61.00"),
        "a deposit": add_txn(db.session, seed_user, now, "Pay", "500.00", is_income=True),
        "paid": add_txn(
            db.session, seed_user, now, "Rent", "900.00", status_enum=StatusEnum.DONE,
        ),
        "cancelled": add_txn(
            db.session, seed_user, now, "Gym", "20.00", status_enum=StatusEnum.CANCELLED,
        ),
        "on the card": add_txn(
            db.session, seed_user, now, "Phone", "45.00", account=add_card(seed_user),
        ),
        "an envelope": groceries,
        "an empty envelope": create_envelope_txn(seed_user, db.session, now, "Gas", "80.00"),
        "the money set aside": unplanned,
        "paid by hand": monthly_bill(seed_user, now, now.start_date.day),
    }
    transfer = create_transfer(
        seed_user, seed_user["account"], add_savings(seed_user), now, Decimal("50.00"),
    )
    db.session.commit()
    return _Rows(transactions, transfer)


def _this_period(page):
    """The tab This Period of the grid *page*."""
    return dict(by_id(parsed(page)))["mobile-this-period"]


def _attributes(drawn):
    """The attributes of each phone's row *drawn* holds, by the row's id."""
    return {row.attributes["id"]: row.attributes for row in drawn.inside("mobile-txn-card")}


def _every(element):
    """Every element inside *element*, at any depth."""
    for child in element.children:
        yield child
        yield from _every(child)


def test_every_row_names_what_a_tap_opens(auth_client, seed_user, rows):
    """Each one item's: the id the window is asked for, and that a tap opens a dialog."""
    checking = seed_user["account"].id
    expected = {
        f"card-heading-tp-{row.id}": {"data-txn-id": str(row.id)}
        for row in rows.transactions.values()
    } | {
        f"card-heading-tp-xfer-{rows.transfer.id}-{checking}": {
            "data-xfer-id": str(rows.transfer.id), "data-leg-account-id": str(checking),
        },
    }

    drawn = _attributes(_this_period(grid_page(auth_client)))

    assert {
        name: {
            key: value for key, value in attributes.items()
            if key in ("data-txn-id", "data-xfer-id", "data-leg-account-id")
        } for name, attributes in drawn.items()
    } == expected
    for name, attributes in drawn.items():
        assert (attributes["role"], attributes["aria-haspopup"]) == ("button", "dialog"), name
        assert "aria-expanded" not in attributes, name


def test_nothing_is_folded_under_a_row(auth_client, rows):
    """No form, no purchase list and nothing to unfold: the one button is a hand-paid bill's."""
    cards = list(_this_period(grid_page(auth_client)).inside("mobile-card-wrapper"))
    assert len(cards) == len(rows.transactions) + 1

    held = [part for card in cards for part in _every(card)]
    assert not [part for part in held if part.tag == "form" or "aria-controls" in part.attributes]
    assert not [name for part in held for name in part.classes if name.startswith("mobile-card-")]
    assert not [
        part for part in held if (part.attributes.get("id") or "").startswith("entry-list-")
    ]
    assert [
        part.attributes["hx-post"] for part in held if part.tag == "button"
    ] == [f"/transactions/{rows.transactions['paid by hand'].id}/mark-done"]


def test_a_row_opens_the_window_of_its_item(auth_client, rows):
    """What the script asks for with a row's id is that item's window."""
    for name, row in rows.transactions.items():
        window = auth_client.get(f"/transactions/{row.id}/full-edit")
        assert window.status_code == 200, name
        assert f'id="txn-full-edit-{row.id}"' in window.get_data(as_text=True), name


def test_a_companions_row_unfolds_in_place(companion_client, seed_user, seed_periods_today):
    """Theirs names what it unfolds, which is on the page, and never the owner's window."""
    now = current_pay_period(seed_user["user"].id)
    assert now in seed_periods_today
    shown = [
        generate_row_of(
            make_expense_template(
                db.session, seed_user, amount=amount, name=name, companion_visible=True,
                is_envelope=is_envelope,
            ), now,
        ) for name, amount, is_envelope in (
            ("Groceries", "200.00", True), ("Water", "61.00", False),
        )
    ]
    db.session.commit()

    page = companion_client.get("/companion/").get_data(as_text=True)
    drawn = _attributes(parsed(page))

    assert set(drawn) == {f"card-heading-tp-{row.id}" for row in shown}
    for row in shown:
        attributes = drawn[f"card-heading-tp-{row.id}"]
        assert attributes["data-mobile-txn-id"] == str(row.id)
        assert attributes["aria-expanded"] == "false"
        assert f'id="{attributes["aria-controls"]}"' in page
        assert not {"data-txn-id", "aria-haspopup"} & set(attributes)
