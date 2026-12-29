"""The projection's levers: what a page may ask "what if" about (task#4843).

**ruling#4198** (a page's return, raise set and typed contribution are
inputs of the one fold) and **ruling#4842** (a typed contribution replaces the
payroll deduction and the recurring transfers in; one-time transfers and
withdrawals stay in both lines).

**The schedule every case here reads**, the ``seed_periods`` fixture: ten saved
biweekly paychecks from 2026-01-02, the last of them 05-08 .. 05-21, and then
projected paydays 05-22, 06-05 and 06-19.  Every account is asserted at
``$20,000.00`` on 2026-01-02 and read from **2026-03-01**, inside the 02-27
paycheck.  So four paydays are behind the read and after the assertion (01-16,
01-30, 02-13, 02-27), five saved ones are ahead of it (03-13, 03-27, 04-10,
04-24, 05-08) and three projected ones are through 06-30.

Most cases set the stored return to ``0``, so every figure is a count of
paydays times an amount and no growth arithmetic sits between a case and its
oracle.  They read through :func:`~app.services.balance_at.forward_balances`,
the door a page calls.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import balance_at, transfer_service
from app.services.balance_at import ProjectionLevers
from app.services.investment_projection import AccountPayrollFeed
from tests._another_paycheck import unpaid_items_wait_one_paycheck
from tests._test_helpers import (
    an_entered_day,
    create_transfer,
    generate_transfer_of,
    make_investment_account,
    make_salary_profile,
    make_transfer_template,
    on_both_sides,
    recording_folds,
)

from ._helpers import _401k, _ctx, _params_for, _salaried_deduction

# Inside the fifth saved paycheck, 02-27 .. 03-12.
_NOW = date(2026, 3, 1)

# The last day the saved schedule covers, and one with three projected paydays
# past it.
_HORIZON = date(2026, 5, 21)
_PAST_IT = date(2026, 6, 30)

_OPENING = Decimal("20000.00")


def _account(seed_user, seed_periods, *, annual_return="0", **kwargs):
    """Build the 401(k) every case reads, opened at $20,000.00 on 2026-01-02."""
    account = _401k(
        seed_user, seed_periods[0], _OPENING, opened_on=date(2026, 1, 2),
        **kwargs,
    )
    _params_for(account).assumed_annual_return = Decimal(annual_return)
    db.session.commit()
    return account


def _recurring_transfer(seed_user, account, seed_periods, amount):
    """Author *amount* from checking every paycheck, its ten saved rows written.

    Returns:
        ``{payday: Transfer}`` over the saved paychecks.
    """
    template = make_transfer_template(
        db.session, seed_user, account, amount=amount,
    )
    rows = {
        period.start_date: generate_transfer_of(template, period)
        for period in seed_periods
    }
    db.session.commit()
    return rows


def _settle_on(seed_user, transfer, day):
    """Settle *transfer* at its own figure, both sides dated *day*."""
    transfer_service.update_transfer(
        transfer.id, seed_user["user"].id,
        status_id=ref_cache.status_id(StatusEnum.DONE),
        side_days=on_both_sides(
            transfer.from_account_id, transfer.to_account_id,
            an_entered_day(day),
        ),
    )
    db.session.commit()


def _read(seed_user, account, dates, levers=None, *, now=_NOW):
    """Return *account*'s balance at each of *dates*, all after *now*."""
    return balance_at.forward_balances(
        {account: _OPENING}, _ctx(seed_user, now), list(dates),
        None if levers is None else {account.id: levers},
    )[account.id]


class TestNoLeverIsTheStoredPlan:
    """A read that sets nothing is the balance every other page reads."""

    def test_an_empty_lever_set_reads_the_stored_plan_to_the_cent(self, seed_user, seed_periods):
        """``None``, an empty set, and each stored value named all read one line.

        A 7% return, a $500.00 deduction and a $300.00 recurring transfer.
        Naming the stored 7% as the lever is the control that the lever's arm
        and the stored one are one growth rule.
        """
        account = _account(
            seed_user, seed_periods, annual_return="0.07000",
        )
        _salaried_deduction(seed_user, account, "500.00")
        _recurring_transfer(seed_user, account, seed_periods, "300.00")
        dates = [date(2026, 3, 13), _HORIZON, _PAST_IT]

        stored = _read(seed_user, account, dates)
        assert _read(
            seed_user, account, dates, ProjectionLevers(),
        ) == stored
        assert _read(
            seed_user, account, dates,
            ProjectionLevers(annual_return=Decimal("0.07")),
        ) == stored
        # And the line is a line, not three equal zeros.
        assert stored[0] < stored[1] < stored[2]


