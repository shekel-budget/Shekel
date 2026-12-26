"""
Shekel Budget App -- a start that is the very day the first one is due

What an owner types as next due, marked :class:`~app.services.recurrence.DueOn`
(**ruling#6630**, step#5216's task#6624): of a repeat by paycheck the first is due on that day
and the rest on their paydays, where a bare date names the paycheck it falls in
(:mod:`tests.test_services.test_recurrence_resolution`, whose schedule this is).

Paydays are every 14 days from 2026-03-26.  2026-05-14 is in the paycheck of 2026-05-07, the
fourth, which pays the first of them on 05-14.
"""

from datetime import date

import pytest

from app.services.recurrence import DueOn, occurrence_placements, resolve
from tests.oracles.recurrence_baseline import EVERY_N_PERIODS, EVERY_PERIOD, MONTHLY
from tests.test_services.test_recurrence_resolution import (
    build_calendar,
    payday,
    spec_for,
)

pytestmark = pytest.mark.usefixtures("app")


def _walked(cadence, starts_on, **overrides):
    """What *cadence* names from *starts_on* through 2026-07-31."""
    calendar = build_calendar()
    resolved = resolve(spec_for(cadence, starts_on, **overrides), calendar)
    return resolved, [
        placement.occurrence for placement in occurrence_placements(resolved, calendar)
        if placement.occurrence <= date(2026, 7, 31)
    ]


def test_only_the_first_is_due_on_it():
    """05-14, then every payday after its paycheck's: 05-21, 06-04 and so on."""
    resolved, days = _walked(EVERY_PERIOD, DueOn(date(2026, 5, 14)))

    assert resolved.newest.starts_on == date(2026, 5, 14)
    assert days == [
        date(2026, 5, 14), date(2026, 5, 21), date(2026, 6, 4), date(2026, 6, 18),
        date(2026, 7, 2), date(2026, 7, 16), date(2026, 7, 30),
    ]


def test_the_others_are_counted_from_its_paycheck():
    """Every 3 from index 3 are 6 and 9: 06-18 and 07-30."""
    _resolved, days = _walked(
        EVERY_N_PERIODS, DueOn(date(2026, 5, 14)), interval_n=3,
    )

    assert days == [date(2026, 5, 14), date(2026, 6, 18), date(2026, 7, 30)]


def test_a_monthly_limit_counts_its_payday():
    """At most 1 a month from 04-01, in March's one paycheck (03-26): April has its own.

    Counted on the day it is due it would be April's one, and 04-09 would be skipped.
    """
    _resolved, days = _walked(
        EVERY_PERIOD, DueOn(date(2026, 4, 1)), max_per_month=1,
    )

    assert days == [
        date(2026, 4, 1), date(2026, 4, 9), date(2026, 5, 7), date(2026, 6, 4),
        date(2026, 7, 2),
    ]


def test_before_the_first_paycheck_it_is_that_paychecks_payday():
    """No paycheck could pay one due 2026-01-01."""
    resolved, days = _walked(EVERY_PERIOD, DueOn(date(2026, 1, 1)))

    assert (resolved.newest.starts_on, days[0]) == (payday(0), payday(0))


def test_every_other_cadence_means_its_date_already():
    """So the two spellings are one spec, and neither differs in what it stores."""
    day = date(2026, 5, 14)

    assert spec_for(MONTHLY, DueOn(day)) == spec_for(MONTHLY, day)
    assert spec_for(EVERY_PERIOD, DueOn(day)) != spec_for(EVERY_PERIOD, day)
    assert spec_for(EVERY_PERIOD, DueOn(day)).stated_day == day
