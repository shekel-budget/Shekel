"""How the Spending page says a paycheck's one-time expenses went against its Unplanned money.

ruling#7575 (step#6129).  $350.00 is set aside in the paycheck of January 2, 2026.  Which
expenses are measured together is
:mod:`tests.test_services.test_spending_report_service.test_one_time_expenses_measured_together`'s.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from tests._events import paid
from tests._unplanned import bought_once, set_aside
from tests.figures.page import parsed


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods):
    """The $350.00 set aside in the first paycheck, still open."""
    _item, (row,) = set_aside(seed_user, seed_periods[0])
    return row


def _surprises(client):
    """What January's Estimate Surprises card says, whole."""
    page = client.get(
        "/analytics/spending?year=2026&month=1", headers={"HX-Request": "true"},
    )
    assert page.status_code == 200
    (card,) = [
        card for card in parsed(page.get_data(as_text=True)).inside("card")
        if card.text().startswith("Estimate Surprises")
    ]
    return card.text()


def test_it_is_named_by_its_paycheck(auth_client, seed_user, unplanned):
    """A $360.00 order out of $350.00: 360 - 350 = $10.00 over.

    Every other line has its category there.
    """
    bought_once(seed_user, unplanned.pay_period, "Order", "360.00", planned="360.00")
    paid(unplanned)
    db.session.commit()

    assert _surprises(auth_client) == (
        "Estimate Surprises net +$10.00 "
        "Unplanned +$10.00 Jan 2 paycheck · est $350.00 → $360.00"
    )


@pytest.mark.parametrize("cost, says", [
    ("50.00", "Estimate Surprises No estimate surprises this window; everything paid or "
              "closed matched its estimate."),
    ("65.00", "Estimate Surprises No estimate surprises this window."),
])
def test_an_empty_list_says_all_matched_only_when_it_did(
    auth_client, seed_user, unplanned, cost, says,
):
    """Tires planned at $50.00 that came out of the $350.00, which is still open."""
    tires = bought_once(
        seed_user, unplanned.pay_period, "Tires", planned="50.00", is_envelope=False,
    )
    paid(tires, amount=Decimal(cost))
    db.session.commit()

    assert _surprises(auth_client) == says
