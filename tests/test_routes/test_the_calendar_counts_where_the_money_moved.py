"""
Shekel Budget App -- the analytics calendar counts each payment on the account it left

Ruling plan#4938 (task plan#4808): the calendar's day, month and year figures
add what each item MOVED on the balance account, as the grid's totals do,
whichever account its row is on.  They added a checking row's whole figure, so
money bought on the card counted there and again in the card's payment, and a
Savings bill paid from checking counted nowhere.  And an item is drawn as the
grid draws it: Credit for a row put on the card, where the calendar said Paid
(finding plan#3063).

**The setting.**  ``seed_periods``' paydays are Jan 2, Jan 16, Jan 30 and
fortnightly on; checking opens at $1,000.00 and Savings at $500.00.  The Visa is
added owing nothing on Jan 3 with its one payment, which pays on each payday
what the card owes the day before.  Every act is made through its door on Jan
10, and every row is in the Jan 2 paycheck: a bill due Jan 7, an envelope drawn
on Jan 2, a purchase made Jan 7.  So the card's Jan 16 payment is that paycheck's
purchases on it.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import calendar_service, entry_service
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    grid_balance_view,
)
from tests._cards import add_card_with_its_payoff
from tests._legacy_credit import plant_old_flagged_purchase
from tests._test_helpers import (
    add_txn,
    create_account_of_type,
    freeze_today,
    generate_row_of,
    make_expense_template,
    typed,
)

_TODAY = date(2026, 1, 10)
_ZERO = Decimal("0")


@dataclass
class _World:
    """The owner, their three accounts, the Jan 2 paycheck and a logged-in client."""

    client: object
    seed_user: dict
    period: object
    card: Account
    savings: Account

    @property
    def checking(self) -> Account:
        """The balance account, the owner's primary."""
        return self.seed_user["account"]

    def bill(self, name, amount, **where) -> Transaction:
        """A row of *amount* due Jan 7, on checking unless *where* names an account."""
        row = add_txn(
            db.session, self.seed_user, self.period, name, Decimal(amount),
            due_date=date(2026, 1, 7), **where,
        )
        db.session.commit()
        return row

    def envelope(self, amount, **where) -> Transaction:
        """A Groceries envelope of *amount*, on checking unless *where* names an account."""
        row = generate_row_of(make_expense_template(
            db.session, self.seed_user, amount=amount, name="Groceries",
            category_key="Groceries", is_envelope=True, **where,
        ), self.period)
        db.session.commit()
        return row

    def buy(self, row, amount, **tender) -> None:
        """Record a Jan 7 purchase of *amount* under *row* through its door."""
        self.post(f"/transactions/{row.id}/entries", **{
            "amount": amount, "direction": "charge", "description": "Kroger",
            "purchased_on": "2026-01-07", **tender,
        })

    def paid(self, row, account=None) -> None:
        """Press Paid (or Received) on *row*, from *account* when one is named."""
        tender = {} if account is None else {"tender_account_id": str(account.id)}
        self.post(f"/transactions/{row.id}/mark-done", **tender)

    def post(self, url, **data) -> None:
        """POST *data* to *url* and require the door to take it."""
        response = self.client.post(url, data=data)
        assert response.status_code == 200, response.get_data(as_text=True)[:500]

    def january(self, account=None) -> calendar_service.MonthSummary:
        """January's month view behind *account*'s balance line, checking's by default."""
        db.session.expire_all()
        return calendar_service.get_month_detail(
            self.seed_user["user"].id, 2026, 1,
            account_id=None if account is None else account.id,
            today=_TODAY, user_settings=None,
        )


@pytest.fixture(name="world")
def _world(auth_client, seed_user, seed_periods, monkeypatch):
    """Checking, Savings and the Visa with its payment, the day held at Jan 10."""
    freeze_today(monkeypatch, date(2026, 1, 3))
    card = add_card_with_its_payoff(seed_user, added_on=date(2026, 1, 3))
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("500.00"),
    )
    db.session.commit()
    freeze_today(monkeypatch, _TODAY)
    return _World(auth_client, seed_user, seed_periods[0], card, savings)


