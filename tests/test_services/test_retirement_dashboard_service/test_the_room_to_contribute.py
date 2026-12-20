"""How much more each paycheck could put in is the tightest year's room (plan#4918).

Ruling **plan#4915**: the lever adds one amount to every paycheck from now to
retirement, and a contribution limit is a calendar year's, so the room is the
smallest any year has: what the plan leaves of that year's limit, over that
year's paychecks still ahead.

**The schedule every case reads**, the ``seed_periods`` fixture: ten biweekly
paychecks from 2026-01-02, projected at the same rhythm past them.  2026 holds
26 paydays, 01-02 .. 12-18; 2027 holds 27, 01-01 .. 12-31; and 2028 holds 26,
01-14 .. 12-29, the last before the retirement date.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CalcMethodEnum
from app.extensions import db
from app.services import retirement_levers
from app.services.balance_at import BalanceContext
from app.services.retirement_plan import load_retirement_inputs
from tests._test_helpers import (
    create_transfer,
    make_recurring_raise,
    make_transfer_template,
)

from ._helpers import _deduct, _retiring_account, _settings

_RETIRES_ON = date(2028, 12, 31)


def _room(seed_user, as_of, **what_if):
    """Return the room per paycheck the contribution lever states on *as_of*."""
    inputs = load_retirement_inputs(
        BalanceContext.build(seed_user["user"].id, as_of=as_of),
    )
    return retirement_levers.compute_lever_data(
        inputs, inputs.plan_with(**what_if),
    )["contribution"]["headroom_per_period"]


@pytest.fixture(name="funded")
def _funded(seed_user, seed_periods):
    """Return a builder of the account, its yearly limit and its deduction."""
    def _build(limit, deduction, method=CalcMethodEnum.FLAT):
        account, params = _retiring_account(
            seed_user, seed_periods, _RETIRES_ON,
        )
        params.annual_contribution_limit = Decimal(limit)
        return account, _deduct(seed_user, account, params, deduction, method)
    return _build


class TestTheTightestYearDecides:
    """One amount goes on every paycheck, so one full year refuses it."""

    @pytest.mark.parametrize("as_of", [
        date(2026, 3, 1), date(2026, 8, 28), date(2026, 9, 20),
    ])
    def test_a_limit_filled_every_year_leaves_no_room(
        self, seed_user, funded, as_of,
    ):
        """$1,400.00 a paycheck against $24,500.00: $0.00 whenever it is read.

        Seventeen whole paychecks make $23,800.00 and the eighteenth,
        2026-08-28, takes the $700.00 left; 2027 and 2028 fill the same way.
        Read in March, on that paycheck, and after it.  Spreading the limit
        over the year less this paycheck's own $0.00 offered $942.31 in
        September.
        """
        funded("24500.00", "1400.00")

        assert _room(seed_user, as_of) == Decimal("0.00")

    def test_a_whole_year_ahead_is_tighter_than_the_rest_of_this_one(
        self, seed_user, funded,
    ):
        """$500.00 a paycheck, read 2026-09-20: 2027's $407.41.

        2026: 26 * 500.00 = 13,000.00 leaves 11,500.00 over the seven paydays
        from 09-25, 1,642.86.  2027: 27 * 500.00 = 13,500.00 leaves 11,000.00
        over 27, 407.41.  2028: 11,500.00 over 26, 442.31.
        """
        funded("24500.00", "500.00")

        assert _room(seed_user, date(2026, 9, 20)) == Decimal("407.41")

    def test_the_rest_of_this_year_can_be_the_tightest(
        self, seed_user, funded, seed_periods,
    ):
        """$10,000.00 moved in once this year as well: 2026's $93.75.

        24,500.00 - 13,000.00 - 10,000.00 leaves 1,500.00 over the sixteen
        paydays after 2026-05-10, which is under 2027's 407.41.
        """
        account, _ = funded("24500.00", "500.00")
        create_transfer(
            seed_user, seed_user["account"], account, seed_periods[9],
            amount=Decimal("10000.00"), due_date=date(2026, 5, 15),
        )
        db.session.commit()

        assert _room(seed_user, date(2026, 5, 10)) == Decimal("93.75")


class TestEverythingThePlanPutsInUsesTheLimit:
    """Transfers count beside the deduction, at the plan being looked at."""

    def test_transfers_past_the_limit_leave_no_room(
        self, seed_user, seed_periods,
    ):
        """$300.00 moved in every paycheck is $8,100.00 of 2027's $7,000.00.

        The transfers all go in, so the year is $1,100.00 past its limit: no
        room, and not a negative one.
        """
        account, params = _retiring_account(
            seed_user, seed_periods, _RETIRES_ON, type_name="Roth IRA",
        )
        params.annual_contribution_limit = Decimal("7000.00")
        make_transfer_template(
            db.session, seed_user, account, amount="300.00",
        )
        db.session.commit()

        assert _room(seed_user, date(2026, 9, 20)) == Decimal("0.00")

    def test_a_raise_the_owner_stops_believing_gives_its_room_back(
        self, seed_user, funded,
    ):
        """10% of pay, with a 5% raise each December 13: $42.31, or $57.31 without.

        Retiring on 2027-12-30, so 2027 has the 26 paydays 01-01 .. 12-17.  The
        raise of 2026-12-13 is in every one of them, and 2027's reaches the
        paycheck after them: 26 * 315.00 = 8,190.00 of $9,290.00 leaves
        1,100.00, 42.31 a paycheck.  Believed to end in 2025 it is
        26 * 300.00 = 7,800.00, which leaves 1,490.00: 57.31.  2026 itself is
        never the tightest: 1,490.00 over its seven paydays from 09-25 is
        212.86.
        """
        _, profile = funded("9290.00", "0.1000", CalcMethodEnum.PERCENTAGE)
        _settings(seed_user).planned_retirement_date = date(2027, 12, 30)
        row = make_recurring_raise(
            profile.id, db.session, effective_date=date(2025, 12, 13),
        )
        db.session.commit()

        read_on = date(2026, 9, 20)
        assert _room(seed_user, read_on) == Decimal("42.31")
        assert _room(
            seed_user, read_on, raise_probes={row.id: ("year", 2025)},
        ) == Decimal("57.31")
