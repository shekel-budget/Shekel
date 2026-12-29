"""
Shekel Budget App -- a card's cash back reads as spending lower, never as income (step#1038)

ruling#5373: "The card's grid shows Total Expenses -$15 and Total Income $0;
the income statement shows spending $15 lower and no income; the Spending
report shows -$15 in that category."  ruling#5812: "all cash back counts under
one category he picks for the item, Uncategorized until he does."

One redemption of $25.00, recorded through the Redeem door on the card's page,
read on every screen that counts money by its kind: the card's own grid and
checking's, the income statement, the Spending report and the calendar.  Then
the owner files the item under a category from the redemption's own row, and
the two reports move it there.

**The card** is :mod:`tests.test_routes.test_card_cash_back_redeem`'s, with
$2,000.00 of groceries posted on it 3 days ago: 3.00 + 30.00 = $33.00 of cash
back, so $25.00 is covered.  The figures are invented, none the owner's.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.ledger_report_service import (
    StatementWindow,
    compute_income_statement,
)
from app.services.spending_report_service import (
    SpendingWindow,
    compute_spending_report,
)
from app.utils.dates import display_today
from tests._card_items import held_cash_back_item
from tests._empty import EMPTY_LIST
from tests._events import events_of
from tests._statement_forms import form_fields
from tests.test_routes._grid_rows import row_figures
from tests.test_routes.test_card_cash_back_redeem import _redeem, _redemptions, _row_of
from tests.test_routes.test_card_rewards_card import _card, _period, _posted

_HTMX = {"HX-Request": "true"}


@pytest.fixture(name="redeemed")
def _redeemed(auth_client, seed_user, seed_periods_today):
    """$25.00 redeemed today on the card, by hand.

    Returns:
        ``(card, row, paycheck)``: the card, the item's row holding the
        redemption, and the paycheck it is in.
    """
    today = display_today()
    card = _card(seed_user, threshold=None, opening="3.00")
    _posted(seed_user, seed_periods_today, card, "2000.00", today - timedelta(days=3))
    _redeem(auth_client, card, "25.00")
    (redemption,) = _redemptions(card)
    assert redemption.amount == Decimal("-25.00")
    return card, _row_of(redemption), _period(seed_periods_today, today)


def _statement(seed_user, paycheck):
    """The paycheck's income statement, on a fresh pass."""
    return compute_income_statement(
        BalanceContext.build(seed_user["user"].id, as_of=display_today()),
        StatementWindow(
            window_type="pay_period", period_id=paycheck.id, month=None, year=None,
        ),
    )


def _spending(seed_user, row):
    """The Spending report of the month *row* is due in, on a fresh pass."""
    return compute_spending_report(
        BalanceContext.build(seed_user["user"].id),
        SpendingWindow(
            window_type="month", month=row.due_date.month, year=row.due_date.year,
        ),
        user_settings=None,
    )


def _cash_back_items(report):
    """Every ``(group, item, amount)`` of *report* that is not the groceries."""
    return [
        (group.group_name, item.item_name, item.amount)
        for group in report.breakdown for item in group.items
        if item.amount < 0
    ]


def _file_under(auth_client, row, category):
    """Pick *category* on *row*'s full-edit card and Save, every other control as drawn."""
    door = f"/transactions/{row.id}"
    card = auth_client.get(f"{door}/full-edit").get_data(as_text=True)
    fields = MultiDict(form_fields(card, door, attribute="hx-patch"))
    assert fields["category_id"] == ""
    fields["category_id"] = str(category.id)
    response = auth_client.patch(door, data=fields)
    assert response.status_code == 200, response.get_data(as_text=True)
    db.session.expire_all()


class TestTheGrid:
    """The card's own grid, and checking's beside it."""

    def test_the_cards_grid_counts_it_as_spending_lower(
        self, auth_client, redeemed,
    ):
        """Total Income $0; Total Expenses 2,000.00 - 25.00 = $1,975, or -$25 alone."""
        card, row, paycheck = redeemed
        in_this_paycheck = sum(
            (
                sum(moved.amount for moved in events_of(one))
                for one in db.session.query(Transaction).filter_by(
                    account_id=card.id, pay_period_id=paycheck.id,
                )
            ),
            Decimal("0.00"),
        )
        # The groceries are this paycheck's, or the one before's when today is
        # within 3 days of the payday.
        assert in_this_paycheck in (Decimal("1975.00"), Decimal("-25.00"))
        shown = f"{abs(in_this_paycheck):,.0f}"

        page = auth_client.get(
            f"/grid?account_id={card.id}&periods=1&offset=0",
        ).get_data(as_text=True)

        assert f'id="txn-cell-{row.id}-{row.pay_period_id}"' in page
        assert row_figures(page, "Total Income") == ["$0"]
        assert row_figures(page, "Total Expenses") == [
            f"${shown}" if in_this_paycheck > 0 else f"-${shown}",
        ]

    def test_the_grid_of_checking_counts_none_of_it(self, auth_client, redeemed):
        """Drawn there with the card's rows, in no total of checking's."""
        _, row, _paycheck = redeemed

        page = auth_client.get("/grid?periods=1&offset=0").get_data(as_text=True)

        assert f'id="txn-cell-{row.id}-{row.pay_period_id}"' in page
        assert row_figures(page, "Total Income") == ["$0"]
        assert row_figures(page, "Total Expenses") == ["$0"]