class TestALeverStartsFromToday:
    """Every lever governs the days after the read's now, and none before it."""

    def test_a_return_lever_sets_the_rate_of_the_days_ahead_alone(self, seed_user, seed_periods):
        """At 0% ahead, the account stays at what it had earned through today.

        A 7% account with no money moving.  Read at 2026-03-02 under a 0%
        lever it holds exactly what the stored plan holds at 2026-03-01, and
        holds it at every later date.  A lever that re-accrued from the last
        balance entry would read $20,000.00: the 59 days from 01-02 through
        03-01 would lose what they earned, and the line would start below
        today.
        """
        account = _account(
            seed_user, seed_periods, annual_return="0.07000",
        )
        today = balance_at.balance_at(
            account, _ctx(seed_user, _NOW), _NOW,
        )
        assert today > _OPENING

        assert _read(
            seed_user, account, [date(2026, 3, 2), _HORIZON, _PAST_IT],
            ProjectionLevers(annual_return=Decimal("0")),
        ) == [today, today, today]

    def test_a_payroll_lever_reprices_the_paychecks_ahead_alone(self, seed_user, seed_periods):
        """$500.00 to today and the lever's $200.00 after it.

        Hand-computed at a 0% return: the four paydays behind the read paid
        ``4 * $500.00 = $2,000.00`` and the five ahead pay ``5 * $200.00 =
        $1,000.00``, so $23,000.00 at the horizon and, three projected paydays
        later, $23,600.00.  Repricing the four behind as well would read
        ``9 * $200.00``: $21,800.00.
        """
        account = _account(seed_user, seed_periods)
        _salaried_deduction(seed_user, account, "500.00")
        lever = ProjectionLevers(payroll=AccountPayrollFeed(
            employee=lambda period: Decimal("200.00"), gross=None,
        ))

        assert _read(seed_user, account, [_HORIZON, _PAST_IT], lever) == [
            Decimal("23000.00"), Decimal("23600.00"),
        ]


