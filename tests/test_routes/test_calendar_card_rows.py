"""
Shekel Budget App -- the calendar draws a row on the card, in no total

ruling#3526 (task#3529): the analytics calendar's day, month and
year figures count what leaves the balance account, and a row on another
member of the set is drawn and not counted.  No row names the account its money
is on (ruling#6211): each drew that account's name beside its own from
task#3529 until step#6210.  The service-level figures are
:mod:`tests.test_services.test_the_calendar_counts_a_card_purchase_once`
and, for a row whose money is on another account than the row,
:mod:`tests.test_routes.test_the_calendar_counts_where_the_money_moved`;
this grades what the page renders.

January 2026 is ``seed_periods``' first paycheck's, and the day is held at
2026-03-20, so January is wholly past: its So far chip is the full month.
"""

import re
from datetime import date
from decimal import Decimal

from app.extensions import db
from tests._test_helpers import add_txn, create_account_of_type, freeze_today


def _january(seed_user, seed_periods):
    """Rent $300.00 on checking Jan 6 and the phone $45.00 on the card Jan 7, projected."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Rewards Card",
        anchor_balance=Decimal("-500.00"),
    )
    add_txn(
        db.session, seed_user, seed_periods[0], "Rent", Decimal("300.00"),
        due_date=date(2026, 1, 6),
    )
    add_txn(
        db.session, seed_user, seed_periods[0], "Phone", Decimal("45.00"),
        due_date=date(2026, 1, 7), account=card,
    )
    db.session.commit()


def test_the_month_draws_the_cards_row_and_counts_only_the_checking_rows(
    app, auth_client, seed_user, seed_periods, monkeypatch,
):
    """The So far chip reads Expenses $300.00, never $345.00; Phone is drawn twice.

    Once on its Jan 7 day cell, its name then its amount, and once in that
    day's detail table; neither names the card it is on.
    """
    freeze_today(monkeypatch, date(2026, 3, 20))
    with app.app_context():
        _january(seed_user, seed_periods)

        resp = auth_client.get(
            "/analytics/calendar?view=month&year=2026&month=1",
            headers={"HX-Request": "true"},
        )

        assert resp.status_code == 200
        html = resp.data.decode()
        # So far, the month's first chip pair: Income 0.00, Expenses 300.00.
        assert re.findall(
            r'chip-pair-label">Expenses</span>\s*<span class="calendar-day-expense">([^<]+)<',
            html,
        ) == ["$300.00"]
        assert "$345.00" not in html
        assert re.findall(
            r'Phone\s*</span>\s*<span class="calendar-flow-amt[^"]*">([^<]+)</span>',
            html,
        ) == ["$45"]
        detail = html[html.index('<template data-detail-day="7">'):]
        assert "<td>Phone</td>" in detail[:detail.index("$45.00")]
        assert "Rewards Card" not in html


def test_the_year_counts_only_the_checking_rows(
    app, auth_client, seed_user, seed_periods, monkeypatch,
):
    """January's card and the year's Annual Expenses read $300, the phone in neither."""
    freeze_today(monkeypatch, date(2026, 3, 20))
    with app.app_context():
        _january(seed_user, seed_periods)

        resp = auth_client.get(
            "/analytics/calendar?view=year&year=2026",
            headers={"HX-Request": "true"},
        )

        assert resp.status_code == 200
        html = resp.data.decode()
        # January's card (whole dollars) and the year's line, Rent's 300 alone;
        # the other eleven months' cards each read $0.
        expenses = re.findall(r'calendar-day-expense">(\$[\d,.]+)<', html)
        assert [e for e in expenses if e != "$0"] == ["$300", "$300.00"]
        assert len(expenses) == 13
        assert "$345" not in html
