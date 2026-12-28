"""
Shekel Budget App -- the dashboard draws a bill on the card outside "still due"

ruling#3524 (task#3528): the due-soon street lists a bill on the card, and the
still-due figures count only what leaves the balance account.  No bill names the
account its money is on (ruling#6211): each drew the card's name beside its own
from task#3528 until step#6210.  The service-level figures are
:mod:`tests.test_services.test_the_dashboard_counts_a_card_purchase_once`;
this grades what the page renders.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from tests import _money_moved as money_moved
from tests._test_helpers import (
    create_account_of_type,
    current_pay_period,
    one_off_row_of,
)


def _expense_on(seed_user, period, account, name, amount, due_date):
    """Place a projected one-off EXPENSE row on *account* in *period*."""
    return one_off_row_of(
        period, name=name, amount=Decimal(amount),
        user_id=seed_user["user"].id, account_id=account.id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        due_date=due_date,
    )


def _street_items(html):
    """Every bill the street draws, as ``(all it says before its figure, figure)``."""
    return [
        (" ".join(re.sub(r"<[^>]+>", " ", said).split()), " ".join(figure.split()))
        for said, figure in re.findall(
            r'<span class="street__bill[^"]*">(.*?)'
            r'<span class="street__amount font-mono">(.*?)</span>',
            html, flags=re.DOTALL,
        )
        if "Period ends" not in said
    ]


@pytest.mark.usefixtures("seed_periods_today")
def test_a_bill_on_the_card_is_drawn_and_left_out_of_still_due(app, auth_client, seed_user):
    """Rent $300.00 on checking and the phone $45.00 on the card, both this paycheck.

    The page states $300.00 still due and never $345.00, and each bill says
    its name and its figure, the phone's not naming the card.
    """
    with app.app_context():
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Rewards Card",
            anchor_balance=Decimal("-500.00"),
        )
        period = current_pay_period(seed_user["user"].id)
        _expense_on(
            seed_user, period, seed_user["account"], "Rent", "300.00",
            period.start_date + timedelta(days=1),
        )
        _expense_on(
            seed_user, period, card, "Phone", "45.00",
            period.start_date + timedelta(days=2),
        )
        db.session.commit()

        resp = auth_client.get("/dashboard")

        assert resp.status_code == 200
        html = resp.data.decode()
        assert "$300.00" in html
        assert "$345.00" not in html
        assert _street_items(html) == [("Rent", "$300.00"), ("Phone", "$45.00")]


def test_an_envelope_bought_in_part_on_the_card_owes_the_rest(
    auth_client, seed_user, seed_periods, monkeypatch,
):
    """A $500.00 checking envelope, $165.00 of it on the Visa: $335.00 still due.

    Still due is what checking still pays, 500 - 165 = 335.  The street says
    the envelope's name and its two figures, and does not name the Visa.
    """
    world = money_moved.make_world(
        auth_client, seed_user, seed_periods[0], monkeypatch,
        today=date(2026, 1, 8),
    )
    money_moved.swiped_in_an_open_envelope(world)

    html = auth_client.get("/dashboard").data.decode()

    assert _street_items(html) == [("Groceries", "$165.00 / $500.00")]
    still_due = html.index("Still due this period")
    assert "$335.00" in html[still_due:still_due + 200]
