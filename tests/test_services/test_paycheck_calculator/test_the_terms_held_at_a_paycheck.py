"""A pay contract held at one paycheck's terms, so later paychecks are priced as it is.

:meth:`~app.services.payroll_basis.PayrollBasis.hold_terms_on` (step#3129, ruling#7125): what the
job pays now, carried forward.  Each term it holds has a case here that the same contract unheld
answers differently, asserted beside it, and so does each thing it must leave alone.

**The job**: $2,000.00 every 14 days from Friday 2026-01-02, its pay periods ending six days before
payday.  Paydays used below: 2026-07-17 and 07-31, 2026-11-20, 12-04 and 12-18, 2027-01-01 (a
Friday), 01-15, 01-29, 02-12 and 02-26.  A third paycheck of a month falls on 2026-07-31 and
2027-01-29.  Every figure is made up and no date is read from a clock.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.enums import BusinessDayShiftEnum
from app.services.pay_calendar import PayCalendar, rhythm_held_at
from app.services.pay_rhythm import Era, FixedDays, Rhythm
from app.services.paycheck_calculator import calculate_paycheck, line_per_paycheck
from app.services.payroll_basis import PayrollBasis
from tests._tax_configs import hand_built_law, payroll_on

from ._helpers import FakeDeduction, FakePayEntry, FakeProfile, FakeRaise, twenty_four_rule

#: The job's first payday.
_OPENS = date(2026, 1, 2)


def _era(day, cadence_days):
    """A fixed-days era from *day*, its paydays never moved off a closed day."""
    return Era(
        effective_from=day,
        rhythm=Rhythm(FixedDays(cadence_days), BusinessDayShiftEnum.NONE),
    )


def _calendar(paydays=(_OPENS,), eras=(_era(_OPENS, 14),)):
    """A calendar recording *paydays*, projected past them on *eras*."""
    return PayCalendar.from_paydays(
        [(index + 1, payday) for index, payday in enumerate(paydays)],
        eras, user_id=1, history_opens_on=None,
    )


def _basis(*, lines=(), raises=(), entries=(), calendar=None):
    """The job's contract, with *entries* ``(payday, amount)`` recorded after its first."""
    profile = FakeProfile(
        pay="2000.00", raises=list(raises), lines=list(lines), created_at=date(2026, 1, 1),
    )
    profile.pay_entries += [FakePayEntry(day, Decimal(amount)) for day, amount in entries]
    return PayrollBasis(profile, calendar or _calendar())


def _base(basis, payday):
    """What *payday*'s paycheck pays before any line."""
    return basis.base_pay_on(payday).per_paycheck


def _taken(basis, payday):
    """The amount of each line taken on *payday*'s paycheck, priced on no tax law."""
    untaxed = hand_built_law(
        payday.year, bracket_set=None, state_config=None, fica_config=None,
    )
    paycheck = calculate_paycheck(
        payroll_on(basis, {payday.year: untaxed}), basis.calendar.span_containing(payday),
    )
    return [line.amount for line in paycheck.earnings.lines]


