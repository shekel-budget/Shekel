"""The income the retirement gap measures against: the take-home of the last year worked.

:func:`~app.services.retirement_dashboard_service.compute_final_year_net_monthly`
(step#1090): every paycheck of the twelve months ending on the retirement date,
priced by the read pass's one pricer, over the months those paychecks stand
for.  It was one day's pay rate times TODAY's paycheck's net over gross until
then, which moved with the day the page was opened (finding#1483), and no case
here ran at a rhythm other than every two weeks (finding#1591).

**Every figure is made up and worked by hand in the case that asserts it**,
under a law with no tax (:data:`~tests._test_helpers.NO_TAX_LAW`), so a
paycheck's net is its pay less its lines.  That the target reads a paycheck's
NET, stub-priced where a stub is present, is
``test_the_income_target.py``'s.

**The biweekly calendar** pays every 14 days from Friday 2026-01-02: 2026-07-03,
2027-01-01, 2027-07-02 and 2027-12-31 are paydays.
"""

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import (
    BusinessDayShiftEnum,
    FilingStatusEnum,
    PaycheckLineKindEnum,
    RaiseTypeEnum,
)
from app.extensions import db
from app.models.salary_pay_entry import SalaryPayEntry
from app.models.salary_profile import SalaryProfile
from app.models.salary_raise import SalaryRaise
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import PayCalendar, PayCalendarError
from app.services.pay_rhythm import Era, FixedDays, Monthly, Rhythm
from app.services.retirement_dashboard_service import compute_final_year_net_monthly
from app.services.retirement_plan import load_retirement_inputs, picture_at
from app.services.salary_raises import RaiseTerms
from tests._test_helpers import (
    NO_TAX_LAW,
    make_flat_paycheck_line,
    make_line_cadence_rule,
    make_salary_profile,
    pricing_over,
    strip_owner_schedule,
)

from ._helpers import _picture, _settings, _stored_terms

#: The biweekly calendar's first payday, a Friday.
_OPENS = date(2026, 1, 2)


@dataclass(frozen=True)
class _ReadPass:
    """The two answers of a read pass the producer asks for, over a stated calendar.

    A real :class:`~app.services.pay_calendar.PayCalendar` and the real pricer
    over it; a :class:`~app.services.balance_at.BalanceContext` would derive
    both from an owner's rows, which the pure cases do not have.
    """

    stated: PayCalendar

    def calendar(self):
        """The stated calendar."""
        return self.stated

    def paychecks(self):
        """The engine's pricer over it."""
        return pricing_over(self.stated)


def _era(first_payday, cadence):
    """A rhythm of *cadence* in force from *first_payday*, paid on the day itself."""
    return Era(
        effective_from=first_payday,
        rhythm=Rhythm(cadence, BusinessDayShiftEnum.NONE),
    )


def _pass_over(eras, paydays):
    """A read pass over *paydays* and *eras*; the last era's rhythm projects past them."""
    return _ReadPass(PayCalendar.from_paydays(
        [(index + 1, payday) for index, payday in enumerate(paydays)],
        tuple(eras), user_id=1, history_opens_on=None,
    ))


def _every(days, first_payday=_OPENS):
    """A read pass over one saved payday, paid every *days* days from it."""
    return _pass_over([_era(first_payday, FixedDays(days))], [first_payday])


def _job(*entries):
    """A transient profile whose pay list is *entries*, ``(payday, amount)`` pairs.

    Its withholding certificate states the zeros a saved row's column defaults
    would, which a row that never reaches the database has not been given.
    """
    return SalaryProfile(
        user_id=1,
        name="Made-up job",
        state_code="NC",
        filing_status_id=ref_cache.filing_status_id(FilingStatusEnum.SINGLE),
        qualifying_children=0,
        other_dependents=0,
        additional_income=Decimal("0"),
        additional_deductions=Decimal("0"),
        extra_withholding=Decimal("0"),
        state_extra_withholding=Decimal("0"),
        period_end_days_before_payday=6,
        pay_entries=[
            SalaryPayEntry(payday=payday, amount=Decimal(amount))
            for payday, amount in entries
        ],
    )


