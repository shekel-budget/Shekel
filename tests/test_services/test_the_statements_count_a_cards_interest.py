"""
Shekel Budget App -- the Statements count the interest worked out for a card's closes

Step#1247's Decision, task#6679.  A charge no record shows is in the card's books on its
closing day (``test_card_interest_is_owed.py``), so the ledger books it there, against the
category of the card's Interest item, Uncategorized expense until it has one, and each
statement stops at its reader's day.

**The card** is ``test_card_interest_for_a_cycle.py``'s: $800.00 bought Jan 3 at 29%,
closing on the 5th and due on the 27th.  Never paid, it is charged $19.94 on Feb 5 and
$18.44 on Mar 5, worked there.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, CardPaymentModeEnum, LedgerAccountClassEnum
from app.extensions import db
from app.services.balance_at import cash_balance_at
from app.services.card_item import card_item_for
from app.services.ledger_lines import (
    LedgerLine,
    category_key,
    linked_key,
    worked_out_lines,
)
from app.services.ledger_report_service import (
    StatementWindow,
    compute_balance_sheet,
    compute_income_statement,
)
from tests._card_charges import post_charge, visa_at_29_owing_800
from tests._card_payments import worked_out_payment
from tests._ledger_reads import route_pass
from tests._typed_balances import true_up_card
from tests.test_services.test_card_interest_for_a_cycle import _paid

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_20 = date(2026, 1, 20)
_FEB_4 = date(2026, 2, 4)
_FEB_5 = date(2026, 2, 5)
_FEB_10 = date(2026, 2, 10)
_FEB_20 = date(2026, 2, 20)
_MAR_5 = date(2026, 3, 5)
_MAR_10 = date(2026, 3, 10)
_JUN_10 = date(2026, 6, 10)


def _lines(card, read_on=_MAR_10):
    """The worked-out ledger of *card*'s owner, read on *read_on*."""
    return worked_out_lines(route_pass(card.user_id, read_on))


@pytest.fixture(name="card")
def _missed(seed_user, seed_periods):
    """The card, nothing paid."""
    return visa_at_29_owing_800(seed_user, seed_periods)


def test_each_charge_is_two_lines_on_its_closing_day(card):
    """Feb 5: $19.94 out of the card and $19.94 of Uncategorized expense, in no paycheck."""
    assert [line for line in _lines(card) if line.entry_date == _FEB_5] == [
        LedgerLine(linked_key(card), None, _FEB_5, Decimal("-19.94")),
        LedgerLine(
            category_key(None, LedgerAccountClassEnum.EXPENSE), None, _FEB_5,
            Decimal("19.94"),
        ),
    ]


@pytest.mark.parametrize(("kind", "books_on_it"), [
    (CardItemKindEnum.INTEREST, True),
    (CardItemKindEnum.FEE, False),
    (CardItemKindEnum.CASH_BACK, False),
])
def test_it_counts_where_the_cards_interest_is_filed(
    seed_user, card, kind, books_on_it,
):
    """The Interest item under Groceries: $19.94 of Groceries on Feb 5, the line a record takes.

    The card's other two items filed there move nothing: a worked-out charge is neither.
    """
    groceries = seed_user["categories"]["Groceries"].id
    card_item_for(card, kind).category_id = groceries
    db.session.commit()

    assert [line for line in _lines(card) if line.entry_date == _FEB_5] == [
        LedgerLine(linked_key(card), None, _FEB_5, Decimal("-19.94")),
        LedgerLine(
            category_key(
                groceries if books_on_it else None, LedgerAccountClassEnum.EXPENSE,
            ),
            None, _FEB_5, Decimal("19.94"),
        ),
    ]


@pytest.mark.parametrize(("read_on", "spent"), [
    (_FEB_4, []), (_FEB_5, [Decimal("19.94")]), (_MAR_10, [Decimal("19.94")]),
])
def test_februarys_income_statement_holds_its_close(card, read_on, spent):
    """$19.94 from the closing day, and nothing the day before; March's is March's."""
    report = compute_income_statement(
        route_pass(card.user_id, read_on), StatementWindow("month", month=2, year=2026),
    )

    assert [line.amount for line in report.expense.lines] == spent
    assert report.net_income == -sum(spent, _ZERO)


