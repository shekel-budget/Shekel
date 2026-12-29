"""A balance typed for Checking or savings is a check: it moves no day and no paycheck.

step#1226, on ruling#5020.  What such an account holds on a day is what its books opened with
and every record by that day.  The balance its owner types is compared with that and never
replaces it, whenever it is typed and whatever day it is for.  A credit card, savings whose
interest Shekel estimates, and every investment still take theirs, which is the control here:
the same acts on one of those, and the balance typed is the balance.

What the comparison says is ``test_outstanding_difference/``'s, and the order of a bookkeeping
session ``test_anchor_settle_partition.py``'s.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctCategoryEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.ref import AccountType
from app.services.balance_at import (
    BalanceContext, cash_balance_at, cash_daily_facts_series, grid_balance_view,
)
from app.services.ledger_lines import linked_key
from app.utils.dates import display_today
from tests._ledger_reads import unbudgeted_lines
from tests._test_helpers import (
    account_never_asserted,
    append_balance_assertion,
    create_account_of_type,
    create_settled_cash_transaction,
    settle_instant_on,
)

_JAN = {day: date(2026, 1, day) for day in range(1, 32)}

#: A liability its owner made a type for: no card, and no loan.
_OWN_DEBT = "Store tab"

#: Before the $100.00 bill, on its day, the day $500.00 is typed for, and the $40.00 one's day.
_READ_ON = (_JAN[5], _JAN[8], _JAN[10], _JAN[20])


def _account_with_two_bills(seed_user, seed_periods, kind):
    """An account of *kind* with $100.00 paid from it on Jan 8 and $40.00 on Jan 20."""
    if kind == _OWN_DEBT:
        db.session.add(AccountType(
            name=_OWN_DEBT, user_id=seed_user["user"].id,
            category_id=ref_cache.acct_category_id(AcctCategoryEnum.LIABILITY),
        ))
        db.session.flush()
    account = create_account_of_type(
        seed_user, db.session, kind, f"{kind} here",
        anchor_balance=Decimal("0.00"), observed_on=_JAN[2],
    )
    for amount, day in (("100.00", _JAN[8]), ("40.00", _JAN[20])):
        create_settled_cash_transaction(
            seed_user, seed_periods[0], Decimal(amount), account=account, settled_on=day,
        )
    db.session.commit()
    return account


def _types_500_for_jan_10(account):
    """$500.00 typed for *account* for Jan 10, between its two bills."""
    append_balance_assertion(
        db.session, account, Decimal("500.00"), settle_instant_on(_JAN[10]),
    )
    db.session.commit()


def _holds(seed_user, account):
    """What *account* holds at the end of each of the four days, on a read pass of its own."""
    db.session.expire_all()
    ctx = BalanceContext.build(seed_user["user"].id)
    return [str(cash_balance_at(account, ctx, day)) for day in _READ_ON]


class TestWhichAccountsItChecks:
    """The same acts on each kind: opened at nothing, two bills, $500.00 typed between them."""

    @pytest.mark.parametrize("kind", ["Checking", "Savings", _OWN_DEBT])
    def test_it_moves_no_day(self, seed_user, seed_periods, kind):
        """0, then -100 from Jan 8, then -140 from Jan 20, before it is typed and after."""
        account = _account_with_two_bills(seed_user, seed_periods, kind)
        by_its_records = ["0.00", "-100.00", "-100.00", "-140.00"]
        assert _holds(seed_user, account) == by_its_records

        _types_500_for_jan_10(account)

        assert _holds(seed_user, account) == by_its_records

    @pytest.mark.parametrize("kind", ["Credit Card", "HYSA", "Money Market"])
    def test_it_is_the_balance_of_the_others(self, seed_user, seed_periods, kind):
        """$500.00 from Jan 10, and 500 - 40 = $460.00 from Jan 20."""
        account = _account_with_two_bills(seed_user, seed_periods, kind)

        _types_500_for_jan_10(account)

        assert _holds(seed_user, account) == ["0.00", "-100.00", "500.00", "460.00"]


def _columns(seed_user, account):
    """``{pay period: the grid's column of *account*}``, off a fresh pass on Jan 20."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN[20])
    return grid_balance_view(account, ctx).columns


class TestTheRestOfWhatIsReadOffIt:
    """The seeded Checking, opened with $1,000.00, its paychecks and its days."""

    def test_no_paycheck_column_moves(self, seed_user, seed_periods):
        """Every figure of every column is what it was, and none names a gap with the bank."""
        checking = seed_user["account"]
        create_settled_cash_transaction(
            seed_user, seed_periods[0], Decimal("100.00"), settled_on=_JAN[8],
        )
        db.session.commit()
        before = _columns(seed_user, checking)
        assert before[seed_periods[0].id].balance == Decimal("900.00")

        _types_500_for_jan_10(checking)

        after = _columns(seed_user, checking)
        assert after == before
        assert {figures.book_vs_bank for figures in after.values()} == {Decimal("0.00")}

    def test_no_day_carries_a_correction(self, seed_user, seed_periods):
        """The bank comparison's own column: zero on Jan 10, and the balance is the records'."""
        checking = seed_user["account"]
        create_settled_cash_transaction(
            seed_user, seed_periods[0], Decimal("100.00"), settled_on=_JAN[8],
        )
        _types_500_for_jan_10(checking)

        facts = cash_daily_facts_series(
            checking, BalanceContext.build(seed_user["user"].id), _JAN[8], _JAN[20],
        ).facts

        assert len(facts) == 13, "Jan 8 to Jan 20"
        assert {day.asserted for day in facts.values()} == {Decimal("0.00")}
        assert facts[_JAN[8]].recorded == Decimal("-100.00")
        assert facts[_JAN[10]].balance == Decimal("900.00")


def test_with_none_typed_it_holds_its_opening_and_its_records(seed_user, seed_periods):
    """No balance was ever typed: 1,000 - 100 = $900.00, the opening in the ledger as ever.

    Before step#1226 its bill counted nowhere and its opening left the ledger, both being
    read off the balances typed for it.
    """
    account = account_never_asserted(
        seed_user, db.session, opening_equity=Decimal("1000.00"),
    )
    create_settled_cash_transaction(
        seed_user, seed_periods[5], Decimal("100.00"),
        account=account, settled_on=display_today(),
    )
    db.session.commit()
    assert db.session.query(AccountAnchorHistory).filter_by(account_id=account.id).count() == 0

    assert cash_balance_at(
        account, BalanceContext.build(seed_user["user"].id), display_today(),
    ) == Decimal("900.00")
    assert [
        line.amount for line in unbudgeted_lines(
            db.session, linked_key(account), seed_user["scenario"].id,
        )
    ] == [Decimal("1000.00")]
