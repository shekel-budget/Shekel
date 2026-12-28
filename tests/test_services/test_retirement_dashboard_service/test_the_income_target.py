"""The months a pension averages, and the pass's own pricer behind the income target.

Which paychecks the target reads and what a month of them is:
``test_the_last_working_year.py``.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.enums import WithholdingKindEnum
from app.extensions import db
from app.models.pension_profile import PensionProfile
from app.models.ref import FilingStatus
from app.models.salary_profile import SalaryProfile
from app.models.user import UserSettings
from app.services.retirement_plan import picture_at
from app.utils.dates import add_months
from tests._test_helpers import (
    add_test_pay_stub,
    make_recurring_raise,
    make_salary_profile,
    fica_only_law,
    start_test_pay_list,
)

from ._helpers import _picture


class TestTheRetirementDateAloneMovesThePension:
    """A pension is of the months before its date, whatever day the page is opened.

    step#7110.  The pay the average was picked from began in January of the
    read pass's year until then: ``compute_pension_summary`` took that day
    from pay-calendar plan step **C2-f2e** (ledger row **P55**), and
    ``date.today()`` before it.  Within four years of retiring, fewer years
    than the plan averages were left, and one more went each New Year.  No day
    reaches the producer now, so what is graded is the page's own figure
    (:func:`_picture`, the route's two steps) at pinned days in different
    years, one of them after the date.

    The owner: $2,000.00 a paycheck, 10% each July 1 from 2027, hired
    2010-01-01, retiring 2030-06-01, a 1.75% plan averaging four years.  Each
    step to the cent, x 26::

        to June 2027   2,000.00 -> 52,000.00
        July 2027      2,200.00 -> 57,200.00
        July 2028      2,420.00 -> 62,920.00
        July 2029      2,662.00 -> 69,212.00
        July 2030      2,928.20 -> 76,133.20, after the stored date

    June 2026 through May 2030 is 13, 12, 12 and 11 months of the first four:
    676,000.00 + 686,400.00 + 755,040.00 + 761,332.00 = 2,878,772.00, / 48 =
    59,974.416... -> 59,974.42.  Service is 7,456 days / 365.25 = 20.41
    years, so 0.0175 x 20.41 x 59,974.42 = 21,421.363... a year, / 12 =
    1,785.113... -> 1,785.11 a month.
    """

    @staticmethod
    def _seed(seed_user):
        """Commit the class's owner: a job, its raise and its pension."""
        filing = db.session.query(FilingStatus).first()
        profile = SalaryProfile(
            period_end_days_before_payday=6,
            user_id=seed_user["user"].id,
            scenario_id=seed_user["scenario"].id,
            filing_status_id=filing.id,
            name="Main",
            state_code="NC",
            is_active=True,
        )
        db.session.add(profile)
        start_test_pay_list(profile, Decimal("2000.00"))
        db.session.flush()
        make_recurring_raise(
            profile.id, db.session,
            effective_date=date(2027, 7, 1), percentage=Decimal("0.1000"),
        )
        db.session.add(PensionProfile(
            user_id=seed_user["user"].id,
            salary_profile_id=profile.id,
            name="State Pension",
            benefit_multiplier=Decimal("0.01750"),
            consecutive_high_years=4,
            hire_date=date(2010, 1, 1),
            planned_retirement_date=date(2030, 6, 1),
            is_active=True,
        ))
        db.session.commit()

    @pytest.mark.parametrize(
        "opened", [date(2027, 3, 20), date(2029, 3, 20), date(2031, 3, 20)],
    )
    @pytest.mark.usefixtures("seed_periods")
    def test_the_day_the_page_is_opened_moves_nothing(self, app, seed_user, opened):
        """Three years before the date, one before it, and a year after it: one figure."""
        with app.app_context():
            self._seed(seed_user)
            pension = _picture(seed_user["user"].id, as_of=opened).pension
            benefit = pension.per_pension[0]["benefit"]
            assert benefit.high_months[0].first == date(2026, 6, 1)
            assert benefit.high_months[-1].last == date(2030, 5, 31)
            assert benefit.high_salary_average == Decimal("59974.42")
            assert benefit.years_of_service == Decimal("20.41")
            assert pension.monthly_income == Decimal("1785.11")

    @pytest.mark.parametrize("later,average", [
        # July 1: June 2030 at 69,212.00 for June 2026 at 52,000.00.
        # 2,895,984.00 / 48.
        (1, "60333.00"),
        # August 1: July 2030 as well, the first month at the 2030 raise.
        # (2,895,984.00 - 52,000.00 + 76,133.20) / 48 = 60,835.775.
        (2, "60835.78"),
    ])
    @pytest.mark.usefixtures("seed_periods")
    def test_retiring_later_moves_the_months_with_the_date(self, app, seed_user, later, average):
        """The retire-later search averages the 48 months before ITS date."""
        with app.app_context():
            self._seed(seed_user)
            stored = _picture(seed_user["user"].id, as_of=date(2027, 3, 20))
            picture = picture_at(
                stored.inputs, replace(stored.point, month_offset=later),
            )
            benefit = picture.pension.per_pension[0]["benefit"]
            assert len(benefit.high_months) == 48
            assert benefit.high_months[0].first == add_months(date(2026, 6, 1), later)
            assert benefit.high_salary_average == Decimal(average)


class TestTheTargetIsThePassPricers:
    """``/retirement``'s income target is the pass's pricer's, STUB-PRICED.

    Plan step **salary:S3-f-2a**, ruling **R-SAL21** as amended.  The verdict's
    income target scaled by a paycheck ``_compute_current_pay`` priced with a
    direct engine call and NO calibration, while the payroll feed on the same
    page priced the same payday through
    :meth:`~app.services.balance_at.BalanceContext.paychecks` with the
    profile's calibration -- measured ``$31.29`` apart on the developer's
    2026-09-10 paycheck, ``+$41,562.00`` on the required savings.  Both cases
    here go through the route's own two steps (:func:`_picture`) and assert a
    HAND-COMPUTED figure at the surface the page publishes, so neither side of
    the equality is the producer under test.

    The owner: a raise-free ``$52,000.00`` profile on a 14-day cadence, no
    deductions, and a made-up law with FICA for 2026 and no federal or state
    rules (``fica_only_law``), so every line is arithmetic::

        gross per paycheck   52,000.00 / 26            = 2,000.00
        Social Security      2,000.00 x 6.20%          =   124.00
        Medicare             2,000.00 x 1.45%          =    29.00

    With no pay stub the formulas withhold no federal or state (no rules for
    either), so net is ``2,000.00 - 153.00 = 1,847.00``.  With a switched-on
    STUB of the paycheck's pay and (no) lines printing federal ``200.00``,
    state ``100.00``, SS ``124.00`` and Medicare ``29.00``, each tax is the
    stub's: the formulas price the stub's paycheck and the current one alike
    (same gross, the SS cap far away), so their difference is ``$0.00``, and
    net is ``2,000.00 - 453.00 = 1,547.00``.

    The owner retires on 2050-01-01, and every paycheck of the raise-free
    profile's last working year nets the same, the stub reaching each -- so
    the picture states it per MONTH: ``net x 26 / 12``, rounded once.  Both
    cases are the same seed with one stub present or not, which is what shows
    the stub is the whole difference; the priced case failed on the tree
    before plan step S3-f-2a (``4001.83`` where ``3351.83`` is asserted).

    **RE-BASED by rulings R-SAL42 and R-SAL100** (plan step salary:S11-c-2c):
    until that step the priced side was an ACTIVE calibration at the same
    four dollars as effective rates (10% / 5% / 6.2% / 1.45%), which the step
    deleted with the rates path; the subject -- the verdict reads the
    pricer's priced net -- and every figure are unchanged.  *They were scaled
    from the current paycheck until step#1090 read the last working year's
    own; for a raise-free profile the two come to one figure.*
    """

    @pytest.fixture(autouse=True)
    def _fica_and_nothing_else(self, tax_law):
        """Install the law the owner above is priced on: 2026 FICA, nothing else."""
        tax_law(fica_only_law())

    @staticmethod
    def _seed_owner(seed_user, *, stubbed):
        """The owner above, with the pay stub present or not.

        The stub is dated on the pay list's first payday, the calendar's first
        saved one, so it is on or before the current paycheck whatever day
        the suite runs.
        """
        profile = make_salary_profile(
            seed_user, db.session, pay=Decimal("2000.00"),  # $52,000.00 / 26
        )
        db.session.flush()
        settings = (
            db.session.query(UserSettings)
            .filter_by(user_id=seed_user["user"].id)
            .one()
        )
        settings.planned_retirement_date = date(2050, 1, 1)
        if stubbed:
            add_test_pay_stub(
                profile, profile.pay_entries[0].payday, "2000.00",
                taxes={
                    WithholdingKindEnum.FEDERAL_INCOME: "200.00",
                    WithholdingKindEnum.STATE_INCOME: "100.00",
                    WithholdingKindEnum.SOCIAL_SECURITY: "124.00",
                    WithholdingKindEnum.MEDICARE: "29.00",
                },
            )
        db.session.commit()

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_stub_priced_net_is_what_the_verdict_reads(self, app, seed_user):
        """A pay stub reaches the income target: $1,547.00 a paycheck.

        ``1,547.00 x 26 / 12 = 3,351.8333...`` -> ``3,351.83``.  The door
        that dropped the pricer answered ``1,847.00`` here, which is
        ``4,001.83``.
        """
        with app.app_context():
            self._seed_owner(seed_user, stubbed=True)
            picture = _picture(seed_user["user"].id)
            assert picture.net.pre_retirement_net_monthly == Decimal("3351.83")

    @pytest.mark.usefixtures("seed_periods_today")
    def test_without_a_stub_the_formulas_net_is_what_it_reads(self, app, seed_user):
        """The same owner with no pay stub: $1,847.00 a paycheck.

        ``1,847.00 x 26 / 12 = 4,001.8333...`` -> ``4,001.83``.  The pair is
        the control: one stub toggled, one figure moved, by the stub's
        ``$300.00`` of federal and state and nothing else.
        """
        with app.app_context():
            self._seed_owner(seed_user, stubbed=False)
            picture = _picture(seed_user["user"].id)
            assert picture.net.pre_retirement_net_monthly == Decimal("4001.83")
