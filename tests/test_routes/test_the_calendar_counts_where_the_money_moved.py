"""
Shekel Budget App -- the analytics calendar counts each payment on the account it left

Ruling plan#4938 (task plan#4808): the calendar's day, month and year figures
add what each item MOVED on the balance account, as the grid's totals do,
whichever account its row is on.  They added a checking row's whole figure, so
money bought on the card counted there and again in the card's payment, and a
Savings bill paid from checking counted nowhere.  And an item is drawn as the
grid draws it: Credit for a row put on the card, where the calendar said Paid
(finding plan#3063).

**The setting** is :mod:`tests._money_moved`'s, whose shapes these are, every act
made through its door on Jan 10.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import calendar_service
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    grid_balance_view,
)
from tests import _money_moved as money_moved

_TODAY = date(2026, 1, 10)
_ZERO = Decimal("0")


def _january(world, account=None) -> calendar_service.MonthSummary:
    """January's month view behind *account*'s balance line, checking's by default."""
    db.session.expire_all()
    return calendar_service.get_month_detail(
        world.seed_user["user"].id, 2026, 1,
        account_id=None if account is None else account.id,
        today=_TODAY, user_settings=None,
    )


@pytest.fixture(name="world")
def _world(auth_client, seed_user, seed_periods, monkeypatch):
    """Checking, Savings and the Visa with its payment, the day held at Jan 10."""
    return money_moved.make_world(
        auth_client, seed_user, seed_periods[0], monkeypatch, today=_TODAY,
    )


@dataclass(frozen=True)
class _Case:
    """One shape: what January counts, and how its line is drawn.

    Attributes:
        make: The acts that make it.
        counted: January's ``(income, expenses)`` on checking.
        day: The day the item is drawn on.
        line: Its ``(name, figure, chips, status)``.
    """

    make: Callable[[money_moved.World], None]
    counted: tuple[str, str]
    day: int
    line: tuple[str, str, tuple[str, ...], str]


_CASES = [
    # 0 for the bill, then the Jan 16 payment of it.  It read 150.
    _Case(money_moved.put_on_the_card, ("0", "75.00"), 7,
          ("Dining", "75.00", ("Visa",), "Credit")),
    # 500 - 165 = 335 still checking's, then the 165 payment.  It read 665.
    _Case(money_moved.swiped_in_an_open_envelope, ("0", "500.00"), 2,
          ("Groceries", "500.00", ("Visa",), "Projected")),
    # The 100 from checking, then the 165 payment.  It read 430.
    _Case(money_moved.swiped_in_a_closed_envelope, ("0", "265.00"), 2,
          ("Groceries", "265.00", ("Visa",), "Paid")),
    # 500 - 165 = 335, then the line's 165 payback.  It read 665.
    _Case(money_moved.flagged, ("0", "500.00"), 2,
          ("Groceries", "500.00", (), "Projected")),
    # 0 for the flagged line, then its 165 payback.  It read 330.
    _Case(money_moved.flagged_in_a_closed_envelope, ("0", "165.00"), 2,
          ("Groceries", "165.00", (), "Paid")),
    # Savings paid it.  It read 120.
    _Case(money_moved.checking_bill_paid_from_savings, ("0", "0.00"), 7,
          ("Vet", "120.00", ("Savings",), "Paid")),
    # Checking paid it, and the Visa owes nothing for it.  It read 0.
    _Case(money_moved.card_bill_paid_from_checking, ("0", "120.00"), 7,
          ("Phone", "120.00", ("Visa",), "Paid")),
    # Checking paid it.  It read 0, the row not drawn.
    _Case(money_moved.savings_bill_paid_from_checking, ("0", "120.00"), 7,
          ("Vet", "120.00", ("Savings",), "Paid")),
    # 40 from checking, then the payment of the 160 left on the Visa.  It read 160.
    _Case(money_moved.card_envelope_bought_from_checking, ("0", "200.00"), 2,
          ("Groceries", "200.00", ("Visa",), "Projected")),
    # The 40 alone: the other 160 is Savings'.  The row was not drawn.
    _Case(money_moved.savings_envelope_bought_from_checking, ("0", "40.00"), 2,
          ("Groceries", "200.00", ("Savings",), "Projected")),
    # What was bought, past the 100 budgeted.  It read 100.
    _Case(money_moved.bought_past_the_budget, ("0", "130.00"), 2,
          ("Groceries", "130.00", (), "Projected")),
    # 130 - 40 = 90 bought and 10 of the 100 still held back.
    _Case(money_moved.bought_past_the_budget_and_refunded, ("0", "100.00"), 2,
          ("Groceries", "100.00", (), "Projected")),
    # Savings took it.  It read 200 in.
    _Case(money_moved.income_received_into_savings, ("0.00", "0"), 7,
          ("Bonus", "200.00", ("Savings",), "Received")),
    # Checking took it.  It read 0, the row not drawn.
    _Case(money_moved.savings_income_received_into_checking, ("200.00", "0"), 7,
          ("Bonus", "200.00", ("Savings",), "Received")),
]


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.make.__name__)
def test_january_counts_what_moved_on_checking(world, case):
    """January adds what left or reached checking, as its balance and the grid do.

    The figure is stated by hand in :data:`_CASES` and held against two
    readings beside it: the fall of checking's balance from Jan 2 to Jan 31,
    and the grid's subtotals over January's three paychecks.  The line keeps
    the item's whole figure, chipped with each other account its money is on,
    under the status the grid draws.
    """
    income, expenses = (Decimal(figure) for figure in case.counted)

    case.make(world)
    january = _january(world)

    assert (january.total_income, january.total_expenses) == (income, expenses)
    ctx = BalanceContext.build(world.seed_user["user"].id, as_of=_TODAY)
    assert (
        cash_balance_at(world.checking, ctx, date(2026, 1, 31))
        - cash_balance_at(world.checking, ctx, date(2026, 1, 2))
    ) == income - expenses
    columns = list(grid_balance_view(world.checking, ctx).columns.values())[:3]
    assert (
        sum(column.income for column in columns),
        sum(column.expense for column in columns),
    ) == (income, expenses)

    name, figure, chips, status = case.line
    assert [
        (entry.name, entry.amount, tuple(a.name for a in entry.other_accounts),
         entry.status_name, entry.is_paid)
        for entry in january.day_entries[case.day] if entry.name == name
    ] == [(name, Decimal(figure), chips, status, status in ("Paid", "Received"))]