class TestThePayIsHeld:
    """Later paychecks pay the rate on the held paycheck's last paid day."""

    def test_a_raise_the_held_paycheck_has_not_reached_is_left_out(self):
        """5% from Monday 2027-01-11, held at 01-15, whose last paid day is 01-09.

        Unheld, 01-29 pays 2,000.00 x 1.05 = $2,100.00: it pays 01-10..01-23.
        """
        basis = _basis(raises=[FakeRaise("0.05", effective_date=date(2027, 1, 11))])
        held = basis.hold_terms_on(date(2027, 1, 15))
        assert _base(basis, date(2027, 1, 29)) == Decimal("2100.00")
        assert _base(held, date(2027, 1, 29)) == Decimal("2000.00")
        assert _base(held, date(2028, 6, 30)) == Decimal("2000.00")

    def test_a_raise_inside_the_held_paycheck_is_held_whole_not_blended(self):
        """5% from Wednesday 2027-01-20, held at 01-29, which pays 01-10..01-23.

        01-29 pays seven weekdays at $2,000.00 and three at $2,100.00:
        1,400.00 + 630.00 = $2,030.00, held or not.  Every later one pays the
        rate, $2,100.00, and never the blend.
        """
        basis = _basis(raises=[FakeRaise("0.05", effective_date=date(2027, 1, 20))])
        held = basis.hold_terms_on(date(2027, 1, 29))
        assert _base(held, date(2027, 1, 29)) == Decimal("2030.00")
        assert _base(held, date(2027, 2, 12)) == Decimal("2100.00")
        assert _base(held, date(2028, 1, 14)) == Decimal("2100.00")

    def test_a_raise_every_year_is_not_raised_again(self):
        """3% each March 1, held at 2026-12-18: $2,060.00 for good.

        Unheld, a March 2027 raise makes 2027-06-04 pay
        2,060.00 x 1.03 = $2,121.80.
        """
        basis = _basis(raises=[
            FakeRaise("0.03", effective_date=date(2026, 3, 1), is_recurring=True),
        ])
        held = basis.hold_terms_on(date(2026, 12, 18))
        assert _base(basis, date(2027, 6, 4)) == Decimal("2121.80")
        assert _base(held, date(2027, 6, 4)) == Decimal("2060.00")

    def test_pay_recorded_from_a_later_payday_is_left_out_until_it_is_paid(self):
        """$2,300.00 recorded from 2027-01-29: out when held at 01-15, in when held at 01-29."""
        basis = _basis(entries=[(date(2027, 1, 29), "2300.00")])
        assert _base(
            basis.hold_terms_on(date(2027, 1, 15)), date(2027, 6, 4),
        ) == Decimal("2000.00")
        assert _base(
            basis.hold_terms_on(date(2027, 1, 29)), date(2027, 6, 4),
        ) == Decimal("2300.00")

    def test_the_paychecks_before_it_are_unchanged(self):
        """The pay before a raise is still the pay before it: a pay stub's own day reads it.

        5% from Monday 2026-07-06.  Held at 2026-12-18 ($2,100.00), the
        paycheck of 2026-06-19 still pays $2,000.00.
        """
        basis = _basis(raises=[FakeRaise("0.05", effective_date=date(2026, 7, 6))])
        held = basis.hold_terms_on(date(2026, 12, 18))
        assert _base(held, date(2026, 6, 19)) == Decimal("2000.00")
        assert _base(held, date(2027, 6, 4)) == Decimal("2100.00")


class TestTheRhythmIsHeld:
    """A change of rhythm recorded to start later is not in the held calendar."""

    #: Every 14 days, then every 7 from Friday 2026-09-11, itself one of the
    #: 14-day grid's days (2026-01-02 + 18 x 14).
    _TWO = (_era(_OPENS, 14), _era(date(2026, 9, 11), 7))

    def test_the_later_rhythm_counts_from_its_first_paycheck(self):
        """Held at 2026-08-28 it pays 26 a year; at 09-11, the weekly rhythm's first, 52."""
        calendar = _calendar(eras=self._TWO)
        assert calendar.cadence.periods_per_year == Decimal("52")
        before = rhythm_held_at(calendar, date(2026, 8, 28))
        assert before.cadence.periods_per_year == Decimal("26")
        assert before.span_containing(date(2026, 9, 18)).start_date == date(2026, 9, 11)
        assert before.span_containing(date(2026, 9, 25)).start_date == date(2026, 9, 25)
        weekly = rhythm_held_at(calendar, date(2026, 9, 11))
        assert weekly.cadence.periods_per_year == Decimal("52")
        assert weekly.span_containing(date(2026, 9, 18)).start_date == date(2026, 9, 18)

    def test_the_later_rhythm_carries_no_pay_across(self):
        """$2,000.00 every two weeks stays that when held, and is $1,000.00 a week when not.

        Unheld, a weekly paycheck pays the yearly 52,000.00 / 52.
        """
        basis = _basis(calendar=_calendar(eras=self._TWO))
        held = basis.hold_terms_on(date(2026, 8, 28))
        assert _base(basis, date(2026, 9, 18)) == Decimal("1000.00")
        assert _base(held, date(2026, 9, 25)) == Decimal("2000.00")

    def test_a_paycheck_paid_early_belongs_to_the_rhythm_it_starts(self):
        """Weekly from Monday 2026-02-02, whose first paycheck was recorded a day early, 02-01.

        The record 02-01 stands for the weekly rhythm's first payday, so held
        there the calendar is weekly, though 02-01 is before the day that
        rhythm starts.
        """
        calendar = _calendar(
            paydays=(_OPENS, date(2026, 1, 16), date(2026, 2, 1)),
            eras=(_era(_OPENS, 14), _era(date(2026, 2, 2), 7)),
        )
        held = rhythm_held_at(calendar, date(2026, 2, 1))
        assert held.cadence.periods_per_year == Decimal("52")

    def test_a_payday_recorded_after_it_is_left_out(self):
        """A paycheck recorded a day late after the held one is projected on its own day.

        Paydays 2026-01-02, 01-16 and 01-31 (01-30 paid a day late).  Held at
        01-16, the next paycheck is 01-30's.
        """
        calendar = _calendar(paydays=(_OPENS, date(2026, 1, 16), date(2026, 1, 31)))
        held = rhythm_held_at(calendar, date(2026, 1, 16))
        assert [period.start_date for period in held.periods] == [_OPENS, date(2026, 1, 16)]
        assert held.span_containing(date(2026, 1, 30)).start_date == date(2026, 1, 30)