def _put_on_the_card(world):
    """A $75.00 checking bill, Credit pressed."""
    row = world.bill("Dining", "75.00")
    world.post(f"/transactions/{row.id}/mark-credit")


def _swiped_in_an_open_envelope(world):
    """A $500.00 checking envelope with $165.00 of it bought on the Visa."""
    world.buy(world.envelope("500.00"), "165.00", is_credit="true")


def _swiped_in_a_closed_envelope(world):
    """That envelope with $100.00 more bought from checking, then closed."""
    row = world.envelope("500.00")
    world.buy(row, "165.00", is_credit="true")
    world.buy(row, "100.00")
    world.paid(row)


def _flagged(world) -> Transaction:
    """A $500.00 checking envelope holding an old $165.00 CC line, its payback made."""
    row = world.envelope("500.00")
    plant_old_flagged_purchase(
        row.id, world.seed_user["user"].id, entry_service.EntryDetails(
            figure=typed(Decimal("165.00")), description="Kroger",
            purchased_on=date(2026, 1, 7),
        ),
    )
    db.session.commit()
    return row


def _flagged_in_a_closed_envelope(world):
    """That old CC line's envelope, closed on it alone."""
    world.paid(_flagged(world))


def _checking_bill_paid_from_savings(world):
    """A $120.00 checking bill marked Paid from Savings."""
    world.paid(world.bill("Vet", "120.00"), world.savings)


def _card_bill_paid_from_checking(world):
    """A $120.00 bill that lives on the Visa, marked Paid from checking."""
    world.paid(world.bill("Phone", "120.00", account=world.card), world.checking)


def _savings_bill_paid_from_checking(world):
    """A $120.00 bill that lives on Savings, marked Paid from checking."""
    world.paid(world.bill("Vet", "120.00", account=world.savings), world.checking)


def _card_envelope_bought_from_checking(world):
    """A $200.00 envelope on the Visa with $40.00 of it bought from checking."""
    world.buy(
        world.envelope("200.00", account=world.card), "40.00",
        account_id=str(world.checking.id),
    )


def _savings_envelope_bought_from_checking(world):
    """A $200.00 envelope on Savings with $40.00 of it bought from checking, not posted."""
    world.buy(
        world.envelope("200.00", account=world.savings), "40.00",
        account_id=str(world.checking.id),
    )


def _bought_past_the_budget(world):
    """A $100.00 checking envelope with $130.00 bought, still open."""
    world.buy(world.envelope("100.00"), "130.00")


def _bought_past_the_budget_and_refunded(world):
    """That envelope with $40.00 of the $130.00 refunded."""
    row = world.envelope("100.00")
    world.buy(row, "130.00")
    world.buy(row, "40.00", direction="refund")


def _income_received_into_savings(world):
    """$200.00 expected into checking, Received into Savings."""
    world.paid(world.bill("Bonus", "200.00", is_income=True), world.savings)