class TestTheTypedContribution:
    """ruling#4842: the typed amount stands in for what recurs."""

    def test_it_replaces_the_deduction_and_the_recurring_transfers_in(
        self, seed_user, seed_periods,
    ):
        """$650.00 typed over a $500.00 deduction and a $300.00 transfer.

        Hand-computed at a 0% return.  Through now, in both lines: the four
        deductions behind the read, ``4 * 500 = $2,000.00``, and the five
        recurring transfers filed under paychecks already begun, still
        unsettled and so planned for the day after now, ``5 * 300 =
        $1,500.00``.  A one-time $1,000.00 in and a $200.00 withdrawal are
        planned on paychecks ahead and stay in both lines, ``+$800.00``.

        Stored: the five saved paydays ahead bring ``5 * (500 + 300) =
        $4,000.00`` and the three projected ones ``3 * 800 = $2,400.00``, so
        ``20,000 + 2,000 + 1,500 + 800 + 4,000 = $28,300.00`` then
        $30,700.00.  Typed: ``5 * 650 = $3,250.00`` and ``3 * 650 =
        $1,950.00``, so $27,550.00 then $29,500.00.
        """
        account = _account(seed_user, seed_periods)
        checking = seed_user["account"]
        _salaried_deduction(seed_user, account, "500.00")
        _recurring_transfer(seed_user, account, seed_periods, "300.00")
        create_transfer(
            seed_user, checking, account, seed_periods[6],
            amount=Decimal("1000.00"),
        )
        create_transfer(
            seed_user, account, checking, seed_periods[7],
            amount=Decimal("200.00"),
        )
        db.session.commit()

        assert _read(seed_user, account, [_HORIZON, _PAST_IT]) == [
            Decimal("28300.00"), Decimal("30700.00"),
        ]
        assert _read(
            seed_user, account, [_HORIZON, _PAST_IT],
            ProjectionLevers(contribution=Decimal("650.00")),
        ) == [Decimal("27550.00"), Decimal("29500.00")]

    def test_typing_zero_stops_both_and_is_not_an_empty_box(self, seed_user, seed_periods):
        """Zero is an amount: the line goes flat at what is already in.

        The case above without its one-time rows: ``20,000 + 2,000 + 1,500 =
        $23,500.00`` from the day after now to any date.
        """
        account = _account(seed_user, seed_periods)
        _salaried_deduction(seed_user, account, "500.00")
        _recurring_transfer(seed_user, account, seed_periods, "300.00")

        assert _read(
            seed_user, account, [date(2026, 3, 2), _HORIZON, _PAST_IT],
            ProjectionLevers(contribution=Decimal("0")),
        ) == [Decimal("23500.00")] * 3

    def test_typing_the_current_deduction_draws_the_same_line(self, seed_user, seed_periods):
        """The question the ruling was asked to settle: $0.00 apart, with growth.

        A 7% return and a $500.00 deduction, $500.00 typed.  The engine's line
        drifted from the fold's over the same plan.
        """
        account = _account(
            seed_user, seed_periods, annual_return="0.07000",
        )
        _salaried_deduction(seed_user, account, "500.00")
        dates = [date(2026, 3, 13), _HORIZON, _PAST_IT, date(2030, 1, 1)]

        assert _read(
            seed_user, account, dates,
            ProjectionLevers(contribution=Decimal("500.00")),
        ) == _read(seed_user, account, dates)

    def test_an_account_nothing_funds_takes_a_typed_amount(self, seed_user, seed_periods):
        """A plain IRA has no payroll and no limit on file, and still answers.

        Hand-computed at a 0% return: ``5 * $100.00`` by the horizon and
        ``3 * $100.00`` after it.
        """
        account = make_investment_account(
            seed_user, db.session, seed_periods[0], _OPENING,
            name="IRA", type_name="Traditional IRA",
        )
        _params_for(account).assumed_annual_return = Decimal("0")
        db.session.commit()

        assert _read(
            seed_user, account, [_HORIZON, _PAST_IT],
            ProjectionLevers(contribution=Decimal("100.00")),
        ) == [Decimal("20500.00"), Decimal("20800.00")]

    def test_the_years_limit_caps_it_and_the_match_sizes_off_it(self, seed_user, seed_periods):
        """$1,000.00 typed against a $2,500.00 limit, matched.

        Hand-computed at a 0% return, with no deduction, so nothing has used
        the year's limit by now.  The five saved paydays ahead put in 1,000,
        1,000, 500, 0 and 0.  The match is 50% of the employee amount up to 6%
        of the $3,019.23 paycheck, ``round(3019.23 * 0.06) = $181.15``, so
        ``round(181.15 * 0.50) = $90.58`` on each of the first three and $0.00
        after.  ``20,000 + 2,500 + 3 * 90.58 = $22,771.74``, and no later 2026
        payday adds to it.

        Typed $100.00 stays under both caps: five paydays of ``100 + 50``, so
        $20,750.00.
        """
        account = _account(
            seed_user, seed_periods, employer_type="match",
            match_pct=Decimal("0.5000"), match_cap_pct=Decimal("0.0600"),
        )
        profile = make_salary_profile(
            seed_user, db.session, pay=Decimal("3019.23"),
        )
        db.session.flush()
        params = _params_for(account)
        params.salary_profile_id = profile.id
        params.annual_contribution_limit = Decimal("2500.00")
        db.session.commit()

        assert _read(
            seed_user, account, [_HORIZON, date(2026, 12, 31)],
            ProjectionLevers(contribution=Decimal("1000.00")),
        ) == [Decimal("22771.74"), Decimal("22771.74")]
        assert _read(
            seed_user, account, [_HORIZON],
            ProjectionLevers(contribution=Decimal("100.00")),
        ) == [Decimal("20750.00")]

    def test_a_replaced_transfer_uses_none_of_the_years_limit(self, seed_user, seed_periods):
        """$1,000.00 typed over a $300.00 transfer, against an $8,500.00 limit.

        Hand-computed at a 0% return with no deduction.  The five transfers
        through now use ``5 * 300 = $1,500.00`` and stay in the balance, which
        leaves $7,000.00: the five saved paydays ahead and the projected 05-22
        and 06-05 put in $1,000.00 each, and from 06-19 the year is full.  So
        ``20,000 + 1,500 + 5,000 = $26,500.00`` at the horizon, then
        $28,500.00 through the end of the year.

        The transfers it replaces are not paid in, so they use no room.  Still
        counting the saved ones would fill the limit on 05-22, $27,000.00;
        still counting the estimated ones, on 06-05, $27,900.00.
        """
        account = _account(seed_user, seed_periods)
        _params_for(account).annual_contribution_limit = Decimal("8500.00")
        _recurring_transfer(seed_user, account, seed_periods, "300.00")

        assert _read(
            seed_user, account, [_HORIZON, _PAST_IT, date(2026, 12, 31)],
            ProjectionLevers(contribution=Decimal("1000.00")),
        ) == [Decimal("26500.00"), Decimal("28500.00"), Decimal("28500.00")]

    def test_a_recurring_transfer_paid_early_counts_toward_the_typed_amount(
        self, seed_user, seed_periods,
    ):
        """The 03-27 paycheck's $300.00, already moved on 02-20.

        Its cash is in today's balance, so it is not taken back out, and the
        typed amount is everything that paycheck puts in.  Hand-computed at a
        0% return with $650.00 typed: ``4 * 500 + 5 * 300 = $3,500.00``
        through now, the $300.00 paid early, and ahead ``4 * 650`` beside the
        ``650 - 300 = $350.00`` left to put in on 03-27: ``20,000 + 3,500 +
        300 + 2,600 + 350 = $26,750.00``, the same total as nothing paid
        early.  Counting both would read $27,050.00.

        Typed $100.00, the early $300.00 is already past it, so that paycheck
        puts nothing more in: ``20,000 + 3,500 + 300 + 4 * 100 =
        $24,200.00``.
        """
        account = _account(seed_user, seed_periods)
        _salaried_deduction(seed_user, account, "500.00")
        rows = _recurring_transfer(
            seed_user, account, seed_periods, "300.00",
        )
        _settle_on(
            seed_user, rows[date(2026, 3, 27)], date(2026, 2, 20),
        )

        assert _read(
            seed_user, account, [_HORIZON],
            ProjectionLevers(contribution=Decimal("650.00")),
        ) == [Decimal("26750.00")]
        assert _read(
            seed_user, account, [_HORIZON],
            ProjectionLevers(contribution=Decimal("100.00")),
        ) == [Decimal("24200.00")]


