"""A tax return's refund, or tax owed, still to come: its day and its amount (step#7648).

The next one, as Recurring shows it, and one tax year's, as the Taxes tab does.

``tests/_tax_returns.py`` works out the filer's figures by hand.  Forty saved paychecks end on
2027-07-15, so an item from March 2027 has one saved row; each later year's is past them.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import (
    BalanceContext,
    TaxReturnMoney,
    next_on_tax_return,
    tax_return_money_for,
)
from tests import _events
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    FEDERAL_OWED_2027,
    STATE,
    STATE_2026,
    STATE_2027,
    tax_return_item,
    years_of_pay,
)
from tests._test_helpers import freeze_today

_FIRST = date(2027, 3, 15)
_SECOND = date(2028, 3, 15)


def _next(item, as_of):
    """The item's next one, on a pass of its own."""
    return next_on_tax_return(item, BalanceContext.build(item.user_id, as_of=as_of))


def _row(item):
    """The item's one saved row."""
    return db.session.query(Transaction).filter_by(template_id=item.id).one()


@pytest.mark.parametrize("as_of, dated_on, amount", [
    pytest.param(date(2026, 3, 1), _FIRST, STATE_2026, id="the year before"),
    pytest.param(_FIRST, _FIRST, STATE_2026, id="its own day"),
    pytest.param(date(2027, 3, 16), _SECOND, STATE_2027, id="late: the day after"),
])
def test_the_first_on_or_after_the_day(seed_user, as_of, dated_on, amount):
    """A saved row's until its day is past, then the first one past the saved paychecks."""
    years_of_pay(seed_user, saved=40)
    item = tax_return_item(seed_user, STATE, _FIRST)

    assert _next(item, as_of) == TaxReturnMoney(dated_on, amount, True)


def test_one_received_early_hands_over_to_the_next(seed_user, monkeypatch):
    """Received on March 1, before its day: the next to come is 2028's, not one already here."""
    freeze_today(monkeypatch, date(2027, 3, 2))
    years_of_pay(seed_user, saved=40)
    item = tax_return_item(seed_user, STATE, _FIRST)
    _events.paid(_row(item), on=date(2027, 3, 1))
    db.session.commit()

    assert _next(item, date(2027, 3, 2)) == TaxReturnMoney(_SECOND, STATE_2027, True)


def test_one_typed_over_is_what_was_typed(seed_user):
    """The amount and its day are the row's own, and it is a figure even with no job to ask."""
    profile = years_of_pay(seed_user, saved=40)
    item = tax_return_item(seed_user, FEDERAL, _FIRST)
    state_own_amount(_row(item), Decimal("95.00"))
    profile.is_active = False
    db.session.commit()

    assert _next(item, date(2026, 3, 1)) == TaxReturnMoney(_FIRST, Decimal("95.00"), True)


@pytest.mark.parametrize("saved", [26, 40])
def test_the_same_next_with_its_row_saved_or_not(seed_user, saved):
    """Twenty-six saved paychecks end in December, so March's has no row: the answer is one."""
    years_of_pay(seed_user, saved=saved)
    item = tax_return_item(seed_user, FEDERAL, _FIRST)

    assert _next(item, date(2026, 3, 1)) == TaxReturnMoney(_FIRST, FEDERAL_2026, True)


def test_what_is_owed_has_its_own_day(seed_user):
    """The tax owed for 2027, on April 15, 2028."""
    years_of_pay(seed_user, saved=40)
    item = tax_return_item(seed_user, FEDERAL, date(2027, 4, 15), TxnTypeEnum.EXPENSE)

    assert _next(item, date(2027, 6, 1)) == TaxReturnMoney(
        date(2028, 4, 15), FEDERAL_OWED_2027, True,
    )


@pytest.mark.parametrize("saved", [26, 40])
def test_a_year_not_worked_out_is_told_from_nothing(seed_user, saved):
    """No job to work it out from: $0.00 on its day, and said not to be a figure."""
    profile = years_of_pay(seed_user, saved=saved)
    item = tax_return_item(seed_user, FEDERAL, _FIRST)
    profile.is_active = False
    db.session.commit()

    assert _next(item, date(2026, 3, 1)) == TaxReturnMoney(_FIRST, Decimal("0.00"), False)


