"""What goes into an account per paycheck: "you $X / employer $Y" (task plan#4844).

:mod:`app.services.paycheck_contributions` and the balance seam's record of the
current paycheck it reads (:func:`~app.services.balance_at
.current_paycheck_contributions`).

**The schedule every case reads**, the ``seed_periods`` fixture: ten biweekly
paychecks from 2026-01-02, read on **2026-03-01**.  The current paycheck is the
fifth, paid 02-27; the four before it were paid 01-02, 01-16, 01-30 and 02-13.
A biweekly year holds 26 paychecks.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import CalcMethodEnum, PaycheckLineKindEnum
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.transfer_template import TransferTemplate
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.paycheck_contributions import (
    PaycheckContribution,
    contributions_per_paycheck,
)
from app.services.projection_inputs import load_investment_params_for_accounts
from tests._test_helpers import (
    append_balance_assertion,
    create_transfer,
    make_cadence_rule,
    make_investment_account,
    make_salary_profile,
    settle_instant_on,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY

_NOW = date(2026, 3, 1)


def _params(account):
    """Return *account*'s ``InvestmentParams`` row."""
    return load_investment_params_for_accounts([account])[account.id]


def _account(seed_user, seed_periods, **kwargs):
    """Build the $20,000.00 account every case reads."""
    return make_investment_account(
        seed_user, db.session, seed_periods[0], Decimal("20000.00"), **kwargs,
    )


def _funded_by(seed_user, account, deduction=None):
    """Have a $3,000.00 paycheck fund *account*, taking *deduction* from it.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        account: The account; its parameters name the job.
        deduction: A flat dollar amount as a string, or ``None`` for none.
    """
    profile = make_salary_profile(
        seed_user, db.session, pay=Decimal("3000.00"),
    )
    _params(account).salary_profile_id = profile.id
    if deduction is not None:
        db.session.add(PaycheckLine(
            salary_profile_id=profile.id,
            target_account_id=account.id,
            name="401k deferral",
            amount=Decimal(deduction),
            calc_method_id=ref_cache.calc_method_id(CalcMethodEnum.FLAT),
            paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(
                PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
            ),
            is_active=True,
        ))
    db.session.commit()


def _monthly_transfer(seed_user, account, amount):
    """Author *amount* a month from checking into *account*, on the 20th."""
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        from_account_id=seed_user["account"].id,
        to_account_id=account.id,
        name="To the 401k",
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal(amount))
    make_cadence_rule(template, MONTHLY, starts_on=date(2026, 1, 20))
    db.session.commit()


def _per_paycheck(seed_user, account, *, as_of=_NOW):
    """Return the producer's answer for *account*, read on *as_of*."""
    return contributions_per_paycheck(
        [account], BalanceContext.build(seed_user["user"].id, as_of=as_of),
        load_investment_params_for_accounts([account]),
    )[account.id]


class TestWhatTheOwnerPutsIn:
    """The current paycheck's deduction and a year of recurring transfers."""

    def test_the_deduction_and_a_monthly_transfer_spread_over_the_year(
        self, db, seed_user, seed_periods,
    ):
        """$500.00 off each paycheck and $300.00 a month: $638.46.

        300.00 * 12 / 26 = 138.4615..., and 500.00 + 138.46 = 638.46.  The
        transfer lands on the 20th, so the current paycheck, 02-27 .. 03-12,
        holds none of it: a figure read off that paycheck alone would say
        $500.00.

        The year's limit counts the five deductions, 5 * 500.00 = 2,500.00, and
        no transfer, since this template has no saved rows.
        """
        account = _account(seed_user, seed_periods)
        _funded_by(seed_user, account, deduction="500.00")
        _monthly_transfer(seed_user, account, "300.00")

        assert _per_paycheck(seed_user, account) == PaycheckContribution(
            employee=Decimal("638.46"), employer=Decimal("0"),
            year_to_date=Decimal("2500.00"),
        )

    def test_a_one_time_transfer_is_not_a_paychecks(
        self, db, seed_user, seed_periods,
    ):
        """$900.00 planned once into the current paycheck leaves $0.00.

        It is in the account, so it does use $900.00 of the year's $7,000.00.
        """
        account = _account(seed_user, seed_periods)
        _params(account).annual_contribution_limit = Decimal("7000.00")
        create_transfer(
            seed_user, seed_user["account"], account, seed_periods[4],
            amount=Decimal("900.00"),
        )
        db.session.commit()

        assert _per_paycheck(seed_user, account) == PaycheckContribution(
            employee=Decimal("0.00"), employer=Decimal("0"),
            year_to_date=Decimal("900.00"),
        )