class TestOneReadServesManyDates:
    """A sample does not move when the read runs further."""

    def test_a_balance_is_the_same_however_far_the_read_runs(self, seed_user, seed_periods):
        """Each date asked alone equals that date inside a ten-year read.

        Everything the fold can hold is live: a 7% return, a match, a limit
        the year reaches, a deduction, a recurring transfer estimated past the
        saved schedule, and a planned withdrawal.  The dates sit on a payday,
        mid-paycheck on either side of the horizon, at a year's end and on its
        first payday, where a limit or an estimate that looked ahead would
        show.  Under the stored plan and under all three levers.
        """
        account = _account(
            seed_user, seed_periods, annual_return="0.07000",
            employer_type="match", match_pct=Decimal("0.5000"),
            match_cap_pct=Decimal("0.0600"),
        )
        _salaried_deduction(seed_user, account, "500.00")
        _params_for(account).annual_contribution_limit = Decimal("9700.00")
        _recurring_transfer(seed_user, account, seed_periods, "300.00")
        create_transfer(
            seed_user, account, seed_user["account"], seed_periods[7],
            amount=Decimal("200.00"),
        )
        db.session.commit()
        dates = [
            date(2026, 3, 13), date(2026, 5, 15), date(2026, 5, 25),
            date(2026, 12, 31), date(2027, 1, 1), date(2028, 2, 29),
        ]
        all_three = ProjectionLevers(
            annual_return=Decimal("0.10"),
            payroll=AccountPayrollFeed(
                employee=lambda period: Decimal("450.00"),
                gross=lambda period: Decimal("3500.00"),
            ),
            contribution=Decimal("650.00"),
        )

        for levers in (None, all_three):
            together = _read(
                seed_user, account, [*dates, date(2036, 3, 1)], levers,
            )
            alone = [
                _read(seed_user, account, [day], levers)[0] for day in dates
            ]
            assert alone == together[:-1], levers


