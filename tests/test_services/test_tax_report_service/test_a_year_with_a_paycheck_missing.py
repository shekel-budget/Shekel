"""A tax year is whole or it is not answered (step#7663, ruling#7705).

The records may open inside a year, and the paychecks before them are on a pay
stub's year-to-date column or nowhere.  Where nothing says what they were, the
report is an ``UncoveredTaxYear``: which stub would say, and no refund.

**The owner** is :func:`._helpers.an_owner_with_two_deductions`: ``$5,000.00``
every 14 days, the records opening on 2026-03-13, the sixth of 2026's 26
paydays, with a ``$200.00`` 401k and a ``$100.00`` Health premium on each.  The
payday just before the records is 2026-02-27.  Every figure is made up.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.pay_history_write import set_history_opening
from app.services.tax_report_service import TaxReport
from app.services.uncovered_tax_year import (
    PrintedYearToDate,
    UncoveredJob,
    UncoveredTaxYear,
)
from tests._tax_reports import report_on
from tests._test_helpers import make_tax_profile

from ._helpers import a_stub_of_the_year, an_owner_with_two_deductions

_RECORDS_OPEN = date(2026, 3, 13)


def _report(seed_user, year=2026):
    """The *year* Taxes tab, read on 2026-07-01."""
    return report_on(seed_user["user"].id, year, date(2026, 7, 1))


def _uncovered(profile, stub=None, figures=None):
    """The answer for a year of *profile* alone, short, whose latest stub is *stub*."""
    return UncoveredTaxYear(records_start=_RECORDS_OPEN, jobs=(UncoveredJob(
        job=profile.name, profile_id=profile.id, is_short=True, stub=stub, figures=figures,
    ),))


class TestWhatTheTabAsksFor:
    """The latest stub of the year used for pricing, and what it lacks."""

    def test_no_stub_of_the_year_asks_for_one(self, seed_user):
        """Nothing says what the five paychecks before the records were."""
        profile, _ = an_owner_with_two_deductions(seed_user)
        report = _report(seed_user)

        assert report == _uncovered(profile)
        assert report.jobs[0].stub_lacks_figures is False

    def test_a_stub_without_its_deductions_is_asked_for_them(self, seed_user):
        """It gives the gross and the four taxes for the year so far, and not the deductions."""
        profile, lines = an_owner_with_two_deductions(seed_user)
        stub = a_stub_of_the_year(profile, lines, date(2026, 6, 19), ("65000.00",))
        report = _report(seed_user)

        assert report == _uncovered(profile, stub, PrintedYearToDate(
            wages=Decimal("65000.00"), pre_tax=None, federal=Decimal("6900.00"),
            state=Decimal("2340.00"), social_security=Decimal("3952.50"),
            medicare=Decimal("924.38"),
        ))
        assert report.jobs[0].stub_lacks_figures is True

    def test_a_stub_without_any_year_to_date_is_asked_for_all_of_it(self, seed_user):
        """The latest stub is asked for, though an earlier one gives its gross and taxes."""
        profile, lines = an_owner_with_two_deductions(seed_user)
        a_stub_of_the_year(profile, lines, date(2026, 5, 22), ("55000.00",))
        stub = a_stub_of_the_year(profile, lines, date(2026, 6, 19), ())
        report = _report(seed_user)

        assert report == _uncovered(profile, stub)
        assert report.jobs[0].stub_lacks_figures is True

    def test_a_stub_switched_off_is_not_asked_for(self, seed_user):
        """A stub not used for pricing starts no year, so filling it in would answer nothing."""
        profile, lines = an_owner_with_two_deductions(seed_user)
        stub = a_stub_of_the_year(profile, lines, date(2026, 6, 19), ("65000.00",))
        stub.use_for_pricing = False
        db.session.commit()

        assert _report(seed_user) == _uncovered(profile)


class TestWhenAYearIsWhole:
    """What accounts for the paychecks before the records, and what does not."""

    def test_the_year_after_the_records_open_needs_no_stub(self, seed_user):
        """2027's paychecks are all to come, 2027-01-01 to 2027-12-31.

        2026-12-18 is the last of 2026, so 2027 holds 27: 364 days hold 26
        steps of 14.  27 x 5,000.00 = 135,000.00.
        """
        an_owner_with_two_deductions(seed_user)
        report = _report(seed_user, 2027)

        assert isinstance(report, TaxReport)
        assert report.withholding.total.wages == Decimal("135000.00")

    def test_records_that_open_on_the_years_first_payday_need_no_stub(self, seed_user):
        """The payday before 2026-01-02 is 2025-12-19, last year's."""
        an_owner_with_two_deductions(seed_user, opens=date(2026, 1, 2))
        report = _report(seed_user)

        assert isinstance(report, TaxReport)
        assert report.withholding.total.wages == Decimal("130000.00")

    def test_a_paycheck_of_new_years_day_is_the_years(self, seed_user):
        """The payday before 2026-01-15 is 2026-01-01, so 2026 may lack that one."""
        an_owner_with_two_deductions(seed_user, opens=date(2026, 1, 15))

        assert isinstance(_report(seed_user), UncoveredTaxYear)

    @pytest.mark.parametrize("paid_since, whole", [
        # The day after the last payday before the records, and that payday.
        (date(2026, 2, 28), True),
        (date(2026, 2, 27), False),
    ])
    def test_a_stated_start_of_pay_decides(self, seed_user, paid_since, whole):
        """An owner whose paychecks began with the records was paid 21 times in 2026.

        21 x 5,000.00 = 105,000.00.  One paid since a day earlier has a
        paycheck of 02-27 the records lack, which is on a stub or nowhere.
        """
        profile, _ = an_owner_with_two_deductions(seed_user)
        set_history_opening(seed_user["user"].id, paid_since)
        db.session.commit()
        report = _report(seed_user)

        if whole:
            assert report.withholding.total.wages == Decimal("105000.00")
        else:
            assert report == _uncovered(profile)

    def test_an_earlier_stub_with_all_its_figures_starts_the_year(self, seed_user):
        """The later stub lacks its deductions, so the year is measured to the earlier one."""
        profile, lines = an_owner_with_two_deductions(seed_user)
        a_stub_of_the_year(
            profile, lines, date(2026, 5, 22), ("55000.00", "2200.00", "1100.00"),
        )
        a_stub_of_the_year(profile, lines, date(2026, 6, 19), ("65000.00",))
        report = _report(seed_user)

        assert isinstance(report, TaxReport)
        assert report.withholding.measured_through == date(2026, 5, 22)

    @pytest.mark.parametrize("stub_day, whole", [
        (date(2026, 2, 27), True),
        (date(2026, 2, 13), False),
    ])
    def test_a_stub_from_before_the_records_must_reach_them(self, seed_user, stub_day, whole):
        """A stub keeps its date when the owner's first paydays are later removed.

        One of 02-27 counts every paycheck before the records.  One of 02-13
        leaves the paycheck of 02-27 on neither side, and lacks no figure, so
        a later stub is what the tab asks for.
        """
        profile, lines = an_owner_with_two_deductions(seed_user)
        stub = a_stub_of_the_year(
            profile, lines, stub_day, ("20000.00", "800.00", "400.00"),
        )
        report = _report(seed_user)

        if whole:
            assert report.withholding.measured_through == stub_day
        else:
            assert isinstance(report, UncoveredTaxYear)
            assert (report.jobs[0].is_short, report.jobs[0].stub) == (True, stub)
            assert report.jobs[0].stub_lacks_figures is False


def test_one_short_job_leaves_the_filers_year_unanswered(seed_user):
    """Two jobs make one return: with one job's stub filled in, the other's is asked for.

    The first job's figures are those of the stub its year is measured from,
    06-19, and not of its latest, 07-03, which lacks its deductions.
    """
    profile, lines = an_owner_with_two_deductions(seed_user)
    a_stub_of_the_year(profile, lines, date(2026, 7, 3), ("70000.00",))
    make_tax_profile(
        seed_user, name="Second Job", pay="1000.00", sort_order=1, first_payday=_RECORDS_OPEN,
    )
    stub = a_stub_of_the_year(
        profile, lines, date(2026, 6, 19), ("65000.00", "2400.00", "1250.00"),
    )
    report = _report(seed_user)

    assert isinstance(report, UncoveredTaxYear)
    first, second = report.jobs
    assert (first.is_short, first.stub, first.figures.pre_tax) == (
        False, stub, Decimal("3650.00"),
    )
    assert (second.job, second.is_short, second.stub) == ("Second Job", True, None)