def _savings_income_received_into_checking(world):
    """$200.00 expected into Savings, Received into checking."""
    world.paid(
        world.bill("Bonus", "200.00", is_income=True, account=world.savings),
        world.checking,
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

    make: Callable[[_World], None]
    counted: tuple[str, str]
    day: int
    line: tuple[str, str, tuple[str, ...], str]


_CASES = [
    # 0 for the bill, then the Jan 16 payment of it.  It read 150.
    _Case(_put_on_the_card, ("0", "75.00"), 7,
          ("Dining", "75.00", ("Visa",), "Credit")),
    # 500 - 165 = 335 still checking's, then the 165 payment.  It read 665.
    _Case(_swiped_in_an_open_envelope, ("0", "500.00"), 2,
          ("Groceries", "500.00", ("Visa",), "Projected")),
    # The 100 from checking, then the 165 payment.  It read 430.
    _Case(_swiped_in_a_closed_envelope, ("0", "265.00"), 2,
          ("Groceries", "265.00", ("Visa",), "Paid")),
    # 500 - 165 = 335, then the line's 165 payback.  It read 665.
    _Case(_flagged, ("0", "500.00"), 2,
          ("Groceries", "500.00", (), "Projected")),
    # 0 for the flagged line, then its 165 payback.  It read 330.
    _Case(_flagged_in_a_closed_envelope, ("0", "165.00"), 2,
          ("Groceries", "165.00", (), "Paid")),
    # Savings paid it.  It read 120.
    _Case(_checking_bill_paid_from_savings, ("0", "0.00"), 7,
          ("Vet", "120.00", ("Savings",), "Paid")),
    # Checking paid it, and the Visa owes nothing for it.  It read 0.
    _Case(_card_bill_paid_from_checking, ("0", "120.00"), 7,
          ("Phone", "120.00", ("Visa",), "Paid")),
    # Checking paid it.  It read 0, the row not drawn.
    _Case(_savings_bill_paid_from_checking, ("0", "120.00"), 7,
          ("Vet", "120.00", ("Savings",), "Paid")),
    # 40 from checking, then the payment of the 160 left on the Visa.  It read 160.
    _Case(_card_envelope_bought_from_checking, ("0", "200.00"), 2,
          ("Groceries", "200.00", ("Visa",), "Projected")),
    # The 40 alone: the other 160 is Savings'.  The row was not drawn.
    _Case(_savings_envelope_bought_from_checking, ("0", "40.00"), 2,
          ("Groceries", "200.00", ("Savings",), "Projected")),
    # What was bought, past the 100 budgeted.  It read 100.
    _Case(_bought_past_the_budget, ("0", "130.00"), 2,
          ("Groceries", "130.00", (), "Projected")),
    # 130 - 40 = 90 bought and 10 of the 100 still held back.
    _Case(_bought_past_the_budget_and_refunded, ("0", "100.00"), 2,
          ("Groceries", "100.00", (), "Projected")),
    # Savings took it.  It read 200 in.
    _Case(_income_received_into_savings, ("0.00", "0"), 7,
          ("Bonus", "200.00", ("Savings",), "Received")),
    # Checking took it.  It read 0, the row not drawn.
    _Case(_savings_income_received_into_checking, ("200.00", "0"), 7,
          ("Bonus", "200.00", ("Savings",), "Received")),
]


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.make.__name__[1:])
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
    january = world.january()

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
    _put_on_the_card(world)

    january = world.january(world.card)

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
    assert [e.name for e in world.january().day_entries[7]] == ["Vet"]

    db.session.refresh(row)
    response = world.client.patch(f"/transactions/{row.id}", data={
        "status_id": str(ref_cache.status_id(StatusEnum.PROJECTED)),
        "version_id": str(row.version_id),
    })
    assert response.status_code == 200
    db.session.refresh(row)
    assert [(e.account_id, e.settled_on) for e in row.entries] == [
        (world.checking.id, None),
    ]

    january = world.january()

    assert january.day_entries.get(7, []) == []
    assert january.total_expenses == _ZERO


def test_an_old_cc_line_does_not_draw_its_savings_envelope(world):
    """An old CC line made on checking, its envelope since moved to Savings.

    The line still names checking (ruling R-CC36) and moves nothing there: its
    $165.00 payback is what leaves checking, and is all January counts.
    """
    row = _flagged(world)
    row.account_id = world.savings.id
    db.session.commit()

    january = world.january()

    assert "Groceries" not in {
        entry.name for entries in january.day_entries.values() for entry in entries
    }
    assert january.total_expenses == Decimal("165.00")


def test_the_year_counts_a_savings_bill_paid_from_checking(world):
    """The year's Annual Expenses and January's card read the $120.00, the other months $0."""
    _savings_bill_paid_from_checking(world)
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
    _swiped_in_an_open_envelope(world)
    _put_on_the_card(world)

    january = world.january()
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