class TestTypingTheAmountSetChangesNothing:
    """ruling#4842's promise with a yearly cap in force (task#4916)."""

    @pytest.mark.parametrize("capped_by", ["the account", "the deduction"])
    def test_a_typed_amount_meets_the_cap_the_deduction_meets(
        self, seed_user, seed_periods, capped_by,
    ):
        """$300.00 a paycheck, $1,400.00 a year, at 7%: one line through 2028.

        Four paydays after the opening day's are behind the read, and the cap
        is met on the last of them, 02-27.  Typing the $300.00 already set
        reads the stored plan to the cent on every date, whichever cap it is.
        Typing $350.00 meets the same cap: at 0% each year still takes
        $1,400.00, so it reads the same at each year's end.
        """
        account = _account(
            seed_user, seed_periods, annual_return="0.07000",
        )
        deduction = _salaried_deduction(seed_user, account, "300.00")
        if capped_by == "the account":
            _params_for(account).annual_contribution_limit = Decimal("1400.00")
        else:
            deduction.annual_cap = Decimal("1400.00")
        db.session.commit()

        days = [
            date(2026, 12, 31), date(2027, 1, 20), date(2027, 6, 30),
            date(2028, 12, 31),
        ]
        stored = _read(seed_user, account, days)
        assert stored == _read(
            seed_user, account, days,
            ProjectionLevers(contribution=Decimal("300.00")),
        )

        _params_for(account).assumed_annual_return = Decimal("0")
        db.session.commit()
        year_ends = [date(2026, 12, 31), date(2027, 12, 31)]
        # $20,000.00 holds the opening day's own $300.00, so 2026 adds the
        # other 1,100.00 and 2027 the whole 1,400.00.
        assert _read(
            seed_user, account, year_ends,
            ProjectionLevers(contribution=Decimal("350.00")),
        ) == [Decimal("21100.00"), Decimal("22500.00")]

    def test_a_deductions_cap_leaves_the_typed_transfers_alone(self, seed_user, seed_periods):
        """$300.00 off each paycheck up to $1,400.00, and $100.00 moved in.

        The deduction's cap never held the transfers, so typing the $400.00
        that is set still puts in a year's $100.00 transfers: read 2026-03-01
        with the cap met, 21 paydays are left in 2026 (03-13 .. 12-18), so
        both lines add 21 * 100.00 = 2,100.00 by the year's end.  Held to the
        $1,400.00 alone the typed line would add nothing.
        """
        account = _account(seed_user, seed_periods)
        deduction = _salaried_deduction(seed_user, account, "300.00")
        deduction.annual_cap = Decimal("1400.00")
        _recurring_transfer(seed_user, account, seed_periods, "100.00")

        [now, stored] = _read(
            seed_user, account, [date(2026, 3, 2), date(2026, 12, 31)],
        )
        assert stored - now == Decimal("2100.00")
        assert _read(
            seed_user, account, [date(2026, 12, 31)],
            ProjectionLevers(contribution=Decimal("400.00")),
        ) == [stored]


