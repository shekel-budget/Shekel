"""Every page that says what is left of the money set aside says one figure (step#6129).

$350.00 is set aside in the running paycheck.  $20.00 was bought straight from it and an
$80.00 order came out of it, so each page says 350 - 20 - 80 = $250.00, and none $330.00.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.services.dashboard_service import compute_pulse_section
from tests._carried_envelopes import spend_on_payday
from tests._events import paid
from tests._popups import bills_popup
from tests._test_helpers import dashboard_section
from tests._unplanned import bought_once, set_aside


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods_today):
    """The money set aside, some of it used both ways; the order holds nothing back itself."""
    _item, (row,) = set_aside(seed_user, seed_periods_today[4])
    spend_on_payday(row, "20.00")
    bought_once(seed_user, seed_periods_today[4], "Order", "80.00", planned="80.00")
    return row


def _page(client, address):
    """Return the page at *address*."""
    drawn = client.get(address)
    assert drawn.status_code == 200
    return drawn.get_data(as_text=True)


@pytest.mark.usefixtures("unplanned")
def test_the_grids_cell(auth_client):
    """Its title says what was bought in it, what was set aside and what remains."""
    page = _page(auth_client, "/grid")

    assert "$20.00 / $350.00 -- $250.00 remaining" in page
    assert "$330.00" not in page


def test_its_purchase_list(auth_client, unplanned):
    """The list's foot says what remains under the one purchase in it."""
    purchases = _page(auth_client, f"/transactions/{unplanned.id}/entries")

    assert "$250.00" in purchases
    assert "$330.00" not in purchases


@pytest.mark.usefixtures("unplanned")
def test_what_is_still_due_on_the_dashboard(seed_user):
    """$250.00 of it, and nothing of the order, which is all bought."""
    pulse = compute_pulse_section(dashboard_section(seed_user["user"].id))

    assert pulse["still_due"]["current_period"] == Decimal("250.00")


def test_what_reopening_it_holds_back_again(auth_client, unplanned):
    """Closed at its $20.00, and the question says what an Undo sets aside once more."""
    paid(unplanned)
    db.session.commit()

    assert "the $250.00 left of its budget is held back again" in bills_popup(
        auth_client, unplanned,
    )