class TestTheLinesInForceAreHeld:
    """A line counts from the first paycheck that takes it until the last one."""

    def test_a_line_no_paycheck_has_taken_yet_is_left_out(self):
        """$200.00 from 2027-02-12: out when held at 01-29, in when held at 02-12."""
        line = FakeDeduction(amount="200.00", recurrence_rule=twenty_four_rule(date(2027, 2, 12)))
        basis = _basis(lines=[line])
        assert _taken(basis, date(2027, 2, 26)) == [Decimal("200.00")]
        assert _taken(basis.hold_terms_on(date(2027, 1, 29)), date(2027, 2, 26)) == []
        assert _taken(
            basis.hold_terms_on(date(2027, 2, 12)), date(2027, 2, 26),
        ) == [Decimal("200.00")]

    def test_a_line_starting_between_two_paydays_counts_from_the_paycheck_that_takes_it(self):
        """A start on Wednesday 2027-02-17 is taken by 02-12, the paycheck covering it.

        So held at 02-12 it is in force, though its start is five days later.
        """
        line = FakeDeduction(amount="200.00", recurrence_rule=twenty_four_rule(date(2027, 2, 17)))
        basis = _basis(lines=[line])
        assert basis.line_applies_on(line, date(2027, 2, 12))
        assert _taken(
            basis.hold_terms_on(date(2027, 2, 12)), date(2028, 2, 11),
        ) == [Decimal("200.00")]

    def test_a_line_due_to_end_keeps_on_until_it_has(self):
        """$120.00 ending 2026-12-31: in when held at 12-18, its last; out at 2027-01-01."""
        rule = twenty_four_rule(_OPENS)
        rule.end_date = date(2026, 12, 31)
        line = FakeDeduction(amount="120.00", recurrence_rule=rule)
        basis = _basis(lines=[line])
        assert _taken(basis, date(2027, 6, 4)) == []
        assert _taken(
            basis.hold_terms_on(date(2026, 12, 18)), date(2027, 6, 4),
        ) == [Decimal("120.00")]
        assert _taken(basis.hold_terms_on(date(2027, 1, 1)), date(2027, 6, 4)) == []

    def test_a_line_ending_after_a_number_of_times_ends_on_its_last(self):
        """$100.00 taken 24 times from 2026-01-02, every paycheck: the 24th is 2026-11-20.

        One saved payday, so every paycheck counted is past the record.  In
        when held at 11-20 and out at 12-04.
        """
        rule = twenty_four_rule(_OPENS)
        rule.max_per_month = None
        rule.max_occurrences = 24
        line = FakeDeduction(amount="100.00", recurrence_rule=rule)
        basis = _basis(lines=[line])
        assert basis.line_applies_on(line, date(2026, 11, 20))
        assert not basis.line_applies_on(line, date(2026, 12, 4))
        assert _taken(
            basis.hold_terms_on(date(2026, 11, 20)), date(2027, 6, 4),
        ) == [Decimal("100.00")]
        assert _taken(basis.hold_terms_on(date(2026, 12, 4)), date(2027, 6, 4)) == []

    def test_a_line_taken_only_once_is_never_repeated(self):
        """A $1,000.00 bonus paid once, on 2026-12-18, is not on any paycheck after it.

        Ended after one time, or by a date before a second paycheck: held on
        its own paycheck it is on that one and on none in 2027.  Repeated, it
        would add $26,000.00 to a year.
        """
        once = twenty_four_rule(date(2026, 12, 18))
        once.max_occurrences = 1
        dated = twenty_four_rule(date(2026, 12, 18))
        dated.end_date = date(2026, 12, 31)
        for rule in (once, dated):
            line = FakeDeduction(
                amount="1000.00", recurrence_rule=rule, paycheck_line_kind="taxable_earning",
            )
            held = _basis(lines=[line]).hold_terms_on(date(2026, 12, 18))
            assert _taken(held, date(2026, 12, 18)) == [Decimal("1000.00")]
            assert [
                payday for step in range(26)
                if _taken(held, payday := date(2027, 1, 1) + timedelta(days=14 * step))
            ] == []

    def test_a_line_taken_twice_counts_as_repeating_until_its_second(self):
        """Two times, 2026-12-04 and 12-18: in when held at either, out at 2027-01-01."""
        rule = twenty_four_rule(date(2026, 12, 4))
        rule.max_occurrences = 2
        basis = _basis(lines=[FakeDeduction(amount="75.00", recurrence_rule=rule)])
        for held_on, taken in (
            (date(2026, 12, 4), [Decimal("75.00")]),
            (date(2026, 12, 18), [Decimal("75.00")]),
            (date(2027, 1, 1), []),
        ):
            assert _taken(basis.hold_terms_on(held_on), date(2027, 6, 4)) == taken, held_on

    def test_held_on_a_paycheck_a_line_skips_it_is_still_in_force(self):
        """At most two a month: 2026-07-31, July's third, skips it and holds it all the same."""
        line = FakeDeduction(amount="120.00", recurrence_rule=twenty_four_rule(_OPENS))
        held = _basis(lines=[line]).hold_terms_on(date(2026, 7, 31))
        assert _taken(held, date(2026, 7, 31)) == []
        assert _taken(held, date(2027, 1, 15)) == [Decimal("120.00")]
        assert _taken(held, date(2027, 1, 29)) == []

    def test_a_line_with_no_rule_is_on_every_paycheck(self):
        """Nothing starts it later or ends it."""
        held = _basis(lines=[FakeDeduction(amount="50.00")]).hold_terms_on(date(2026, 7, 31))
        assert _taken(held, date(2027, 1, 29)) == [Decimal("50.00")]


