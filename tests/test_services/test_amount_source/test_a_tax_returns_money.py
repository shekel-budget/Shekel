"""A tax return's rows are priced by the year before each one's date (step#7648, amount rule 6).

``tests/_tax_returns.py`` works out the filer's two years by hand: 2026's federal return gives
$130.06 back and 2027's asks $37.84 more, and North Carolina's gives $611.85 and $522.75 back.
Forty saved paychecks end on 2027-07-15, so each item has a saved row in 2027 and none in 2028,
where the estimate past the last paycheck prices it by the same rule.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TxnTypeEnum, WithholdingKindEnum
from app.exceptions import AmountUnresolvable
from app.extensions import db
from app.models.transaction import Transaction
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.cash_ledger import (
    AmountRule,
    DefinitionRow,
    amount_rule,
    amounts_by_key,
    definition_cash_by_row,
    is_worked_out,
)
from app.services.tax_report_service import compute_tax_report
from app.services.unpaid_item import ItemDays
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    FEDERAL_OWED_2027,
    STATE,
    STATE_2026,
    STATE_2027,
    tax_return_item,
    the_four,
    years_of_pay,
)
from tests._test_helpers import add_test_pay_stub, record_test_pay_stub_year_to_date

_REFUND = TxnTypeEnum.INCOME
_OWED = TxnTypeEnum.EXPENSE
_NOTHING = Decimal("0.00")

#: A day inside the saved paychecks, before either year is over.
_TODAY = date(2026, 3, 1)


def _pass(owner):
    """A fresh read pass on :data:`_TODAY`."""
    return BalanceContext.build(owner["user"].id, as_of=_TODAY)


def _its_row(item):
    """The one saved row of *item*, 2027's."""
    return db.session.query(Transaction).filter_by(template_id=item.id).one()


def _amount_of(row, ctx):
    """What *row* is worth on *ctx*."""
    return amounts_by_key([row], ctx.amounts())[row.id]


def _in_2028(item):
    """What prices *item*'s 2028 occurrence, which no saved row answers."""
    day = date(2028, 3 if item.is_income else 4, 15)
    return DefinitionRow(
        template=item, days=ItemDays(day, day, day), to_account_id=None,
        series_number=None, is_income=item.is_income, period=None,
    )


class TestWhatARowIsWorth:
    """The half of the return the item is, never below zero, for a saved row and one to come."""

    def test_each_items_two_years(self, seed_user):
        """2027's saved rows settle 2026 and 2028's settle 2027: of each pair one is $0.00."""
        years_of_pay(seed_user, saved=40)
        items = the_four(seed_user)
        ctx = _pass(seed_user)

        rows = {which: _its_row(item) for which, item in items.items()}
        assert {amount_rule(row) for row in rows.values()} == {AmountRule.TAX_RETURN}
        assert {which: _amount_of(row, ctx) for which, row in rows.items()} == {
            (FEDERAL, _REFUND): FEDERAL_2026, (FEDERAL, _OWED): _NOTHING,
            (STATE, _REFUND): STATE_2026, (STATE, _OWED): _NOTHING,
        }
        later = {_in_2028(item): which for which, item in items.items()}
        cash = definition_cash_by_row({row: "2028's" for row in later}, ctx.amounts)
        assert {later[row]: amount for row, amount in cash.items()} == {
            (FEDERAL, _REFUND): _NOTHING, (FEDERAL, _OWED): FEDERAL_OWED_2027,
            (STATE, _REFUND): STATE_2027, (STATE, _OWED): _NOTHING,
        }

    def test_checking_rises_by_each_refund_on_its_day(self, seed_user):
        """The two refunds of 2026 on 2027-03-15, a saved row's, and 2027's two halves in 2028.

        Checking holds $1,000.00 and nothing else is planned on it:
          2027-03-14: 1,000.00
          2027-03-15: 1,000.00 + 130.06 + 611.85 = 1,741.91, and 04-15 takes nothing
          2028-03-15: 1,741.91 + 522.75          = 2,264.66
          2028-04-15: 2,264.66 -  37.84          = 2,226.82
        """
        years_of_pay(seed_user, saved=40)
        the_four(seed_user)
        ctx = _pass(seed_user)

        assert {
            day.isoformat(): cash_balance_at(seed_user["account"], ctx, day) for day in (
                date(2027, 3, 14), date(2027, 3, 15), date(2027, 4, 15), date(2028, 3, 14),
                date(2028, 3, 15), date(2028, 4, 14), date(2028, 4, 15),
            )
        } == {
            "2027-03-14": Decimal("1000.00"),
            "2027-03-15": Decimal("1741.91"),
            "2027-04-15": Decimal("1741.91"),
            "2028-03-14": Decimal("1741.91"),
            "2028-03-15": Decimal("2264.66"),
            "2028-04-14": Decimal("2264.66"),
            "2028-04-15": Decimal("2226.82"),
        }

    def test_a_pay_stub_moves_the_row_and_the_tab_together(self, seed_user):
        """2026's last stub says $9,000.00 withheld for the year: $880.00 comes back on both.

        $9,000.00 less the $8,120.00 the return asks.  The wages are the ones the plan had, so
        what is owed does not move, and what the state took, $3,744.00, is what it had too.
        """
        profile = years_of_pay(seed_user, saved=40)
        row = _its_row(tax_return_item(seed_user, FEDERAL, date(2027, 3, 15)))
        assert _amount_of(row, _pass(seed_user)) == FEDERAL_2026

        taxes = {
            WithholdingKindEnum.FEDERAL_INCOME: "317.31",
            WithholdingKindEnum.STATE_INCOME: "144.00",
            WithholdingKindEnum.SOCIAL_SECURITY: "248.00",
            WithholdingKindEnum.MEDICARE: "58.00",
        }
        stub = add_test_pay_stub(profile, date(2026, 12, 18), "4000.00", taxes=taxes)
        record_test_pay_stub_year_to_date(stub, "104000.00", {
            **taxes,
            WithholdingKindEnum.FEDERAL_INCOME: "9000.00",
            WithholdingKindEnum.STATE_INCOME: "3744.00",
        })
        db.session.commit()

        assert _amount_of(row, _pass(seed_user)) == Decimal("880.00")
        tab = compute_tax_report(seed_user["user"].id, 2026, _TODAY)
        assert tab.refund.federal_refund == Decimal("880.00")

    def test_a_row_moved_into_another_year_keeps_its_tax_year(self, seed_user):
        """Expected on 2028-01-10 instead, it is still 2026's refund: its repeat names it."""
        years_of_pay(seed_user, saved=60)
        row = min(
            db.session.query(Transaction).filter_by(
                template_id=tax_return_item(seed_user, FEDERAL, date(2027, 3, 15)).id,
            ),
            key=lambda one: one.occurs_on,
        )
        row.stated_due_date = date(2028, 1, 10)
        db.session.commit()

        assert _amount_of(row, _pass(seed_user)) == FEDERAL_2026

    def test_a_row_typed_over_is_worth_what_was_typed(self, seed_user):
        """Its owner's figure stands, as on any row, and the year is not asked."""
        years_of_pay(seed_user, saved=40)
        row = _its_row(tax_return_item(seed_user, FEDERAL, date(2027, 3, 15)))
        state_own_amount(row, Decimal("95.00"))
        db.session.commit()

        assert amount_rule(row) is AmountRule.OWN
        assert _amount_of(row, _pass(seed_user)) == Decimal("95.00")


