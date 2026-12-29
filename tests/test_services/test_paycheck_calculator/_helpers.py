"""The helpers and constants two or more of this package's parts read: the module-level helpers of
``tests/test_services/test_paycheck_calculator.py``, moved verbatim by ``tools/split``.
"""

from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import (
    BusinessDayShiftEnum,
    PaycheckLineKindEnum,
    PeriodPlacementEnum,
    RecurrenceUnitEnum,
)
from app.services.pay_calendar import DerivedPeriod, PayCalendar
from app.services.pay_rhythm import Era, FixedDays, Rhythm
from app.services.payroll_basis import PayrollBasis
from tests._test_helpers import payroll_basis
from tests.test_services._paycheck_stand_ins import (
    _STAND_IN_OWNER,
    FakePayEntry,
    FakeProfile,
    FakeRule,
)


#: The cent quantum these cases round their hand-computed expectations to.
#:
#: Defined HERE rather than imported from the engine since plan step
#: **balance:X-aw**, which deleted the module constant with the residue
#: distribution that was its only production reader.  A constant kept alive in
#: ``app/`` for tests alone is the speculative shape ``CLAUDE.md`` rule 13
#: forbids, and an expectation spelled independently of the code it grades is
#: the point of a test.
TWO_PLACES = Decimal("0.01")


def _timing_id(name):
    """Resolve a payroll line kind name (e.g. 'pre_tax_deduction') to its integer ID."""
    _map = {e.value: e for e in PaycheckLineKindEnum}
    return ref_cache.paycheck_line_kind_id(_map[name])


# ── Fake Objects ─────────────────────────────────────────────────


def _period(start_date, period_id=1):
    """A REAL :class:`DerivedPeriod` for the engine under test.

    It was a ``FakePeriod`` stand-in carrying ``start_date`` and ``id`` until
    pay-calendar plan step C2-f2d-3 moved this engine onto the derived
    calendar.  Building the production value rather than a duck type is what
    makes these cases grade the attributes the engine actually reads: a
    stand-in with the old ``id`` spelling would have kept passing while every
    production caller broke.

    ``end_date`` and ``period_index`` are filled to be internally consistent
    with a biweekly rhythm; the engine reads neither (AST-censused before the
    move -- ``start_date`` and the id are its whole period surface), so they
    are here because the frozen value requires them, not because anything
    under test consults them.
    """
    return DerivedPeriod(
        period_id=period_id,
        period_index=period_id - 1,
        start_date=start_date,
        end_date=start_date + timedelta(days=13),
        end_is_projected=False,
    )


def twenty_four_rule(starts_on, **kwargs):
    """The rule migration 542c61e48ee8 writes for a 24-per-year line."""
    return FakeRule(
        unit=RecurrenceUnitEnum.PERIOD,
        placement=PeriodPlacementEnum.CONTAINING_DATE,
        starts_on=starts_on, max_per_month=2, **kwargs,
    )


def twelve_rule(starts_on, **kwargs):
    """The rule migration 542c61e48ee8 writes for a 12-per-year line."""
    return FakeRule(
        unit=RecurrenceUnitEnum.MONTH,
        placement=PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
        starts_on=starts_on, **kwargs,
    )


#: The schedule the raise walks below are priced on (plan step
#: salary:X-av-3a): biweekly from 2025-12-19, the payday before the
#: ``biweekly_periods`` fixture's first.  A pay entry REPLACES every raise
#: landing on or before its payday (ruling **R-SAL59**), so the entries here
#: are dated on it -- before every raise these cases state, the earliest of
#: which lands on 2026-01-01 -- which is the developer's rule-5 ruling "Keep
#: each raise working".
_WALK_OPENS = date(2025, 12, 19)


def _walked_pay(profile, payday):
    """What *profile*'s pay list pays on *payday*, on the schedule from :data:`_WALK_OPENS`.

    The raise walk these cases grade was ``apply_raises`` over a YEARLY salary
    until plan step salary:X-av-3a deleted it; it is
    :meth:`~app.services.payroll_basis.PayrollBasis.base_pay_on` now, over
    what ONE paycheck pays, each raise step rounded to the cent (ruling
    **R-SAL60**) and a flat raise's yearly dollars spread over the paychecks a
    year where it lands (ruling **R-SAL65**).
    """
    basis = payroll_basis(profile, [_period(start_date=_WALK_OPENS)])
    return basis.base_pay_on(payday).per_paycheck


#: The first payday of the made-up job the pay-level cases price (step#3129): a
#: Friday, two weeks after which every later payday of it falls.
JOB_OPENS = date(2026, 1, 2)


def fixed_days_era(day, cadence_days):
    """A fixed-days era from *day*, its paydays never moved off a closed day."""
    return Era(
        effective_from=day,
        rhythm=Rhythm(FixedDays(cadence_days), BusinessDayShiftEnum.NONE),
    )


def job_calendar(paydays=(JOB_OPENS,), eras=(fixed_days_era(JOB_OPENS, 14),)):
    """A calendar recording *paydays* and projected past them on *eras*.

    One recorded payday by default, so every later paycheck a case prices is
    projected, as most of a year of them is on the owner's own calendar.
    """
    return PayCalendar.from_paydays(
        [(index + 1, payday) for index, payday in enumerate(paydays)],
        eras, user_id=_STAND_IN_OWNER, history_opens_on=None,
    )


def job_basis(*, lines=(), raises=(), entries=(), pay="2000.00", calendar=None):
    """The made-up job's contract: *pay* a paycheck from *calendar*'s first payday.

    *entries* are ``(payday, amount)`` pairs recorded after that first one, and
    *calendar* defaults to :func:`job_calendar`'s own.  The job was added on
    2026-01-01, which is where a line's inflation counts from.
    """
    calendar = calendar or job_calendar()
    profile = FakeProfile(
        pay=pay, pay_from=calendar.opening_bound(), raises=list(raises), lines=list(lines),
        created_at=date(2026, 1, 1),
    )
    profile.pay_entries += [FakePayEntry(day, Decimal(amount)) for day, amount in entries]
    return PayrollBasis(profile, calendar)