class TestInflationIsHeld:
    """A line that rises each January stays at the held paycheck's amount."""

    def test_the_amount_stops_rising(self):
        """$100.00 rising 10% each January, on a job added 2026-01-01.

        2027-06-04 takes 100.00 x 1.10 = $110.00 unheld or held at
        2027-01-01, and $100.00 held at 2026-12-18.  2029-06-01, unheld, takes
        100.00 x 1.10^3 = $133.10.
        """
        line = FakeDeduction(
            amount="100.00", inflation_enabled=True, inflation_rate="0.10",
            inflation_effective_month=1,
        )
        basis = _basis(lines=[line])
        assert _taken(basis, date(2027, 6, 4)) == [Decimal("110.00")]
        assert _taken(basis, date(2029, 6, 1)) == [Decimal("133.10")]
        assert _taken(
            basis.hold_terms_on(date(2026, 12, 18)), date(2027, 6, 4),
        ) == [Decimal("100.00")]
        assert _taken(
            basis.hold_terms_on(date(2027, 1, 1)), date(2029, 6, 1),
        ) == [Decimal("110.00")]

    def test_a_capped_lines_earlier_paychecks_are_counted_at_the_held_amount(self):
        """The year so far is counted at what the held paycheck takes, not at the risen amount.

        $100.00 rising 10% each January, capped at $1,250.00 a year, held at
        2026-12-18.  2027's paydays before 06-18 are twelve (01-01 to
        06-04), so 1,200.00 is taken and 06-18 takes the last $50.00.
        Counted at $110.00 the twelve would come to 1,320.00, past the cap,
        and 06-18 would take nothing.
        """
        line = FakeDeduction(
            amount="100.00", inflation_enabled=True, inflation_rate="0.10",
            inflation_effective_month=1, annual_cap="1250.00",
        )
        held = _basis(lines=[line]).hold_terms_on(date(2026, 12, 18))
        assert [
            date(2027, 1, 1) + timedelta(days=14 * step) for step in (0, 11)
        ] == [date(2027, 1, 1), date(2027, 6, 4)]
        assert _taken(held, date(2027, 6, 18)) == [Decimal("50.00")]

    def test_what_a_line_puts_in_each_paycheck_reads_the_same_held_amount(self):
        """The Investment page's per-paycheck figure of a line, over a held contract."""
        line = FakeDeduction(
            amount="100.00", inflation_enabled=True, inflation_rate="0.10",
            inflation_effective_month=1,
        )
        basis = _basis(lines=[line])
        assert line_per_paycheck(basis, line, date(2027, 6, 4)) == Decimal("110.00")
        assert line_per_paycheck(
            basis.hold_terms_on(date(2026, 12, 18)), line, date(2027, 6, 4),
        ) == Decimal("100.00")


def test_a_contract_not_held_answers_each_paycheck_by_its_own_day():
    """``terms_day`` is the payday itself until terms are held, then the earlier of the two."""
    basis = _basis()
    assert basis.terms_day(date(2027, 6, 4)) == date(2027, 6, 4)
    held = basis.hold_terms_on(date(2026, 12, 18))
    assert held.terms_day(date(2027, 6, 4)) == date(2026, 12, 18)
    assert held.terms_day(date(2026, 6, 19)) == date(2026, 6, 19)