class TestThePassFoldsOncePerLeverSet:
    """A read pass keeps each account's fold and samples it again (task#4878).

    Every account here returns 7% and takes $500.00 of each paycheck, so its
    balance moves every day and a fold that stopped short would read as flat.
    """

    _FAR = date(2036, 3, 1)

    def _funded(self, seed_user, seed_periods):
        """Build the account, with its deduction."""
        account = _account(
            seed_user, seed_periods, annual_return="0.07000",
        )
        _salaried_deduction(seed_user, account, "500.00")
        db.session.commit()
        return account

    def test_a_nearer_date_is_read_off_the_fold_already_held(self, seed_user, seed_periods):
        """Ten years asked first, then two dates inside them: one fold.

        The two dates read what a pass asking for them alone reads.
        """
        account = self._funded(seed_user, seed_periods)
        near = [date(2026, 3, 13), _PAST_IT]
        alone = _read(seed_user, account, near)
        ctx = _ctx(seed_user, _NOW)

        with recording_folds() as folds:
            balance_at.forward_balances({account: _OPENING}, ctx, [self._FAR])
            held = balance_at.forward_balances({account: _OPENING}, ctx, near)

        assert held[account.id] == alone
        assert folds == [(account.id, ProjectionLevers(), self._FAR)]

    def test_a_later_date_folds_again_and_does_not_read_flat(self, seed_user, seed_periods):
        """The nearer date asked first: the far one is not read off its end.

        The control for the case above.  A fold handed back past its last day
        would answer 2036 with the balance of 2026-06-30.
        """
        account = self._funded(seed_user, seed_periods)
        [alone] = _read(seed_user, account, [self._FAR])
        ctx = _ctx(seed_user, _NOW)

        with recording_folds() as folds:
            [near] = balance_at.forward_balances(
                {account: _OPENING}, ctx, [_PAST_IT],
            )[account.id]
            [far] = balance_at.forward_balances(
                {account: _OPENING}, ctx, [self._FAR],
            )[account.id]

        assert far == alone
        assert far > near
        assert [reach for *_, reach in folds] == [_PAST_IT, self._FAR]

    def test_each_lever_set_holds_a_fold_of_its_own(self, seed_user, seed_periods):
        """Stored, typed 5%, stored again, 5% typed as 0.050: two folds.

        The stored plan's reader after the what-if gets the stored plan's
        figure, and one return written two ways is one lever set.
        """
        account = self._funded(seed_user, seed_periods)
        ctx = _ctx(seed_user, _NOW)

        def _at(levers):
            [balance] = balance_at.forward_balances(
                {account: _OPENING}, ctx, [self._FAR],
                None if levers is None else {account.id: levers},
            )[account.id]
            return balance

        what_if = ProjectionLevers(annual_return=Decimal("0.05"))
        with recording_folds() as folds:
            stored = _at(None)
            typed = _at(what_if)
            assert _at(None) == stored
            assert _at(
                ProjectionLevers(annual_return=Decimal("0.050")),
            ) == typed
        assert typed < stored
        assert folds == [
            (account.id, ProjectionLevers(), self._FAR),
            (account.id, what_if, self._FAR),
        ]

    def test_the_current_paycheck_is_not_the_held_folds_last_one(self, seed_user, seed_periods):
        """After a ten-year read, the paycheck 2026-03-01 falls in is 02-27's.

        Its deduction is the fifth of the year, after 01-02, 01-16, 01-30 and
        02-13, so 5 * 500.00 = 2,500.00 is paid in through it.
        """
        account = self._funded(seed_user, seed_periods)
        ctx = _ctx(seed_user, _NOW)
        with recording_folds() as folds:
            balance_at.forward_balances({account: _OPENING}, ctx, [self._FAR])
            current = balance_at.current_paycheck_contributions(
                [account], ctx,
            )[account.id].record

        assert current.payday == date(2026, 2, 27)
        assert current.employee == Decimal("500.00")
        assert current.year_to_date == Decimal("2500.00")
        assert [reach for *_, reach in folds] == [self._FAR]

    def test_the_grid_samples_the_fold_the_balances_read(self, seed_user, seed_periods):
        """The grid's columns and a page's balances come off one fold.

        The grid resolved a fold of its own over the cash fold it shares.
        """
        account = self._funded(seed_user, seed_periods)
        ctx = _ctx(seed_user, _NOW)
        with recording_folds() as folds:
            [balance] = balance_at.forward_balances(
                {account: _OPENING}, ctx, [_HORIZON],
            )[account.id]
            view = balance_at.grid_balance_view(account, ctx)

        assert view.columns[seed_periods[-1].id].balance == balance
        assert [reach for *_, reach in folds] == [_HORIZON]


def test_a_transfer_that_waits_counts_where_it_was_planned(monkeypatch, seed_user, seed_periods):
    """Every unpaid transfer in waits one paycheck, and no balance moves, typed amount or none.

    The paycheck an item is in and the one it was planned for are one today (step#6533).  The
    employer matches half of up to $181.15, 6% of the $3,019.23 paycheck, so the $50.00 each
    payday brings is matched $25.00, and two counted on one payday $50.00.  Read from
    2026-03-01, a typed amount replaces the transfers planned from 03-13 on and leaves 02-27's;
    read from 05-30, inside a paycheck past the last saved one, it leaves that paycheck's too,
    which is an estimate.
    """
    account = _account(
        seed_user, seed_periods, employer_type="match",
        match_pct=Decimal("0.5000"), match_cap_pct=Decimal("0.0600"),
    )
    _params_for(account).salary_profile_id = make_salary_profile(
        seed_user, db.session, pay=Decimal("3019.23"),
    ).id
    _recurring_transfer(seed_user, account, seed_periods, "50.00")
    typed = ProjectionLevers(contribution=Decimal("100.00"))

    def _every_read():
        return [
            _read(seed_user, account, dates, levers, now=now)
            for now, dates in (
                (_NOW, [date(2026, 3, 13), _HORIZON, _PAST_IT]),
                (date(2026, 5, 30), [_PAST_IT]),
            )
            for levers in (None, typed)
        ]

    before = _every_read()
    unpaid_items_wait_one_paycheck(monkeypatch, seed_user["user"].id)

    assert _every_read() == before
