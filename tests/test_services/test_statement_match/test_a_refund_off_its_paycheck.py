"""A year's refund comes on a day of its own, and its bank line can still be matched to it.

step#7648, task#7779.  Every other plan's money moves near its paycheck.  A tax return's moves on
any day of the year after the tax year, so the row the plan holds it by is offered to a deposit,
and asked about before one is added, from January 1 until it is received.

``tests/_tax_returns.py``'s filer: 2026's federal return gives $130.06 back.  The refund is planned
for 2027-03-15, in the paycheck of March 12 to March 25, and the bank shows $125.00 on
**February 24**, sixteen days before that paycheck opens, in a statement that ends that day.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services.amount_ownership import state_own_amount
from app.services.statement_match import MatchCandidates, review_set
from tests._empty import EMPTY_LIST
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_rule
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    REFUND_CAME,
    REFUND_DAY,
    refund_line,
    row_of,
    tax_return_item,
    years_of_pay,
)
from tests._test_helpers import freeze_today
from tests._the_only import the_only
from tests.test_services.test_statement_match._on_two_accounts import held_as

_NEXT_WINTER = date(2028, 1, 20)
_REFUND = "Federal refund"


@pytest.fixture(name="refund")
def _refund(monkeypatch, seed_user):
    """2026's federal refund, planned for March 15; today is the day it comes."""
    freeze_today(monkeypatch, REFUND_DAY)
    years_of_pay(seed_user, saved=60)
    return row_of(tax_return_item(seed_user, FEDERAL, date(2027, 3, 15)))


def _offered(owner, line):
    """What *line*'s card opens on: ``[(name, figure)]`` of the rows it may be matched to."""
    scope = a_scope(owner)
    review = review_set(scope)
    asked = review.card_subject(line.id).line
    return [
        (row.name, row.cash_amount)
        for row in MatchCandidates.of(scope, review, asked).in_period
    ]


def _asked_about(owner, line):
    """The rows adding *line* asks about first, by name."""
    held = held_as(owner, owner["account"], line)
    return EMPTY_LIST if held is None else [row.name for row in held.rows]


def test_the_deposit_is_offered_the_refund_and_asks_about_it(seed_user, refund):
    """At the estimate, whatever came, though its paycheck opens sixteen days on."""
    assert refund.pay_period.start_date == date(2027, 3, 12)
    line = refund_line(seed_user)

    assert _offered(seed_user, line) == [(_REFUND, FEDERAL_2026)]
    assert _asked_about(seed_user, line) == [_REFUND]


def test_typed_at_what_the_filed_return_says_it_is_suggested(seed_user, refund):
    """An owner who has filed knows the figure: the deposit of it is paired by itself."""
    state_own_amount(refund, REFUND_CAME)
    line = refund_line(seed_user)

    proposal = the_only(list(review_set(a_scope(seed_user)).proposals))
    assert (proposal.line.line_id, [row.name for row in proposal.rows]) == (line.id, [_REFUND])


def test_one_that_comes_late_is_offered_too(seed_user, refund, monkeypatch):
    """June 30, three months after its paycheck, and never carried forward."""
    late = date(2027, 6, 30)
    freeze_today(monkeypatch, late)
    line = refund_line(seed_user, on=late)

    assert refund.pay_period.start_date == date(2027, 3, 12)
    assert _offered(seed_user, line) == [(_REFUND, FEDERAL_2026)]
    assert _asked_about(seed_user, line) == [_REFUND]


@pytest.mark.usefixtures("refund")
def test_no_day_of_the_tax_year_is_one_it_can_come_on(seed_user):
    """A file of both days: December 31's deposit is not asked about, and January 1's is."""
    last_day, new_year = (
        refund_line(seed_user, on=day) for day in (date(2026, 12, 31), date(2027, 1, 1))
    )

    assert _offered(seed_user, last_day) == EMPTY_LIST
    assert _asked_about(seed_user, last_day) == EMPTY_LIST
    assert _offered(seed_user, new_year) == [(_REFUND, FEDERAL_2026)]
    assert _asked_about(seed_user, new_year) == [_REFUND]


def test_the_next_years_refund_is_not_offered(seed_user, refund, monkeypatch):
    """2027's return is owed on, so its refund is $0.00; 2026's, unreceived, is out of its year."""
    freeze_today(monkeypatch, _NEXT_WINTER)
    line = refund_line(seed_user, on=_NEXT_WINTER)

    assert refund.occurs_on.year == 2027
    assert _offered(seed_user, line) == EMPTY_LIST


def test_one_carried_past_its_year_keeps_its_paycheck(seed_user, refund, monkeypatch):
    """2026's, still not received on January 20, 2028 and carried into that day's paycheck."""
    freeze_today(monkeypatch, _NEXT_WINTER)
    refund.pay_period_id = (
        db.session.query(PayPeriod).filter_by(start_date=date(2028, 1, 14)).one().id
    )
    line = refund_line(seed_user, on=_NEXT_WINTER)

    assert _offered(seed_user, line) == [(_REFUND, FEDERAL_2026)]
    assert _asked_about(seed_user, line) == [_REFUND]


@pytest.mark.usefixtures("refund")
def test_a_charge_is_not_offered_it_outside_its_paycheck(seed_user):
    """Money going out is no refund, and its card would list one from January on."""
    line = refund_line(
        seed_user, amount="-54.12", merchant="Food Lion", description="POINT OF SALE (Food Lion)",
    )

    assert _offered(seed_user, line) == EMPTY_LIST


@pytest.mark.usefixtures("refund")
def test_every_other_plan_keeps_to_its_paycheck(seed_user):
    """A bonus planned in the refund's own paycheck is neither offered nor asked about."""
    a_transaction(
        seed_user, name="Bonus", amount="125.00", income=True,
        period=db.session.query(PayPeriod).filter_by(start_date=date(2027, 3, 12)).one(),
    )
    line = refund_line(seed_user)

    assert _offered(seed_user, line) == [(_REFUND, FEDERAL_2026)]
    assert _asked_about(seed_user, line) == [_REFUND]


@pytest.mark.usefixtures("refund")
def test_a_rule_still_files_a_dividend(seed_user):
    """$0.23 under another category cannot be a refund of $130.06, so its rule does not wait."""
    a_rule(
        seed_user, "Dividend Earned",
        income_category_id=seed_user["categories"]["Groceries"].id,
    )
    line = refund_line(
        seed_user, amount="0.23", merchant="Dividend Earned", description="DIVIDEND",
    )

    assert _asked_about(seed_user, line) == EMPTY_LIST


def test_the_tax_owed_is_offered_to_what_paid_it(seed_user, monkeypatch):
    """2027's $37.84, planned for April 15, 2028 and paid on February 24."""
    freeze_today(monkeypatch, date(2028, 2, 24))
    years_of_pay(seed_user, saved=60)
    tax_return_item(seed_user, FEDERAL, date(2028, 4, 15), TxnTypeEnum.EXPENSE)
    line = refund_line(
        seed_user, amount="-40.00", on=date(2028, 2, 24),
        merchant="IRS", description="ACH DEBIT IRS USATAXPYMT",
    )

    assert _offered(seed_user, line) == [("Federal tax owed", Decimal("-37.84"))]
