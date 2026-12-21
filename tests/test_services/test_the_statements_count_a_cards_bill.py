"""
Shekel Budget App -- the Statements count a card's bill on its date, marked or not

Plan step **credit_card:CC-6**, its task plan#4583 (rulings **plan#4578** and
**plan#4580**).  A card counts a dated plan item from its own day (ruling
plan#2926), so the ledger books it there against what it was spent on, and a
true-up of the card books only what those items leave unexplained.  Each
statement stops at its reader's day.

**The one example**: a Visa whose books open Jan 1 with $0.00 owed stated Jan 2,
$800.00 of groceries on it dated Jan 3 and never marked, and checking opened at
$1,000.00.  $800.00 owed is stated Jan 20.  Paydays are Jan 2, Jan 16 and Jan 30.
Each figure is computed by hand where it is asserted.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import LedgerAccountClassEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.ledger_lines import (
    LedgerLine,
    accounts_hold_lines,
    category_key,
    linked_key,
    transit_key,
    worked_out_lines,
)
from app.services.ledger_report_service import (
    StatementWindow,
    compute_balance_sheet,
    compute_income_statement,
)
from tests._ledger_reads import route_pass
from tests._test_helpers import add_txn
from tests.test_services.test_card_bill_counts_from_its_date import _envelope, _swipe
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _card, _one_off, _spend, _spent

_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_9 = date(2026, 1, 9)
_JAN_10 = date(2026, 1, 10)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_25 = date(2026, 1, 25)
_JANUARY = StatementWindow("month", month=1, year=2026)


def _sheet(seed_user, as_of, *, read_on=_JAN_25):
    """The balance sheet as of *as_of*, read on *read_on*: each section's rows, and the tie."""
    report = compute_balance_sheet(route_pass(seed_user["user"].id, read_on), as_of)
    return {
        "assets": _rows(report.assets),
        "liabilities": _rows(report.liabilities),
        "equity": _rows(report.equity),
        "in balance": report.tie_out.in_balance,
    }


def _rows(section):
    """``{label: amount}`` of one statement section."""
    return {line.label: line.amount for line in section.lines}


def _income(seed_user, window=_JANUARY, *, read_on=_JAN_25):
    """The income statement over *window*, read on *read_on*."""
    return compute_income_statement(route_pass(seed_user["user"].id, read_on), window)


def _lines(seed_user, read_on=_JAN_25):
    """The owner's worked-out lines, off a pass held at *read_on*."""
    return worked_out_lines(route_pass(seed_user["user"].id, read_on))