def test_a_schedule_that_has_ended_has_none(seed_user):
    """Its last one in 2027, read after it."""
    years_of_pay(seed_user, saved=40)
    item = tax_return_item(seed_user, FEDERAL, _FIRST, end_date=date(2027, 12, 31))

    assert _next(item, date(2027, 3, 16)) is None


def test_an_archived_item_has_none(seed_user):
    """Archived with its planned row gone, as the archive leaves it, nothing is to come."""
    years_of_pay(seed_user, saved=40)
    item = tax_return_item(seed_user, FEDERAL, _FIRST)
    _row(item).is_deleted = True
    item.archive(date(2026, 3, 1))
    db.session.commit()

    assert _next(item, date(2026, 3, 1)) is None


def _for_year(item, year, as_of=date(2026, 11, 20)):
    """The item's money for tax year *year*, on a pass of its own."""
    return tax_return_money_for(item, BalanceContext.build(item.user_id, as_of=as_of), year)


class TestOneTaxYears:
    """A year is settled in the one after it, whatever day it is asked on."""

    @pytest.mark.parametrize("saved", [26, 40])
    @pytest.mark.parametrize("year, dated_on, amount", [
        pytest.param(2026, _FIRST, STATE_2026, id="the first"),
        pytest.param(2027, _SECOND, STATE_2027, id="the one after"),
    ])
    def test_its_day_and_figure_with_its_row_saved_or_not(
        self, seed_user, saved, year, dated_on, amount,
    ):
        """Twenty-six paychecks save neither row, and forty save the first."""
        years_of_pay(seed_user, saved=saved)
        item = tax_return_item(seed_user, STATE, _FIRST)

        assert _for_year(item, year) == TaxReturnMoney(dated_on, amount, True)

    def test_a_year_before_its_schedule_has_none(self, seed_user):
        """It begins with 2026's."""
        years_of_pay(seed_user, saved=40)

        assert _for_year(tax_return_item(seed_user, STATE, _FIRST), 2025) is None

    def test_late_and_not_received_it_is_still_to_come(self, seed_user, monkeypatch):
        """Asked in June: March 15 has gone by, and nobody said it came."""
        freeze_today(monkeypatch, date(2027, 6, 1))
        years_of_pay(seed_user, saved=40)
        item = tax_return_item(seed_user, STATE, _FIRST)

        assert _for_year(item, 2026, date(2027, 6, 1)) == TaxReturnMoney(
            _FIRST, STATE_2026, True,
        )

    def test_received_it_is_not(self, seed_user, monkeypatch):
        """And 2027's is untouched."""
        freeze_today(monkeypatch, date(2027, 6, 1))
        years_of_pay(seed_user, saved=40)
        item = tax_return_item(seed_user, STATE, _FIRST)
        _events.paid(_row(item), on=date(2027, 3, 17))
        db.session.commit()

        assert _for_year(item, 2026, date(2027, 6, 1)) is None
        assert _for_year(item, 2027, date(2027, 6, 1)) == TaxReturnMoney(
            _SECOND, STATE_2027, True,
        )

    def test_one_moved_to_another_day_is_still_its_years(self, seed_user):
        """Its owner expects it on January 10, 2028; the year is the repeat's own."""
        years_of_pay(seed_user, saved=40)
        item = tax_return_item(seed_user, STATE, _FIRST)
        _row(item).stated_due_date = date(2028, 1, 10)
        db.session.commit()

        assert _for_year(item, 2026) == TaxReturnMoney(date(2028, 1, 10), STATE_2026, True)

    def test_one_deleted_from_the_plan_is_not_in_it(self, seed_user):
        """He took 2026's off the grid."""
        years_of_pay(seed_user, saved=40)
        item = tax_return_item(seed_user, STATE, _FIRST)
        _row(item).is_deleted = True
        db.session.commit()

        assert _for_year(item, 2026) is None
