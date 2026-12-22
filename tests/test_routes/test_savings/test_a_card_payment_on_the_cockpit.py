"""
Shekel Budget App -- the savings page draws a card's worked-out payment at its price

task#4586: the adversarial review of task#2677 found no route test
rendering ``/savings`` with a worked-out card payment and asserting a figure.
The grid's is ``tests/test_routes/test_grid/test_a_payoff_with_nothing_to_pay.py``
and the Recurring page's ``tests/test_routes/test_a_scheduled_payment_paid_in_part.py``.

**The example**: paydays every 14 days, today Mar 20 2026 in the Mar 16
paycheck (this package's frozen day), checking holding $1,000.00 and nothing
else planned on it.  A Visa is added through its door owing $500.00 today, so
its payoff row is made with it (task#2933): the next payday, Mar 30, pays
what the card owes at the end of Mar 29, $500.00, and every payday after it
$0.00.  A year on (26 paychecks), checking holds 1,000 - 500 = $500.00.  The
card's tile states its next payment, Mar 30 at $500.00, where it drew a
horizon until ruling#5672 (step#1035).
"""

import re

import pytest

from app.extensions import db
from app.models.account import Account
from app.models.ref import AccountType
from tests.test_routes.test_savings._helpers import _card_tile

#: One tile's caption on the savings page: its last horizon and the figure.
_HORIZON = re.compile(
    r'<span>\s*([^<]+?)\s*<span class="font-mono">([^<]+)</span></span>',
)


def _caption(html, page):
    """The tile linking *page*, its last horizon and figure, read from the savings page.

    Args:
        html: The page.
        page: The address the tile links: checking's ``/accounts/<id>/details``.

    Returns:
        ``(label, figure)`` as drawn.
    """
    start = html.index(f'href="{page}"')
    cap = html.index('<div class="acct-cell__cap">', start)
    found = _HORIZON.search(html, cap, html.index("</div>", cap))
    return found.group(1), found.group(2)


@pytest.fixture(name="paydays")
def _paydays(seed_schedule_at_cadence):
    """Forty paychecks 14 days apart, today in the fifth, so a year's horizon is saved."""
    return seed_schedule_at_cadence(14)


@pytest.mark.usefixtures("paydays")
def test_checking_and_the_card_a_year_on_read_the_payoffs_price(
    app, auth_client, seed_user,
):
    """Checking reads 1 year $500 and the card's next payment $500.00: the payoff's price on both.

    Priced at $0.00, the payoff would leave checking at $1,000 a year on and
    the card's tile would name a $0.00 payment; at any figure but $500.00 the
    two tiles disagree with what the card owes.
    """
    with app.app_context():
        card_type = db.session.query(AccountType).filter_by(
            name="Credit Card", user_id=None,
        ).one()
        added = auth_client.post("/accounts", data={
            "name": "Visa", "account_type_id": card_type.id, "anchor_balance": "500.00",
        }, follow_redirects=True)
        assert "Account &#39;Visa&#39; created." in added.get_data(as_text=True)
        card = db.session.query(Account).filter_by(
            user_id=seed_user["user"].id, name="Visa",
        ).one()

        response = auth_client.get("/savings")

        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert _caption(
            html, f"/accounts/{seed_user['account'].id}/details",
        ) == ("1 year", "$500")
        assert _card_tile(html, card.id) == (None, "Next payment Mar 30 \u00b7 $500.00")