class TestWhatTheEmployerPutsIn:
    """The employer rule over the owner's per-paycheck figure."""

    def test_a_match_is_sized_on_the_spread_transfer(
        self, db, seed_user, seed_periods,
    ):
        """Half of up to 6% of $3,000.00, on $138.46: $69.23.

        The match counts at most 3,000.00 * 0.06 = 180.00, which 138.46 is
        under, so it is 138.46 * 0.50 = 69.23.  Sized on the current
        paycheck's own transfers it would be $0.00.
        """
        account = _account(
            seed_user, seed_periods, employer_type="match",
            match_pct=Decimal("0.50"), match_cap_pct=Decimal("0.06"),
        )
        _funded_by(seed_user, account)
        _monthly_transfer(seed_user, account, "300.00")

        assert _per_paycheck(seed_user, account) == PaycheckContribution(
            employee=Decimal("138.46"), employer=Decimal("69.23"),
            year_to_date=Decimal("0"),
        )

    def test_a_rule_no_job_funds_puts_in_nothing(
        self, db, seed_user, seed_periods,
    ):
        """The same match with no funding job recorded: $138.46 and $0.00.

        There is no pay to take 6% of, and the developer's 2026-09-04 ruling is
        that such an account models no employer money.  The yearly limit is what
        makes the paycheck's record exist at all here, its gross unknown.
        """
        account = _account(
            seed_user, seed_periods, employer_type="match",
            match_pct=Decimal("0.50"), match_cap_pct=Decimal("0.06"),
        )
        _params(account).annual_contribution_limit = Decimal("7000.00")
        _monthly_transfer(seed_user, account, "300.00")

        record = balance_at.current_paycheck_contributions(
            [account], BalanceContext.build(seed_user["user"].id, as_of=_NOW),
        )[account.id]
        assert record.gross is None
        assert _per_paycheck(seed_user, account) == PaycheckContribution(
            employee=Decimal("138.46"), employer=Decimal("0"),
            year_to_date=Decimal("0"),
        )

    def test_before_the_first_payday_there_is_no_paycheck(
        self, db, seed_user, seed_periods,
    ):
        """Read on 2025-12-20, two weeks before the first payday: nothing."""
        account = _account(
            seed_user, seed_periods, employer_type="match",
            match_pct=Decimal("0.50"), match_cap_pct=Decimal("0.06"),
        )
        _funded_by(seed_user, account, deduction="500.00")
        before = date(2025, 12, 20)

        ctx = BalanceContext.build(seed_user["user"].id, as_of=before)
        assert balance_at.current_paycheck_contributions(
            [account], ctx,
        ) == {account.id: None}
        assert _per_paycheck(
            seed_user, account, as_of=before,
        ) == PaycheckContribution(
            employee=Decimal("0.00"), employer=Decimal("0"),
            year_to_date=Decimal("0"),
        )


class TestTheCurrentPaychecksRecord:
    """The seam's record is the walk's: its limit, its match, its gross."""

    def test_the_yearly_limit_caps_the_current_paycheck(
        self, db, seed_user, seed_periods,
    ):
        """$300.00 a paycheck against $1,400.00 a year leaves $200.00.

        Four paydays before this one took 4 * 300.00 = 1,200.00, so 200.00 is
        left for the fifth and it uses the year up.  A match of half of up to
        6% of 3,000.00 = 180.00 pays 90.00 on it.
        """
        account = _account(
            seed_user, seed_periods, employer_type="match",
            match_pct=Decimal("0.50"), match_cap_pct=Decimal("0.06"),
        )
        _params(account).annual_contribution_limit = Decimal("1400.00")
        _funded_by(seed_user, account, deduction="300.00")

        record = balance_at.current_paycheck_contributions(
            [account], BalanceContext.build(seed_user["user"].id, as_of=_NOW),
        )[account.id]
        assert record.payday == date(2026, 2, 27)
        assert record.employee == Decimal("200.00")
        assert record.employer == Decimal("90.00")
        assert record.year_to_date == Decimal("1400.00")
        assert record.gross == Decimal("3000.00")
        assert _per_paycheck(seed_user, account) == PaycheckContribution(
            employee=Decimal("200.00"), employer=Decimal("90.00"),
            year_to_date=Decimal("1400.00"),
        )

    def test_the_year_to_date_counts_paydays_before_the_latest_balance_entry(
        self, db, seed_user, seed_periods,
    ):
        """A balance entered on 02-20 does not hand the year's limit back.

        $300.00 off each of the five paychecks through 02-27 and $250.00 moved
        in from checking this paycheck: 5 * 300.00 + 250.00 = 1,750.00.  Four
        of those paydays are on or before the balance entry, so the money is
        inside the $21,000.00 it states, and the year has still used it
        (ruling plan#4868).  Counting from the entry would say 550.00, and
        counting transfers alone, as the limit card did until plan task
        plan#4846 (finding plan#4205), 250.00.
        """
        account = _account(seed_user, seed_periods)
        _funded_by(seed_user, account, deduction="300.00")
        create_transfer(
            seed_user, seed_user["account"], account, seed_periods[4],
            amount=Decimal("250.00"),
        )
        append_balance_assertion(
            db.session, account, Decimal("21000.00"),
            settle_instant_on(date(2026, 2, 20)),
        )
        db.session.commit()

        assert _per_paycheck(
            seed_user, account,
        ).year_to_date == Decimal("1750.00")