def test_the_cards_own_calendar_counts_the_bill_put_on_it(world):
    """Seen from the Visa, the $75.00 Dining bill is $75.00 out and its payment $75.00 in.

    The bill's row is on checking, so the Visa's calendar counted it as
    nothing; its money is the Visa's, and its chip now names checking.
    """
    money_moved.put_on_the_card(world)

    january = _january(world, world.card)

    assert (january.total_income, january.total_expenses) == (
        Decimal("75.00"), Decimal("75.00"),
    )
    assert [
        (entry.name, entry.on_balance, [a.name for a in entry.other_accounts])
        for entry in january.day_entries[7]
    ] == [("Dining", Decimal("75.00"), ["Checking"])]


def test_a_savings_bill_whose_payment_was_undone_is_not_drawn(world):
    """Paid from checking, then set back to Projected: checking's calendar drops it.

    The undone payment is kept as a record, with no day, still naming checking
    (ruling R-BAL61).  It moves nothing, so the row is Savings' alone again.
    """
    row = world.bill("Vet", "120.00", account=world.savings)
    world.paid(row, world.checking)
    assert [e.name for e in _january(world).day_entries[7]] == ["Vet"]

    world.undo(row)
    assert [entry.account_id for entry in row.entries] == [world.checking.id]

    january = _january(world)

    assert january.day_entries.get(7, []) == []
    assert january.total_expenses == _ZERO


def test_an_old_cc_line_does_not_draw_its_savings_envelope(world):
    """An old CC line made on checking, its envelope since moved to Savings.

    The line still names checking (ruling R-CC36) and moves nothing there: its
    $165.00 payback is what leaves checking, and is all January counts.
    """
    row = money_moved.flagged(world)
    row.account_id = world.savings.id
    db.session.commit()

    january = _january(world)

    assert "Groceries" not in {
        entry.name for entries in january.day_entries.values() for entry in entries
    }
    assert january.total_expenses == Decimal("165.00")


def test_the_year_counts_a_savings_bill_paid_from_checking(world):
    """The year's Annual Expenses and January's card read the $120.00, the other months $0."""
    money_moved.savings_bill_paid_from_checking(world)
    db.session.expire_all()

    year = calendar_service.get_year_overview(
        world.seed_user["user"].id, 2026, user_settings=None,
    )

    assert year.annual_expenses == Decimal("120.00")
    assert [month.total_expenses for month in year.months] == [
        Decimal("120.00"), *([_ZERO] * 11),
    ]


def test_the_page_reads_one_january_with_both_shapes(world):
    """Ruling plan#4938's example: $815.00 out until it, $575.00 since.

    A $500.00 Groceries envelope with $165.00 bought on the Visa, and the
    $75.00 Dining bill put on it.  Through Jan 10: 500 - 165 = $335.00, the
    Dining bill adding nothing.  After it, the Jan 16 payment of 165 + 75 =
    $240.00.  335 + 240 = $575.00.  Dining is chipped Visa and reads Credit,
    with no Paid tick; Groceries is listed at its whole $500.00.
    """
    money_moved.swiped_in_an_open_envelope(world)
    money_moved.put_on_the_card(world)

    january = _january(world)
    assert january.total_expenses == Decimal("575.00")

    response = world.client.get(
        "/analytics/calendar?view=month&year=2026&month=1",
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    # The chip pairs in page order: So far, then Remaining.
    assert re.findall(
        r'chip-pair-label">Expenses</span>\s*<span class="calendar-day-expense">([^<]+)<',
        html,
    ) == ["$335.00", "$240.00"]
    detail = html[html.index('<template data-detail-day="7">'):]
    detail = detail[:detail.index("</template>")]
    assert re.findall(r'class="flag-chip[^>]*>([^<]+)<', detail) == ["Visa"]
    assert re.findall(r'class="badge ([\w-]+)">\s*(\w+)\s*<', detail) == [
        ("bg-secondary", "Credit"),
    ]
    assert 'title="Paid"' not in html
    detail = html[html.index('<template data-detail-day="2">'):]
    assert "$500.00" in detail[:detail.index("</template>")]
