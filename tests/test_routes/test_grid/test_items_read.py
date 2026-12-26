"""
Shekel Budget App -- the grid's items after a save in a window over the page (step#7156)

The window that follows a typed balance settles many items at once and draws none of them, so
the grid holds an element, ``#items-read``, that asks for the page's own address again and takes
the inside of its table.  What it is answered with must be what loading the page again draws, for
the columns and rows the owner is looking at.

When it is asked, and what is on the screen then, is a browser's to grade
(``tests/manual/verify_a_save_in_the_window.py``).
"""

import pytest

from app.extensions import db
from app.utils.dates import display_today
from tests._test_helpers import add_txn, current_pay_period
from tests.figures.page import parsed


def _named(element, name):
    """Return the element inside *element* whose id is *name*, or None."""
    for child in element.children:
        if child.attributes.get("id") == name:
            return child
        found = _named(child, name)
        if found is not None:
            return found
    return None


def _table(html):
    """Return the one table of *html* the read asks for by its class."""
    tables = list(parsed(html).inside("grid-table"))
    assert len(tables) == 1
    return tables[0]


@pytest.mark.usefixtures("seed_periods_today")
@pytest.mark.parametrize("query", [
    "", "?periods=3&offset=1", "?periods=3&offset=-1&show_all=1",
])
def test_the_read_is_the_page_the_owner_is_looking_at(auth_client, query):
    """The same columns and rows, by the page's own address, and never part of what it replaces."""
    page = auth_client.get(f"/grid{query}").get_data(as_text=True)
    read = _named(parsed(page), "items-read")

    assert read.attributes["hx-target"] == ".grid-table"
    paychecks = _table(page).attributes["data-paychecks"]
    assert read.attributes["hx-select"] == f".grid-table[data-paychecks='{paychecks}'] > *"
    assert _named(_table(page), "items-read") is None
    answer = auth_client.get(read.attributes["hx-get"], headers={"HX-Request": "true"})
    assert answer.status_code == 200
    assert _table(answer.get_data(as_text=True)) == _table(page)


def test_a_bill_ticked_in_the_window_is_paid_in_the_read(
    auth_client, seed_user, seed_periods_today,
):
    """Water at $61.00 says Projected before the save, and Paid in what the read answers."""
    # Pylint: ``unused-argument`` -- the paychecks must be there before the bill is.
    # pylint: disable=unused-argument
    water = add_txn(
        db.session, seed_user, current_pay_period(seed_user["user"].id), "Water", "61.00",
    )
    db.session.commit()
    account = f"/accounts/{seed_user['account'].id}"
    page = auth_client.get("/grid?periods=3").get_data(as_text=True)
    address = _named(parsed(page), "items-read").attributes["hx-get"]
    typed = auth_client.patch(f"{account}/true-up", data={
        "anchor_balance": "800.00", "observed_on": display_today().isoformat(),
    })
    assert typed.status_code == 200
    saved = auth_client.post(f"{account}/reconcile", data={"transaction_ids": [str(water.id)]})
    assert "itemsChanged" in saved.headers["HX-Trigger"]

    answer = auth_client.get(address, headers={"HX-Request": "true"}).get_data(as_text=True)

    said = [
        next(_table(html).inside("txn-open")).attributes["aria-label"] for html in (page, answer)
    ]
    assert said == ["Water: $61.00 -- Projected", "Water: $61.00 -- Paid"]