class TestTheIncomeStatement:
    """Spending $25.00 lower, in the item's category, and no income."""

    def test_it_is_an_expense_line_below_zero_and_no_income(
        self, auth_client, seed_user, redeemed,
    ):
        """No income line at all; the one line below zero is -$25.00, Uncategorized.

        The groceries are on a line of their own whether they are in this
        paycheck, from the Thursday of its first week, or in the one before
        (``_posted`` files them), so the figure is the redemption alone every day.
        """
        _, _row, paycheck = redeemed

        report = _statement(seed_user, paycheck)

        assert report.income.lines == EMPTY_LIST
        assert report.income.total == Decimal("0.00")
        assert [
            (line.label, line.amount) for line in report.expense.lines
            if line.amount < 0
        ] == [("Uncategorized Expense", Decimal("-25.00"))]
        page = auth_client.get(
            f"/analytics/income-statement?window=pay_period&period_id={paycheck.id}",
            headers=_HTMX,
        ).get_data(as_text=True)
        assert "-$25.00" in page

    def test_the_category_he_picks_moves_it_there(
        self, auth_client, seed_user, redeemed,
    ):
        """Filed under Rent's category from the row's own card: that line reads -$25.00."""
        _, row, paycheck = redeemed
        rent = seed_user["categories"]["Rent"]

        _file_under(auth_client, row, rent)

        assert [
            (line.label, line.amount)
            for line in _statement(seed_user, paycheck).expense.lines
            if line.amount < 0
        ] == [(rent.display_name, Decimal("-25.00"))]


class TestTheSpendingReport:
    """-$25.00 in the item's category."""

    def test_it_is_a_negative_figure_uncategorized(
        self, auth_client, seed_user, redeemed,
    ):
        """One item below zero, under no category; the month's total $25.00 less for it."""
        _, row, _paycheck = redeemed

        report = _spending(seed_user, row)

        assert [item for _group, _item, item in _cash_back_items(report)] == [
            Decimal("-25.00"),
        ]
        assert report.hero.spent_total == sum(
            (item.amount for group in report.breakdown for item in group.items),
            Decimal("0.00"),
        )
        page = auth_client.get(
            f"/analytics/spending?month={row.due_date.month}&year={row.due_date.year}",
            headers=_HTMX,
        )
        assert page.status_code == 200
        assert re.search(r"-\$25(?:\.00)?\b", page.get_data(as_text=True))

    def test_the_category_he_picks_moves_it_there(
        self, auth_client, seed_user, redeemed,
    ):
        """Filed under Rent's category: that item reads -$25.00."""
        _, row, _paycheck = redeemed
        rent = seed_user["categories"]["Rent"]

        _file_under(auth_client, row, rent)

        assert _cash_back_items(_spending(seed_user, row)) == [
            (rent.group_name, rent.item_name, Decimal("-25.00")),
        ]


class TestTheCategoryIsTheItems:
    """Picked on one row, it files every redemption, past and to come."""

    def test_it_reaches_every_paycheck_and_the_next_redemption(
        self, auth_client, seed_user, seed_periods_today, redeemed,
    ):
        """A redemption in the paycheck before and one after the pick are filed too."""
        card, row, paycheck = redeemed
        rent = seed_user["categories"]["Rent"]
        # The day the groceries posted, or the day before the payday when that
        # is this paycheck's: the paycheck before either way needs its own row.
        before = paycheck.start_date - timedelta(days=1)
        _posted(seed_user, seed_periods_today, card, "1000.00", before)
        _redeem(auth_client, card, "5.00", before)
        other = [
            _row_of(one) for one in _redemptions(card)
            if one.amount == Decimal("-5.00")
        ][0]
        assert other.id != row.id

        _file_under(auth_client, row, rent)
        _redeem(auth_client, card, "1.00")

        item = held_cash_back_item(card.id)
        assert item.category_id == rent.id
        assert [_row_of(one).category_id for one in _redemptions(card)] == [
            rent.id, rent.id, rent.id,
        ]


class TestTheCalendar:
    """The month draws it on the card, in no total of checking's."""

    def test_it_is_in_neither_of_the_months_totals(self, auth_client, redeemed):
        """Drawn in the month, whose Income and Expenses read $0.00."""
        _, row, _paycheck = redeemed

        html = auth_client.get(
            f"/analytics/calendar?view=month&year={row.due_date.year}"
            f"&month={row.due_date.month}",
            headers=_HTMX,
        ).get_data(as_text=True)

        assert "Cash back" in html
        for label, ink in (("Income", "income"), ("Expenses", "expense")):
            figures = re.findall(
                rf'chip-pair-label">{label}</span>\s*'
                rf'<span class="calendar-day-{ink}">([^<]+)<', html,
            )
            assert figures and set(figures) == {"$0.00"}, (label, figures)
