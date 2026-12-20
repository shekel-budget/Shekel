"""The retire-later search folds each account once per lever set (task plan#4878).

The search pictures one plan at eight or more retirement dates.  Only the date
differs between them, so every one of them is a sample of the same running
balance, and the read pass holds that balance once.

**The scenario**: a 401(k) of $100,000.00 at 10.5%, retiring 240 months after
2026-03-01, paid by a job whose employer adds 5% of each paycheck and whose pay
rises 2% a year.  It is short at its date and funded inside the 180 months the
search may add, so the search bisects.  The calendar is the ``seed_periods``
fixture: ten biweekly paychecks from 2026-01-02, the last ending 2026-05-21.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.extensions import db
from app.models.user import UserSettings
from app.services import retirement_levers
from app.services.balance_at import BalanceContext, ProjectionLevers
from app.services.projection_inputs import load_investment_params_for_accounts
from app.services.retirement_plan import load_retirement_inputs, picture_at
from app.services.retirement_readiness import readiness_from_picture
from tests._test_helpers import (
    make_investment_account,
    make_recurring_raise,
    make_salary_profile,
    recording_folds,
)

# Inside the fifth paycheck, 02-27 .. 03-12.
_NOW = date(2026, 3, 1)

# The last day the saved schedule covers.
_SAVED_THROUGH = date(2026, 5, 21)

# The search's cap, in months.
_CAP = 180


@pytest.fixture(name="raise_row")
def _raise_row(seed_user, seed_periods):
    """Build the scenario and return the job's one recurring raise."""
    account = make_investment_account(
        seed_user, db.session, seed_periods[0], Decimal("100000.00"),
    )
    profile = make_salary_profile(
        seed_user, db.session, pay=Decimal("3000.00"),
    )
    row = make_recurring_raise(
        profile.id, db.session, effective_date=date(2027, 1, 1),
        percentage=Decimal("0.0200"),
    )
    params = load_investment_params_for_accounts([account])[account.id]
    params.assumed_annual_return = Decimal("0.10500")
    params.salary_profile_id = profile.id
    params.employer_contribution_type_id = (
        ref_cache.employer_contribution_type_id(
            EmployerContributionTypeEnum.FLAT_PERCENTAGE,
        )
    )
    params.employer_flat_percentage = Decimal("0.0500")
    db.session.query(UserSettings).filter_by(
        user_id=seed_user["user"].id,
    ).one().planned_retirement_date = date(2046, 3, 1)
    db.session.commit()
    return row


def _inputs(seed_user):
    """Load a render's inputs on a pass of its own."""
    return load_retirement_inputs(
        BalanceContext.build(seed_user["user"].id, as_of=_NOW),
    )


def _searched(inputs, point):
    """Run both levers from *point* and return the last day of each end's axis.

    Returns:
        ``(at the plan's own date, at the search's cap)``: the last day the
        picture at each reads a balance for.
    """
    before = len(inputs.picture_memo)
    levers = retirement_levers.compute_lever_data(inputs, point)
    # The premise: the search bisected, so it tried more dates than its ends.
    assert levers["retire_later"]["state"] == "solved"
    assert len(inputs.picture_memo) - before >= 6
    return tuple(
        picture_at(inputs, replace(point, month_offset=months))
        .axis[-1].end_date
        for months in (0, _CAP)
    )


class TestTheSearchFoldsOncePerLeverSet:
    """However many dates it tries, only a date past every other folds again."""

    @pytest.mark.usefixtures("raise_row")
    def test_a_render_folds_the_stored_plan_for_four_reaches(self, seed_user):
        """One page: the paycheck it is in, the saved schedule, the plan, the cap.

        Four folds of the one account, each running further than the last, for
        the eight or more dates pictured.  It was one fold a picture.  All four
        are the stored plan's, so the search reads the balance the page
        displays rather than a second one under a lever that changes nothing.
        """
        with recording_folds() as folds:
            inputs = _inputs(seed_user)
            readiness_from_picture(picture_at(inputs, inputs.stored_plan))
            own_date, cap = _searched(inputs, inputs.stored_plan)

        assert [(levers, reach) for _id, levers, reach in folds] == [
            (ProjectionLevers(), reach)
            for reach in (_NOW, _SAVED_THROUGH, own_date, cap)
        ]

    @pytest.mark.usefixtures("raise_row")
    def test_a_typed_return_folds_again(self, seed_user):
        """The control: a 10% what-if is a different balance, folded for itself."""
        inputs = _inputs(seed_user)
        retirement_levers.compute_lever_data(inputs)
        typed = inputs.plan_with(return_rate_override=Decimal("0.10000"))
        with recording_folds() as folds:
            own_date, cap = _searched(inputs, typed)

        lever = ProjectionLevers(annual_return=Decimal("0.10000"))
        assert [(levers, reach) for _id, levers, reach in folds] == [
            (lever, own_date), (lever, cap),
        ]

    def test_a_probed_raise_is_one_lever_set_at_every_date(
        self, seed_user, raise_row,
    ):
        """A raise believed to end in 2030 is priced once and folded as one set.

        Priced again at each date, the feed would be a new lever set at each
        and the account folded for every one.
        """
        inputs = _inputs(seed_user)
        probed = inputs.plan_with(raise_probes={raise_row.id: ("year", 2030)})
        with recording_folds() as folds:
            own_date, cap = _searched(inputs, probed)

        assert [reach for *_, reach in folds] == [own_date, cap]
        [lever] = {levers for _id, levers, _reach in folds}
        assert lever.payroll is not None
        assert lever.annual_return is None


class TestNoFigureMoves:
    """Each date reads what a render that asked for nothing else reads."""

    def test_every_picture_matches_one_taken_on_its_own_pass(
        self, seed_user, raise_row,
    ):
        """The stored plan, a typed return and a probed raise, at four dates.

        The shared pass asks the cap first, so every nearer date is sampled off
        the longest fold it can be.  Seven months is a date inside the search
        and ninety its first midpoint.
        """
        shared = _inputs(seed_user)
        asked = (
            {},
            {"return_rate_override": Decimal("0.10000")},
            {"raise_probes": {raise_row.id: ("year", 2030)}},
        )
        ends = []
        for what_if in asked:
            for months in (_CAP, 0, 7, 90):
                point = replace(
                    shared.plan_with(**what_if), month_offset=months,
                )
                alone = _inputs(seed_user)
                [held] = picture_at(shared, point).projections
                [own] = picture_at(alone, point).projections
                assert held["path"] == own["path"], (what_if, months)
                ends.append(held["projected_balance"])
        # Twelve different plans, not one answered twelve times.
        assert len(set(ends)) == len(ends) == 12