def _ten_percent_from(day):
    """A one-time 10% raise from *day*."""
    return RaiseTerms(
        effective_date=day, is_recurring=False, percentage=Decimal("0.10"),
        flat_amount=None, terminal_year=None, raise_type_name="merit",
    )


class TestTheYearsPaychecks:
    """Which paychecks the last working year holds, and what a month of them is."""

    @pytest.fixture(autouse=True)
    def _no_tax(self, app, tax_law):
        """Price under a law with no tax, so a paycheck's net is its pay."""
        tax_law(NO_TAX_LAW)
        with app.app_context():
            yield

    @pytest.mark.parametrize("days, pay, monthly", [
        (7, "500.00", "2166.67"),
        (14, "2000.00", "4333.33"),
        (30, "2000.00", "2000.00"),
    ])
    def test_a_month_is_the_owners_own_rhythm(self, days, pay, monthly):
        """Weekly, every two weeks, every 30 days: each at its own paychecks a year.

        Hand-computed for a flat pay: 500.00 x 52 / 12 = 2,166.666..., 2,000.00
        x 26 / 12 = 4,333.333... and 2,000.00 x 12 / 12 = 2,000.00.  At a fixed
        26 the weekly owner's would read half of it, 1,083.33, and the 30-day
        owner's more than double, 4,333.33 (finding#1591).
        """
        assert compute_final_year_net_monthly(
            _every(days), [_job((_OPENS, pay))], _stored_terms, date(2028, 1, 1),
        ) == Decimal(monthly)

    def test_the_date_itself_is_in_and_the_same_day_a_year_before_is_out(self):
        """Paid on the 1st, retiring Saturday 2028-01-01: 2027-02-01 through 2028-01-01.

        2027-01-01 pays 2,000.00, the eleven from 2027-02-01 pay 3,000.00 and
        2028-01-01 pays 4,200.00.  11 x 3,000.00 + 4,200.00 = 37,200.00 over
        twelve months is 3,100.00.  With 2027-01-01 in, 39,200.00 / 13 =
        3,015.38; with 2028-01-01 out, 33,000.00 / 11 = 3,000.00.
        """
        first = date(2027, 1, 1)
        assert compute_final_year_net_monthly(
            _pass_over([_era(first, Monthly(1))], [first]),
            [_job(
                (first, "2000.00"),
                (date(2027, 2, 1), "3000.00"),
                (date(2028, 1, 1), "4200.00"),
            )],
            _stored_terms, date(2028, 1, 1),
        ) == Decimal("3100.00")

    def test_a_change_of_rhythm_weighs_each_side_by_the_months_it_paid(self):
        """Six months of $6,000.00 a month, then 13 paychecks of $3,000.00.

        Paid on the 1st from January to June 2026 and every 14 days from
        2026-07-02; retiring 2026-12-30, the day before the next payday.  Six
        monthly paychecks stand for 6 months and 13 biweekly ones for 13 x 12 /
        26 = 6.  36,000.00 + 39,000.00 = 75,000.00 over 12 is 6,250.00.  All 19
        at the later rhythm would be 8.77 months, and 8,552.63.
        """
        monthly_from, biweekly_from = date(2026, 1, 1), date(2026, 7, 2)
        assert compute_final_year_net_monthly(
            _pass_over(
                [_era(monthly_from, Monthly(1)), _era(biweekly_from, FixedDays(14))],
                [date(2026, month, 1) for month in range(1, 7)] + [biweekly_from],
            ),
            [_job((monthly_from, "6000.00"), (biweekly_from, "3000.00"))],
            _stored_terms, date(2026, 12, 30),
        ) == Decimal("6250.00")

    def test_a_raise_counts_from_the_paycheck_it_reaches(self):
        """10% half way through the year, and 10% after the date, which counts for nothing.

        Retiring 2027-07-01, the year's 26 paydays are 2026-07-03 through
        2027-06-18.  A raise from Monday 2026-12-14 is whole from the paycheck
        of 2027-01-01, which pays 12-13 through 12-26: 13 x 2,000.00 + 13 x
        2,200.00 = 54,600.00, over 12 months 4,550.00.  The one from
        2027-11-01 is after the last paycheck: the December 1 of the
        retirement year, which the figure was read at until step#1090, holds
        it, and would answer 2,420.00 x 26 / 12 = 5,243.33.
        """
        raises = (
            _ten_percent_from(date(2026, 12, 14)),
            _ten_percent_from(date(2027, 11, 1)),
        )
        assert compute_final_year_net_monthly(
            _every(14), [_job((_OPENS, "2000.00"))], lambda _job: raises,
            date(2027, 7, 1),
        ) == Decimal("4550.00")

    def test_a_record_that_opens_inside_the_year_is_read_over_the_months_it_holds(self):
        """Retiring 2026-07-01, half a year after the first payday: a month is a month.

        13 paydays, 2026-01-02 through 2026-06-19, stand for 13 x 12 / 26 = 6
        months: 26,000.00 / 6 = 4,333.33.  Over twelve it would be half that.
        """
        assert compute_final_year_net_monthly(
            _every(14), [_job((_OPENS, "2000.00"))], _stored_terms,
            date(2026, 7, 1),
        ) == Decimal("4333.33")

    def test_the_first_job_is_the_one_whose_pay_is_the_target(self):
        """Two active jobs: the first's 2,000.00 x 26 / 12 = 4,333.33.

        The second's $900.00 a paycheck alone would read 1,950.00, and the two
        together 6,283.33.
        """
        assert compute_final_year_net_monthly(
            _every(14),
            [_job((_OPENS, "2000.00")), _job((_OPENS, "900.00"))],
            _stored_terms, date(2027, 7, 1),
        ) == Decimal("4333.33")

    def test_it_rounds_once_and_a_half_cent_goes_up(self):
        """Eleven months of $1,000.00 and one of $1,000.06: 12,000.06 / 12 = 1,000.005.

        Half up is 1,000.01, where half to even would be 1,000.00.
        """
        first = date(2027, 1, 1)
        assert compute_final_year_net_monthly(
            _pass_over([_era(first, Monthly(1))], [first]),
            [_job((first, "1000.00"), (date(2027, 12, 1), "1000.06"))],
            _stored_terms, date(2027, 12, 31),
        ) == Decimal("1000.01")

    def test_a_date_on_or_before_the_first_payday(self):
        """On it, one paycheck: 2,000.00 x 26 / 12 = 4,333.33.  Before it, none: $0.00."""
        read_pass, job = _every(14), _job((_OPENS, "2000.00"))
        assert compute_final_year_net_monthly(
            read_pass, [job], _stored_terms, _OPENS,
        ) == Decimal("4333.33")
        assert compute_final_year_net_monthly(
            read_pass, [job], _stored_terms, _OPENS - timedelta(days=1),
        ) == Decimal("0.00")

    def test_no_date_and_no_job_answer_nothing(self):
        """There is no last working year without a date, and no pay without a job: $0.00.

        No current paycheck stands in for either (step#1090's decision): the
        page shows no target in both states, and says what is missing.
        """
        assert compute_final_year_net_monthly(
            _every(14), [_job((_OPENS, "2000.00"))], _stored_terms, None,
        ) == Decimal("0.00")
        assert compute_final_year_net_monthly(
            _every(14), [], _stored_terms, date(2027, 7, 1),
        ) == Decimal("0.00")