@pytest.mark.parametrize(("as_of", "owed"), [
    (_FEB_4, "800.00"), (_FEB_5, "819.94"), (_MAR_10, "838.38"),
])
def test_the_balance_sheet_owes_it_and_balances(card, as_of, owed):
    """800, then + 19.94, then + 18.44: the Visa's figure, all of it spent."""
    report = compute_balance_sheet(route_pass(card.user_id, _MAR_10), as_of)

    assert [line.amount for line in report.liabilities.lines] == [Decimal(owed)]
    assert {line.label: line.amount for line in report.equity.lines}[
        "Retained Earnings"
    ] == -Decimal(owed)
    assert report.tie_out.in_balance


def test_a_balance_typed_since_corrects_nothing(card):
    """$819.94 typed Feb 10 over $819.94: no line that day, and the charge still an expense."""
    true_up_card(card, "819.94", _FEB_10)
    lines = _lines(card)

    assert not [line for line in lines if line.entry_date == _FEB_10]
    assert sum(
        line.amount for line in lines
        if line.key.ledger_class is LedgerAccountClassEnum.EXPENSE
        and line.entry_date == _FEB_5
    ) == Decimal("19.94")


def _nothing_paid(_seed_user, _seed_periods, _card):
    """The card as it is."""


def _minimum_unmarked(seed_user, _seed_periods, card):
    """The minimum on each due date, no row marked."""
    worked_out_payment(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT, on_due_dates=True)


def _statement_part_paid(seed_user, seed_periods, card):
    """The statement on each due date, unmarked, $500.00 recorded and $100.00 bought since."""
    worked_out_payment(
        seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
    )
    _paid(seed_user, card, seed_periods[1], ("500.00", _JAN_20, _JAN_20))
    post_charge(seed_user, card, seed_periods[2], "100.00", _FEB_10)


def _minimum_and_a_balance_typed(seed_user, seed_periods, card):
    """The minimum, unmarked, and $850.00 typed Feb 20."""
    _minimum_unmarked(seed_user, seed_periods, card)
    true_up_card(card, "850.00", _FEB_20)


def _everything_each_payday_and_paid_late(seed_user, seed_periods, card):
    """Everything on the card each payday, unmarked, and $300.00 recorded Feb 20."""
    worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
    post_charge(seed_user, card, seed_periods[2], "100.00", _FEB_4)
    _paid(seed_user, card, seed_periods[3], ("300.00", _FEB_20, _FEB_20))


_HAPPENED = [
    _nothing_paid, _minimum_unmarked, _statement_part_paid, _minimum_and_a_balance_typed,
    _everything_each_payday_and_paid_late,
]


@pytest.mark.parametrize("read_on", [_FEB_10, _MAR_5, _JUN_10])
@pytest.mark.parametrize("happened", _HAPPENED)
def test_the_cards_lines_come_to_its_balance_every_day(
    seed_user, seed_periods, card, happened, read_on,
):
    """Every day from Jan 3 to the read's own, Jun 10 past the last saved paycheck."""
    happened(seed_user, seed_periods, card)
    ctx = route_pass(card.user_id, read_on)
    lines = worked_out_lines(ctx)

    days = [
        _JAN_3 + timedelta(days=n) for n in range((read_on - _JAN_3).days + 1)
    ]
    assert {
        day: sum(
            line.amount for line in lines
            if line.key == linked_key(card) and line.entry_date <= day
        )
        for day in days
    } == {day: cash_balance_at(card, ctx, day) for day in days}
    assert all(
        sum(line.amount for line in lines if line.entry_date == day) == _ZERO
        for day in days
    )


@pytest.mark.parametrize("happened", _HAPPENED)
def test_no_line_of_a_day_gone_by_moves_with_the_day_it_is_read(
    seed_user, seed_periods, card, happened,
):
    """The lines dated by Feb 20, the last record's day, read then, Mar 5 and Jun 10."""
    happened(seed_user, seed_periods, card)

    by_feb_20 = [
        [line for line in _lines(card, read_on) if line.entry_date <= _FEB_20]
        for read_on in (_FEB_20, _MAR_5, _JUN_10)
    ]

    assert by_feb_20[0] == by_feb_20[1] == by_feb_20[2]
