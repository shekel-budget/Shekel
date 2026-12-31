"""Every page that says what is left of the money set aside says one figure (step#6129).

$350.00 is set aside in the running paycheck.  $20.00 was bought straight from it and an
$80.00 order came out of it, so each page says 350 - 20 - 80 = $250.00, and none $330.00.
"""

from decimal import Decimal

import pytest

from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.services.dashboard_service import compute_pulse_section
from tests._carried_envelopes import spend_on_payday
from tests._events import paid
from tests._popups import bills_popup
from tests._test_helpers import dashboard_section
from tests._unplanned import bought_once, set_aside
from tests.figures.page import parsed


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


def _words(page):
    """What *page* says, its tags dropped and each run of space one space."""
    return " ".join(parsed(page).text().replace(" .", ".").split())


@pytest.mark.usefixtures("unplanned")
def test_the_grids_cell(auth_client):
    """Its title says what is left of what, and what was bought straight from it."""
    page = _page(auth_client, "/grid")

    assert "$250.00 left of $350.00 -- $20.00 bought straight from it" in page
    assert "$330.00" not in page


def test_its_window(auth_client, unplanned):
    """What is left at its top, and the button that gives it back."""
    window = " ".join(parsed(bills_popup(auth_client, unplanned)).text().split())

    assert "Left $250.00" in window and "Put $250.00 back" in window
    assert "$330.00" not in window


def test_a_companions_page(companion_client, unplanned):
    """Their row says what is left, to the dollar and to the cent."""
    unplanned.template.companion_visible = True
    db.session.commit()

    page = _page(companion_client, "/companion/")

    assert "$250 left" in _words(page)
    assert "$250.00 left of $350.00" in page
    assert "$330" not in page


@pytest.mark.usefixtures("unplanned")
def test_what_is_still_due_on_the_dashboard(seed_user):
    """$250.00 of it, and nothing of the order, which is all bought."""
    pulse = compute_pulse_section(dashboard_section(seed_user["user"].id))

    assert pulse["still_due"]["current_period"] == Decimal("250.00")


def test_what_reopening_it_holds_back_again(auth_client, unplanned):
    """Closed at its $20.00, and the question says what a Reopen sets aside once more."""
    paid(unplanned)
    db.session.commit()

    assert "The $250.00 left of it is held back again." in bills_popup(auth_client, unplanned)


@pytest.mark.parametrize("left_over, says", [
    (LeftoverAnswerEnum.BACK_TO_CHECKING,
     "Close it at the $20.00 you spent straight from it. The other $250.00 stays in checking. "
     "Nothing is carried."),
    (LeftoverAnswerEnum.CARRIES_OVER, "Settle source at $20.00;"),
])
def test_the_carry_forward_window(auth_client, seed_user, seed_periods_today, left_over, says):
    """Last paycheck's: what the order took is said first, then what happens to the rest."""
    before, running = seed_periods_today[3:5]
    _item, (row, _now) = set_aside(seed_user, before, running, left_over=left_over)
    spend_on_payday(row, "20.00")
    bought_once(seed_user, before, "Order", "80.00", planned="80.00")

    window = _words(_page(auth_client, f"/pay-periods/{before.id}/carry-forward-preview"))

    assert f"One-time expenses took $80.00 of it. {says}" in window
    assert "$250.00" in window and "$330.00" not in window


@pytest.mark.parametrize("orders, says", [
    # Nothing bought inside it: 350 - 80 = $270.00.
    ("80.00", "One-time expenses took $80.00 of it. The other $270.00 stays in checking. "
              "Nothing is carried."),
    ("350.00", "One-time expenses took $350.00 of it. Nothing is left."),
    # $50.00 more than was set aside.
    ("400.00", "One-time expenses came to $400.00. Nothing is left."),
    # A refund alone: 350 + 34.40 = $384.40.
    ("-34.40", "One-time expenses came to -$34.40 with refunds. All $384.40 stays in checking. "
               "Nothing is carried."),
])
def test_the_window_where_nothing_was_bought_inside_it(
    auth_client, seed_user, seed_periods_today, orders, says,
):
    """It never says it closes at $0.00 "you spent": the orders are what was spent."""
    before = seed_periods_today[3]
    set_aside(seed_user, before, left_over=LeftoverAnswerEnum.BACK_TO_CHECKING)
    paid(bought_once(seed_user, before, "Order", orders, planned="50.00"))
    db.session.commit()

    window = _words(_page(auth_client, f"/pay-periods/{before.id}/carry-forward-preview"))

    assert f"Back to checking {says}" in window
    assert "you spent" not in window
