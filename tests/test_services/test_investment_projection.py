"""
Tests for what payroll and an employer put into an investment account: the
payroll feed's own rules, and the employer rule an account states.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.services.investment_projection import (
    AccountPayrollFeed,
    employer_contribution_params,
)
from app.services.pay_calendar import PayCalendar

from tests._test_helpers import (
    eras_of,
)

def _periods(*paydays, cadence=14):
    """Return REAL :class:`DerivedPeriod`s opening on *paydays*.

    The ``FakePeriod`` these replaced carried an ``id`` this module no longer
    reads and a ``period_index`` it never read, and nothing held it to the
    shape of a period the application can actually produce -- one case built
    three periods that all opened on the same day, which
    :func:`~app.services.pay_calendar.derive_periods` refuses outright.
    """
    pairs = [(index, payday) for index, payday in enumerate(paydays, start=1)]
    return PayCalendar.from_paydays(
        pairs, eras_of(pairs, cadence), user_id=1, history_opens_on=None,
    ).saved()


def _axis(*paydays, cadence=14, projected=0):
    """Return REAL periods: the saved ones on *paydays*, then *projected* more.

    The saved half is what :func:`_periods` builds; the projected half comes
    off :meth:`~app.services.pay_calendar.PayCalendar.projection_axis`, the
    producer every projecting surface uses, so each projected period carries
    ``period_id = None`` and answers
    :attr:`~app.services.pay_calendar.DerivedPeriod.is_projected` ``True``
    the way production's do.
    """
    pairs = [(index, payday) for index, payday in enumerate(paydays, start=1)]
    calendar = PayCalendar.from_paydays(
        pairs, eras_of(pairs, cadence), user_id=1, history_opens_on=None,
    )
    last = calendar.horizon() + timedelta(days=cadence * projected)
    window = calendar.projection_axis(calendar.opening_bound(), last)
    assert sum(1 for period in window if period.is_projected) == projected
    return window


def _feed(periods=(), *, employee=None, gross=None):
    """Build an :class:`AccountPayrollFeed` answering over *periods*' paydays.

    **The input type since plan step salary:R14-b** (ruling **R-SAL2**), in
    place of the ``FakeDeduction`` this file built for every case.  That fake
    carried ``(amount, calc_method_id, annual_salary, periods_per_year,
    annual_cap)`` -- the five fields ``adapt_deductions`` flattened a real
    deduction into -- and every case then asserted what THIS module derived
    from them.  It derives nothing now: the paycheck engine prices a
    deduction when it prices the paycheck, and the feed asks the engine's
    pricer per period through a resolver the loader built (plan step
    **salary:S3-e-2**, ruling **R-SAL15**).  So each resolver here is a
    TABLE keyed by the period's ``start_date`` -- the same figures the real
    one would read off the engine, without the engine -- and a figure given
    as a scalar answers every payday of *periods*.  The loader's real
    resolvers are graded against real rows in
    ``test_projection_inputs/test_the_payroll_feeds.py``.

    Args:
        periods: The periods whose paydays the tables cover.
        employee: What payroll puts in per payday -- one figure for every
            payday, or a ``{payday: amount}`` map.  ``None`` means NO
            employee resolver, which is what
            :attr:`AccountPayrollFeed.is_payroll_linked` reads ``False``
            for; a table of zeros is a LINKED deduction pricing ``$0.00``.
        gross: The funding profile's gross per payday, same two forms.
            ``None`` means no funding profile is known, which is what
            :attr:`AccountPayrollFeed.funds_employer` reports ``False`` for.

    Returns:
        The :class:`AccountPayrollFeed`.
    """
    paydays = [period.start_date for period in periods]

    def _resolver(value):
        if value is None:
            return None
        if isinstance(value, dict):
            table = {day: Decimal(str(amount)) for day, amount in value.items()}
        else:
            table = {day: Decimal(str(value)) for day in paydays}
        return lambda period: table[period.start_date]

    return AccountPayrollFeed(employee=_resolver(employee), gross=_resolver(gross))

def _emp_type_id(member):
    """Resolve an EmployerContributionTypeEnum member to its ref-table id (#38)."""
    return ref_cache.employer_contribution_type_id(member)


@dataclass
class FakeInvestmentParams:
    """The employer columns of an ``InvestmentParams`` row."""

    employer_contribution_type_id: int
    employer_flat_percentage: Decimal = Decimal("0")
    employer_match_percentage: Decimal = Decimal("0")
    employer_match_cap_percentage: Decimal = Decimal("0")


class TestAccountPayrollFeed:
    """The feed's own rules: two resolvers, and the two presence facts they carry.

    Plan steps **salary:R14-b** and **S3-e-2**.  What each figure IS -- the
    raise, the inflation escalation, the cadence, the calendar-year cap -- is
    the paycheck engine's, graded in the ``test_paycheck_calculator/`` package; the
    resolvers the loader builds over the engine's pricer are graded in
    ``test_projection_inputs/test_the_payroll_feeds.py`` against real rows, including the one thing
    this step exists for, a period PAST the saved schedule priced rather
    than held.  What is left for the value itself is small and stated here:
    it hands a resolver the PERIOD, and it derives both presence facts from
    the resolvers' presence.
    """

    def test_each_period_answers_with_its_OWN_figure(self):
        """The feed is a SERIES, which is finding D45's whole remedy.

        The feed it replaced was one scalar for every period, so an owner with
        a raise had every projected paycheck priced at one paycheck's answer.
        The figures here are the developer's own measured pair (ledger row
        **D45**): a gross of ``$3,525.96`` before the 2026-07 raise and
        ``$3,631.74`` after it.
        """
        periods = _periods(date(2026, 6, 4), date(2026, 7, 2))
        feed = _feed(periods, gross={
            periods[0].start_date: Decimal("3525.96"),
            periods[1].start_date: Decimal("3631.74"),
        })
        assert feed.gross_at(periods[0]) == Decimal("3525.96")
        assert feed.gross_at(periods[1]) == Decimal("3631.74")

    def test_a_resolver_is_handed_the_PERIOD_itself(self):
        """Both accessors pass the period through, not its payday (R-SAL19).

        The engine prices a :class:`~app.services.pay_calendar.DerivedPeriod`
        and reads its ``period_id`` as well as its ``start_date``, so a feed
        that peeled the date off and re-derived the period inside would be a
        round trip plus a fence.  The resolvers receive the very object the
        caller held; a projected one arrives with ``is_projected`` intact.
        """
        seen = []
        saved, projected = _axis(date(2026, 1, 2), projected=1)
        feed = AccountPayrollFeed(
            employee=lambda period: seen.append(period) or Decimal("1"),
            gross=lambda period: seen.append(period) or Decimal("2"),
        )
        assert feed.employee_at(saved) == Decimal("1")
        assert feed.gross_at(projected) == Decimal("2")
        assert seen[0] is saved
        assert seen[1] is projected
        assert seen[1].is_projected is True

    def test_presence_is_the_resolvers_presence(self):
        """Linked and funded are DERIVED, one home each, never carried.

        Plan step salary:S3-e-1 made ``is_payroll_linked`` a required carried
        field because two dictionaries could disagree with it; S3-e-2 makes
        it the employee resolver's presence, and ``funds_employer`` the gross
        resolver's, so no constructor can hand the value a wrong answer.
        A linked deduction pricing ``$0.00`` is a resolver that answers zero,
        which is a different value from no resolver at all.
        """
        periods = _periods(date(2026, 1, 2))
        both = _feed(periods, employee=Decimal("0"), gross=Decimal("3846.15"))
        assert both.is_payroll_linked is True
        assert both.funds_employer is True
        employee_only = _feed(periods, employee=Decimal("500"))
        assert employee_only.is_payroll_linked is True
        assert employee_only.funds_employer is False
        employer_only = _feed(periods, gross=Decimal("3846.15"))
        assert employer_only.is_payroll_linked is False
        assert employer_only.funds_employer is True

    def test_no_funding_profile_refuses_a_gross_rather_than_answering_zero(self):
        """An unknown funding job answers ``None``, so no caller can spend it.

        The developer's 2026-09-04 ruling: an employer contribution whose
        funding job is unrecorded models NO money.  ``None`` rather than
        ``$0.00`` because a zero is a basis a percentage can be taken of, and
        the point is that there is no basis.
        """
        periods = _periods(date(2026, 1, 2))
        feed = _feed(periods, employee=Decimal("500"))
        assert feed.funds_employer is False
        assert feed.gross_at(periods[0]) is None

    def test_an_unlinked_account_answers_zero_without_a_resolver(self):
        """No employee resolver prices ``$0.00``; it does not raise or hold."""
        periods = _periods(date(2026, 1, 2))
        feed = _feed(periods, gross=Decimal("3846.15"))
        assert feed.employee_at(periods[0]) == Decimal("0")

    def test_absent_models_neither_half(self):
        """The explicit token for an account no payroll funds."""
        period = _periods(date(2026, 1, 2))[0]
        feed = AccountPayrollFeed.absent()
        assert feed.is_payroll_linked is False
        assert feed.funds_employer is False
        assert feed.employee_at(period) == Decimal("0")
        assert feed.gross_at(period) is None
        assert feed == AccountPayrollFeed(employee=None, gross=None)


class TestEmployerContributionParams:
    """The employer rule an account states, in the one shape the formula takes."""

    def test_employer_flat_percentage(self):
        """Employer flat_percentage populates employer_params with correct values.

        **The dict carries no gross** (plan step salary:R14-b): one figure
        sizing every period's employer contribution is what froze a 5% match at
        today's paycheck for the life of a projection.  The period's own comes
        off the feed, which :class:`TestAccountPayrollFeed` grades.
        """
        result = employer_contribution_params(FakeInvestmentParams(
            employer_contribution_type_id=_emp_type_id(
                EmployerContributionTypeEnum.FLAT_PERCENTAGE,
            ),
            employer_flat_percentage=Decimal("0.05"),
        ))
        assert result is not None
        assert result["type_id"] == _emp_type_id(
            EmployerContributionTypeEnum.FLAT_PERCENTAGE,
        )
        assert result["flat_percentage"] == Decimal("0.05")
        assert "gross_biweekly" not in result

    def test_employer_match(self):
        """Employer match type populates match_percentage and cap fields."""
        result = employer_contribution_params(FakeInvestmentParams(
            employer_contribution_type_id=_emp_type_id(
                EmployerContributionTypeEnum.MATCH,
            ),
            employer_match_percentage=Decimal("1.0"),
            employer_match_cap_percentage=Decimal("0.06"),
        ))
        assert result is not None
        assert result["type_id"] == _emp_type_id(
            EmployerContributionTypeEnum.MATCH,
        )
        assert result["match_percentage"] == Decimal("1.0")
        assert result["match_cap_percentage"] == Decimal("0.06")

    def test_no_employer_when_type_none(self):
        """Employer type 'none' produces employer_params=None."""
        assert employer_contribution_params(FakeInvestmentParams(
            employer_contribution_type_id=_emp_type_id(
                EmployerContributionTypeEnum.NONE,
            ),
        )) is None