class TestAYearNotWorkedOut:
    """It counts nothing and takes no page down, and is told from a year that comes to nothing."""

    def test_no_job_counts_nothing_and_says_so(self, seed_user):
        """The job turned off: each of the four is $0.00 and none is worked out."""
        profile = years_of_pay(seed_user, saved=40)
        items = the_four(seed_user)
        profile.is_active = False
        db.session.commit()
        ctx = _pass(seed_user)

        for item in items.values():
            row = _its_row(item)
            assert _amount_of(row, ctx) == _NOTHING
            assert not is_worked_out(DefinitionRow.of_record(row), ctx.amounts)
            assert not is_worked_out(_in_2028(item), ctx.amounts)
        assert cash_balance_at(
            seed_user["account"], ctx, date(2028, 12, 31),
        ) == Decimal("1000.00")

    def test_a_year_that_owes_nothing_is_worked_out(self, seed_user):
        """2026's tax owed is $0.00 because a refund comes, which is a figure."""
        years_of_pay(seed_user, saved=40)
        row = _its_row(tax_return_item(seed_user, FEDERAL, date(2027, 4, 15), _OWED))
        ctx = _pass(seed_user)

        assert _amount_of(row, ctx) == _NOTHING
        assert is_worked_out(DefinitionRow.of_record(row), ctx.amounts)

    @pytest.mark.usefixtures("seed_periods")
    def test_every_other_item_is_worked_out_without_asking(self, seed_user):
        """A bill's figure is a figure, and no tax year is read to say so."""
        bill = tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
        bill.tax_return_kind_id = None
        db.session.commit()

        def _never_asked():
            raise AssertionError("a bill's figure asked for the tax years")

        assert is_worked_out(_in_2028(bill), _never_asked)


def test_a_row_no_date_names_is_refused(seed_user):
    """Nothing says which tax year it is, so it is refused by name rather than guessed."""
    years_of_pay(seed_user)
    item = tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
    day = date(2027, 3, 15)
    row = DefinitionRow(
        template=item, days=ItemDays(None, day, day), to_account_id=None,
        series_number=None, is_income=True, period=None,
    )

    with pytest.raises(AmountUnresolvable, match="which tax year it is"):
        definition_cash_by_row({row: "A row with no date"}, _pass(seed_user).amounts)
