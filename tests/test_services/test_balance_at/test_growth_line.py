"""One investment account's line: its balance ahead, and the growth inside it (task plan#4846).

:func:`~app.services.balance_at.growth_line`, the read /investment draws from.

**The schedule every case reads**, the ``seed_periods`` fixture: biweekly
paychecks from 2026-01-02.  Each account is asserted at $20,000.00 on
2026-01-02 and read on 2026-03-01; the line opens on 2026-03-12, the last day
of the current paycheck.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import balance_at
from app.services.balance_at import (
    BalanceContext,
    GrowthPoint,
    ProjectionLevers,
)
from app.services.projection_inputs import load_investment_params_for_accounts
from tests._test_helpers import create_transfer, make_investment_account

_NOW = date(2026, 3, 1)
_OPENS_ON = date(2026, 3, 12)
_LATER = date(2026, 3, 26)


def _account(seed_user, seed_periods, annual_return):
    """Build the $20,000.00 account, earning *annual_return* a year."""
    account = make_investment_account(
        seed_user, db.session, seed_periods[0], Decimal("20000.00"),
    )
    load_investment_params_for_accounts([account])[
        account.id
    ].assumed_annual_return = Decimal(annual_return)
    db.session.commit()
    return account


def _line(seed_user, account, dates, levers=None):
    """Return *account*'s line at *dates*, read on 2026-03-01."""
    return balance_at.growth_line(
        account, BalanceContext.build(seed_user["user"].id, as_of=_NOW),
        _OPENS_ON, dates, levers,
    )


class TestTheGrowthInsideABalance:
    """Growth counts from the day the line opens, and nothing else is in it."""

    def test_a_withdrawal_comes_out_of_what_was_put_in(
        self, db, seed_user, seed_periods,
    ):
        """7% a year, $1,000.00 planned out on the line's 14th day, 03-26.

        Seventy days through 03-12: 20,000 * 1.07 ** (70 / 365) = 20,261.20,
        which is what the line opens on, with no growth yet.  Thirteen days on
        all of it and one on it less 1,000.00 earn 52.46:

            20,261.20 * (1.07 ** (13 / 365) - 1)                  = 48.88
            (20,310.09 - 1,000.00) * (1.07 ** (1 / 365) - 1)      =  3.58

        The figures below compute both, so a typed constant cannot carry a
        slip; each is rounded where the fold rounds nothing, hence a cent.
        """
        account = _account(seed_user, seed_periods, "0.07000")
        create_transfer(
            seed_user, account, seed_user["account"], seed_periods[5],
            amount=Decimal("1000.00"), due_date=_LATER,
        )
        db.session.commit()

        opening, later = _line(seed_user, account, [_OPENS_ON, _LATER])

        def grown(days):
            return Decimal("1.07") ** (Decimal(days) / Decimal("365"))

        opened = Decimal("20000.00") * grown(70)
        assert abs(opening.balance - opened) <= Decimal("0.01")
        assert opening.growth == Decimal("0.00")
        assert opening.invested == opening.balance

        earned = (
            opened * (grown(13) - 1)
            + (opened * grown(13) - 1000) * (grown(1) - 1)
        )
        assert abs(later.growth - earned) <= Decimal("0.01")
        assert later.invested == opening.balance - Decimal("1000.00")

    def test_a_losing_account_has_negative_growth(
        self, db, seed_user, seed_periods,
    ):
        """At -10% a year what was put in stays above the balance."""
        account = _account(seed_user, seed_periods, "-0.10000")

        opening, later = _line(seed_user, account, [_OPENS_ON, _LATER])
        assert later.growth < Decimal("0.00")
        assert later.invested == opening.balance
        assert later.balance < opening.balance

    def test_the_balance_is_the_one_every_page_reads(
        self, db, seed_user, seed_periods,
    ):
        """Each date, in the order asked, reads ``balance_at``'s own answer."""
        account = _account(seed_user, seed_periods, "0.07000")
        dates = [date(2027, 1, 1), _OPENS_ON, _LATER]
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_NOW)

        assert [
            point.balance for point in _line(seed_user, account, dates)
        ] == [balance_at.balance_at(account, ctx, on) for on in dates]


class TestTheLineUnderALever:
    """A typed contribution is money put in, not growth."""

    def test_a_typed_contribution_is_in_both_figures(
        self, db, seed_user, seed_periods,
    ):
        """$400.00 a paycheck typed at 0%: one payday by 03-26, 20,400.00."""
        account = _account(seed_user, seed_periods, "0")
        assert _line(
            seed_user, account, [_LATER],
            ProjectionLevers(contribution=Decimal("400.00")),
        ) == [GrowthPoint(balance=Decimal("20400.00"), growth=Decimal("0.00"))]


class TestAnAccountWithNoParameters:
    """Nothing says what it earns, so there is no line."""

    def test_it_is_refused_by_name(self, db, seed_user, seed_periods):
        """The refusal names the account and the read that does answer."""
        account = _account(seed_user, seed_periods, "0")
        db.session.delete(
            load_investment_params_for_accounts([account])[account.id],
        )
        db.session.commit()

        with pytest.raises(ValueError) as refused:
            _line(seed_user, account, [_LATER])
        assert f"account id={account.id} has no investment" in str(
            refused.value,
        )
        assert "forward_balances" in str(refused.value)