@pytest.fixture(name="card")
def _bill_on_the_card(seed_user, seed_periods):
    """The Visa holding the example's $800.00 of groceries, unmarked; no Jan 20 true-up."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


_THE_BILL_COUNTED = {
    "assets": {"Checking": Decimal("1000.00")},
    "liabilities": {"Visa": Decimal("800.00")},
    "equity": {
        "Checking -- Opening": Decimal("1000.00"),
        "Retained Earnings": Decimal("-800.00"),
    },
    "in balance": True,
}


class TestTheWorkedExample:
    """Ruling plan#4578's answer, option 1A, on its own figures."""

    @pytest.mark.usefixtures("card")
    @pytest.mark.parametrize("read_on", [_JAN_10, _JAN_25])
    def test_the_balance_sheet_holds_the_bill_from_its_date(self, seed_user, read_on):
        """As of Jan 10, whichever day it is read: 1,000 - 800 = $200.00 of equity.

        Until plan#4583 the sheet held no Visa row that day.
        """
        assert _sheet(seed_user, _JAN_10, read_on=read_on) == _THE_BILL_COUNTED

    def test_a_true_up_the_bill_explains_books_nothing(self, seed_user, card):
        """$800.00 owed stated Jan 20 over $800.00: the same sheet, and no "Visa -- Opening".

        Over the records alone the books held $0.00, so the true-up booked the
        whole $800.00 against equity and the groceries were in no statement.
        """
        _true_up(card, "800.00", _JAN_20)

        assert _sheet(seed_user, _JAN_20) == _THE_BILL_COUNTED

    def test_a_true_up_books_only_what_the_bill_leaves(self, seed_user, card):
        """$850.00 stated over $800.00: $50.00 beyond the bill, against the card's opening.

        Equity: 1,000 opening - 50 correction - 800 spent = $150.00, which is
        1,000 held - 850 owed.
        """
        _true_up(card, "850.00", _JAN_20)

        sheet = _sheet(seed_user, _JAN_20)

        assert sheet["liabilities"] == {"Visa": Decimal("850.00")}
        assert sheet["equity"] == {
            "Checking -- Opening": Decimal("1000.00"),
            "Visa -- Opening": Decimal("-50.00"),
            "Retained Earnings": Decimal("-800.00"),
        }
        assert sheet["in balance"]

    def test_january_holds_the_groceries(self, seed_user, card):
        """January: Groceries $800.00 and net income -$800.00, the true-up no part of it."""
        _true_up(card, "800.00", _JAN_20)

        report = _income(seed_user)

        assert [line.amount for line in report.expense.lines] == [Decimal("800.00")]
        assert report.expense.total == Decimal("800.00")
        assert report.net_income == Decimal("-800.00")

    def test_marking_the_bill_on_its_date_moves_no_statement(self, seed_user, seed_periods):
        """The same purchase recorded as moved on Jan 3: both statements, figure for figure."""
        _spent(seed_user, _card(seed_user), seed_periods[0], "800.00", _JAN_3)

        assert _sheet(seed_user, _JAN_10) == _THE_BILL_COUNTED
        assert _income(seed_user).net_income == Decimal("-800.00")


class TestEachStatementStopsAtItsReadersDay:
    """Ruling plan#4580's answer B: the ledger holds the bill, the statement stops at today."""

    @pytest.fixture(autouse=True)
    def _a_bill_dated_ahead(self, seed_user, seed_periods):
        """$60.00 on the Visa dated Jan 20, in the Jan 16 paycheck, unmarked."""
        _spend(seed_user, _card(seed_user), seed_periods[1], "60.00", _JAN_20)

    @pytest.mark.parametrize("window", ["month", "year", "pay_period"])
    def test_every_income_window(self, seed_user, seed_periods, window):
        """Read Jan 19 each window shows no $60.00; read Jan 20 or later, $60.00."""
        asked = {
            "month": _JANUARY,
            "year": StatementWindow("year", year=2026),
            "pay_period": StatementWindow("pay_period", period_id=seed_periods[1].id),
        }[window]

        spent = {
            read_on: _income(seed_user, asked, read_on=read_on).expense.total
            for read_on in (_JAN_19, _JAN_20, _JAN_25)
        }

        assert spent == {
            _JAN_19: Decimal("0.00"),
            _JAN_20: Decimal("60.00"),
            _JAN_25: Decimal("60.00"),
        }

    def test_the_balance_sheet(self, seed_user):
        """A sheet as of Jan 25 read Jan 19 owes nothing on the Visa; read Jan 25, $60.00."""
        assert _sheet(seed_user, _JAN_25, read_on=_JAN_19)["liabilities"] == {}
        assert _sheet(seed_user, _JAN_25)["liabilities"] == {"Visa": Decimal("60.00")}

    def test_the_ledger_holds_it_whatever_the_day(self, seed_user):
        """The lines read Jan 19 and read Jan 25 are the same, the $60.00 among them."""
        ahead = _lines(seed_user, _JAN_19)

        assert ahead == _lines(seed_user, _JAN_25)
        assert [line.amount for line in ahead if line.entry_date == _JAN_20] in (
            [Decimal("-60.00"), Decimal("60.00")],
            [Decimal("60.00"), Decimal("-60.00")],
        )