class TestThePictureReadsTheYear:
    """The target as a ``/retirement`` render derives it, off an owner's rows.

    The owner is paid $2,000.00 every 14 days from 2026-01-02 with ten saved
    paydays, the last on 2026-05-08, so every payday below is a projected one.
    One line, $120.00 before tax, is taken twice a month: a third paycheck of
    a month skips it.  Retiring 2027-07-01, the last working year is 26
    paychecks from 2026-07-03, and two are a month's third, 2026-07-31 and
    2027-01-29::

        26 x 2,000.00 - 24 x 120.00 = 52,000.00 - 2,880.00 = 49,120.00
        49,120.00 / 12                                     =  4,093.33
    """

    @pytest.fixture(autouse=True)
    def _no_tax(self, tax_law):
        """Price under a law with no tax, so a paycheck's net is its pay less its lines."""
        tax_law(NO_TAX_LAW)

    @staticmethod
    def _seed(seed_user):
        """The owner above; returns their profile."""
        profile = make_salary_profile(
            seed_user, db.session, pay=Decimal("2000.00"),
        )
        line = make_flat_paycheck_line(
            profile, "Health Insurance", "120.00",
            PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
        )
        make_line_cadence_rule(db.session, line, 24)
        _settings(seed_user).planned_retirement_date = date(2027, 7, 1)
        db.session.commit()
        return profile

    @pytest.mark.parametrize("opened, todays_net", [
        (date(2026, 7, 17), "1880.00"),
        (date(2026, 7, 31), "2000.00"),
        (date(2028, 3, 20), "1880.00"),
    ])
    @pytest.mark.usefixtures("seed_periods")
    def test_it_is_the_same_whatever_day_the_page_is_opened(
        self, app, seed_user, opened, todays_net,
    ):
        """$4,093.33 on a regular payday, on a third one, and once the date is past.

        finding#1483: the figure was scaled by today's paycheck's net over
        gross.  The premise is asserted: a regular paycheck nets 1,880.00 of
        2,000.00 and July's third the whole 2,000.00, which made the same
        year's figure 4,073.33 on 2026-07-17 and 4,333.33 on 2026-07-31.
        """
        with app.app_context():
            profile = self._seed(seed_user)
            user_id = seed_user["user"].id
            today = BalanceContext.build(user_id, as_of=opened)
            current = today.paychecks().for_profile(profile).at(
                today.calendar().span_containing(opened),
            )
            assert current.earnings.net_pay == Decimal(todays_net)

            picture = _picture(user_id, as_of=opened)
            assert picture.net.pre_retirement_net_monthly == Decimal("4093.33")

    @pytest.mark.usefixtures("seed_periods")
    def test_retiring_a_year_later_reads_the_year_before_that_date(self, app, seed_user):
        """The retire-later search's plan twelve months on: 27 paychecks, and a raise in them.

        2028-07-01's year is 2027-07-02 through 2028-06-30, 27 paydays, with a
        10% raise from Monday 2027-12-13, whole from the paycheck of
        2027-12-31: 13 x 2,000.00 + 14 x 2,200.00 = 56,800.00.  The line is
        taken from 24 of them (2027-07-30, 2027-12-31 and 2028-06-30 are a
        month's third): 56,800.00 - 2,880.00 = 53,920.00.  27 paychecks stand
        for 27 x 12 / 26 = 12.4615 months, so 4,326.91; over twelve it would
        read 4,493.33.  The stored plan's own year ends before the raise and
        reads what it did.
        """
        with app.app_context():
            profile = self._seed(seed_user)
            db.session.add(SalaryRaise(
                salary_profile_id=profile.id,
                raise_type_id=ref_cache.raise_type_id(RaiseTypeEnum.MERIT),
                effective_date=date(2027, 12, 13),
                percentage=Decimal("0.1000"),
                is_recurring=False,
            ))
            db.session.commit()
            db.session.refresh(profile)
            inputs = load_retirement_inputs(
                BalanceContext.build(seed_user["user"].id, as_of=date(2026, 7, 17)),
            )
            stored = picture_at(inputs, inputs.stored_plan)
            later = picture_at(inputs, replace(inputs.stored_plan, month_offset=12))
            assert stored.net.pre_retirement_net_monthly == Decimal("4093.33")
            assert later.net.pre_retirement_net_monthly == Decimal("4326.91")

    def test_an_owner_with_no_pay_schedule_is_refused(self, app, seed_user):
        """No schedule, no paydays: the load raises rather than answering $0.00.

        The refusal was the pay cadence's own read until step#1090 deleted it;
        the projection's load asks the pass for its calendar and raises it now,
        which the app's handler answers with the page that repairs it.
        """
        with app.app_context():
            strip_owner_schedule(db.session, seed_user["user"].id)
            db.session.commit()
            with pytest.raises(PayCalendarError):
                load_retirement_inputs(
                    BalanceContext.build(seed_user["user"].id),
                )