class TestWhereEachItemsOtherHalfGoes:
    """An item's counter is its movement's: recorded or not, one rule books it."""

    def test_a_payment_into_the_card_waits_in_transit(self, seed_user, seed_periods, card):
        """$200.00 dated Jan 5, no side marked: the Visa has it, checking has not paid it.

        The Visa owes 800 - 200 = $600.00.  Checking's side stays planned, so it
        still holds $1,000.00, and the $200.00 the card counted is in transit:
        assets 1,000 - 200 = 800 against 600 owed and 1,000 - 800 = $200.00 of equity.
        The Jan 10 true-up agrees, and it is what holds the payment to its date.
        """
        extra = _one_off(seed_user, card, seed_periods[0], "200.00", _JAN_5)
        _true_up(card, "600.00", _JAN_10)

        assert [line for line in _lines(seed_user) if line.entry_date == _JAN_5] == [
            LedgerLine(linked_key(card), extra.pay_period_id, _JAN_5, Decimal("200.00")),
            LedgerLine(transit_key(), extra.pay_period_id, _JAN_5, Decimal("-200.00")),
        ]
        assert _sheet(seed_user, _JAN_9) == {
            "assets": {
                "Checking": Decimal("1000.00"),
                "Transfers in transit": Decimal("-200.00"),
            },
            "liabilities": {"Visa": Decimal("600.00")},
            "equity": {
                "Checking -- Opening": Decimal("1000.00"),
                "Retained Earnings": Decimal("-800.00"),
            },
            "in balance": True,
        }

    def test_a_purchase_is_its_envelopes_spending(self, seed_user, seed_periods):
        """$60.00 swiped Jan 5 under an envelope on checking: its category, and its paycheck."""
        card = _card(seed_user)
        envelope = _envelope(seed_user, seed_periods[1], "100.00")
        envelope.category = seed_user["categories"]["Rent"]
        db.session.commit()
        _swipe(seed_user, envelope, card, "60.00", _JAN_5)

        lines = [line for line in _lines(seed_user) if line.entry_date == _JAN_5]

        assert lines == [
            LedgerLine(linked_key(card), seed_periods[1].id, _JAN_5, Decimal("-60.00")),
            LedgerLine(
                category_key(envelope.category_id, LedgerAccountClassEnum.EXPENSE),
                seed_periods[1].id, _JAN_5, Decimal("60.00"),
            ),
        ]
        assert _rows(_income(seed_user).expense) == {"Home: Rent": Decimal("60.00")}


class TestWhatDoesNotChange:
    """Only a card's items count from their dates."""

    def test_an_unmarked_bill_on_checking_is_in_no_statement(self, seed_user, seed_periods):
        """$100.00 on checking dated Jan 3, unmarked: checking $1,000.00, no expense.

        The Visa beside it holds the same bill, so the pass that skips
        checking's is one that does count a card's.
        """
        _spend(seed_user, _card(seed_user), seed_periods[0], "800.00", _JAN_3)
        add_txn(
            db.session, seed_user, seed_periods[0], "Rent", Decimal("100.00"),
            due_date=_JAN_3,
        )
        db.session.commit()

        assert _sheet(seed_user, _JAN_10) == _THE_BILL_COUNTED
        assert _income(seed_user).expense.total == Decimal("800.00")


class TestACardHoldingOnlyAnUnmarkedBill:
    """The re-type refusal's question: such a card has history now (ruling plan#4578)."""

    def test_it_holds_a_line(self, seed_user, seed_periods):
        """The empty Visa holds none; with $60.00 dated ahead on it, it holds one.

        Its opening and its Jan 2 balance are both $0.00, so the bill is all it holds.
        """
        card = _card(seed_user)
        db.session.commit()
        assert accounts_hold_lines([card], route_pass(seed_user["user"].id, _JAN_10)) is False

        _spend(seed_user, card, seed_periods[1], "60.00", _JAN_20)

        assert db.session.query(Transaction).filter_by(account_id=card.id).count() == 1
        assert accounts_hold_lines([card], route_pass(seed_user["user"].id, _JAN_10)) is True
