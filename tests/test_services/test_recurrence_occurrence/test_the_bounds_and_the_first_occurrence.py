"""Where a rule opens and closes: the closing bounds on the occurrence rather than its period, an
end date inclusive and a count counting occurrences rather than placed rows; and resolve's
starts_on against the walk's first yield, over every baseline shape and two hand-computed cases,
a pay-period rule's moved onto the payday of the paycheck its bound falls in and a calendar
rule's unchanged.
"""

from datetime import date

from app.enums import RecurrenceUnitEnum
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import EndsOnDate, occurrence_placements, occurrences, resolve
from app.services.recurrence import _resolution
from app.services.recurrence import EndsAfterOccurrences

from tests._empty import EMPTY_LIST
from tests._test_helpers import era_of
from tests.oracles import recurrence_baseline
from tests.test_services._resolved_recurrence import resolved_value
from tests.test_services.test_recurrence_resolution import build_calendar

from ._helpers import (
    _USER_ID,
    dates_through,
    placed_indices,
    _baseline_schedules,
    _baseline_calendars,
)


class TestTheClosingBounds:
    """Ruling R-R6: the bounds are on the OCCURRENCE, not on its period."""

    def test_an_occurrence_past_the_end_date_is_never_emitted(self):
        """Defect D5 dies here: no row is dated outside its own window."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            end_bound=EndsOnDate(on=date(2026, 6, 14)),
        )

        assert dates_through(value, calendar, calendar.horizon()) == [
            date(2026, 4, 15), date(2026, 5, 15),
        ]

    def test_an_occurrence_on_the_end_date_is_kept(self):
        """The bound is inclusive -- a bill due the day the rule ends is due."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            end_bound=EndsOnDate(on=date(2026, 6, 15)),
        )

        assert dates_through(value, calendar, calendar.horizon()) == [
            date(2026, 4, 15), date(2026, 5, 15), date(2026, 6, 15),
        ]

    def test_max_occurrences_emits_exactly_that_many(self):
        """The count bound, whose first author is plan step R8."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            end_bound=EndsAfterOccurrences(count=3),
        )

        assert dates_through(value, calendar, calendar.horizon()) == [
            date(2026, 4, 15), date(2026, 5, 15), date(2026, 6, 15),
        ]

    def test_max_occurrences_counts_occurrences_not_placed_rows(self):
        """"Stop after N" is a property of the rule, not of the schedule.

        An occurrence the schedule cannot host still counts: the rule says the
        bill occurs, and whether the user's pay periods reach it is a different
        question.  Counting placed rows instead would silently extend a
        count-bounded rule past its own bound.

        **The unplaceable occurrence is one PAST THE HORIZON**, which since plan
        step C2-b2 is the only kind there is: this case used to be built on a
        schedule with a hole in it, and derived periods tile their covered span
        so a hole is unconstructible.  ``through`` is stated explicitly because
        the default stops at the horizon, where nothing unplaceable is emitted
        at all.
        """
        calendar = PayCalendar.from_paydays(
            paydays=[(1, date(2026, 1, 1)), (2, date(2026, 1, 15))],
            eras=(era_of(date(2026, 1, 1), 14),),
            user_id=_USER_ID,
            history_opens_on=None,
        )
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 1, 20),
            end_bound=EndsAfterOccurrences(count=2),
        )

        placements = occurrence_placements(
            value, calendar, through=date(2026, 6, 1),
        )

        assert calendar.horizon() == date(2026, 1, 28)
        assert [item.occurrence for item in placements] == [
            date(2026, 1, 20), date(2026, 2, 20),
        ]
        # The February occurrence is past the horizon and places nowhere, but
        # it still consumed one of the two -- and the bound stopped the walk
        # there rather than letting March through.
        assert placements[1].period is None
        assert placed_indices(
            value, calendar, through=date(2026, 6, 1),
        ) == [1]

    def test_a_window_ending_before_the_anchor_emits_nothing(self):
        """Nothing before the first occurrence can ever be generated."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
        )

        assert dates_through(value, calendar, date(2026, 4, 14)) == EMPTY_LIST


class TestTheFirstOccurrenceIsTheWalksFirstYield:
    """``resolve``'s ``starts_on`` against the WALK, which is its only oracle.

    ``ResolvedRecurrence.starts_on`` is the first date the rule fires on, and
    the property this class checks is that it is the walk's first yield
    wherever the walk yields at all.

    **An adversarial review of plan step R7c-a asked for this by name**, and
    the reason outlived the function it was asked about.  That step seeded the
    column with a ``first_occurrence`` helper and then asserted the column
    against that same helper -- a comparison no bug inside it could fail.
    ``docs/plans/verification.md`` standard 2: *never a producer as its own
    oracle*.  Step R7c-b deleted the helper by making ``resolve`` normalise the
    date itself, which removes the second implementation but NOT the need for
    an independent one to grade it.  :func:`occurrences` is that independent
    implementation -- a forward walk rather than a direct search -- so it
    remains the oracle, and the two hand-computed cases below are the ground
    truth neither of them can fabricate.
    """

    def test_it_equals_the_first_date_the_walk_emits(self):
        """Over every frozen baseline shape, the two answers agree.

        ONE case rather than one parametrised case per shape, which is this
        package's idiom for a whole-baseline sweep (``test_the_parallel_run.py``'s
        cases, and ``tests/test_services/test_recurrence_baseline.py``'s
        ``test_the_baseline_has_not_moved``): the per-case fixture cost
        dominated the assertion by an order of magnitude, and a sweep that
        reports every disagreement at once is more useful than an id per shape
        of which a handful are red.
        """
        biweekly, long_cadence = _baseline_schedules()
        calendars = _baseline_calendars(biweekly, long_cadence)
        disagreed: list[str] = []
        walked_at_all = 0
        for shape in recurrence_baseline.build_shapes():
            calendar = calendars[shape.long_cadence]
            resolved = resolve(
                recurrence_baseline.build_shape_spec(shape), calendar,
            )
            seeded = resolved.newest.starts_on
            walked = [
                occurrence.day for occurrence in occurrences(
                    resolved, calendar, through=calendar.horizon(),
                )
            ]
            if not walked:
                # The walk reaches nothing inside the horizon -- a bound past
                # it, or a closing bound admitting none.  ``resolve`` still
                # answers, because the column ``starts_on`` seeds cannot hold
                # "no answer"; what it must not do is CONTRADICT the walk, and
                # there is nothing here to contradict.
                assert seeded is not None, shape.label
                continue
            walked_at_all += 1
            if seeded != walked[0]:
                disagreed.append(
                    f"{shape.label}: seeded {seeded}, walk first {walked[0]}",
                )

        assert not disagreed, (
            f"{len(disagreed)} of {walked_at_all} shapes seed a starts_on "
            f"that is not the first date the rule fires on, so a stored first "
            f"occurrence and a generated row would disagree from the cutover "
            f"onward: {disagreed[:5]}"
        )
        assert walked_at_all > 300, (
            f"only {walked_at_all} baseline shapes reached the walk at all, "
            f"so this sweep is grading far less than the baseline holds"
        )

    def test_a_mid_period_bound_names_the_paycheck_that_pays_it(self):
        """A PERIOD rule bound mid-paycheck starts on THAT paycheck's payday.

        Hand-computed, and the case ``resolve``'s conversion exists for: paydays
        every 14 days from 2026-01-02, and a bound of 2026-01-20 falling inside
        the 2026-01-16 paycheck (which covers 01-16..01-29).  The answer is
        **2026-01-16** -- the payday, not the bound -- because that is where
        the cash leaves, which is what lets a loan whose first installment
        falls mid-period bill in that period (plan step C9a).

        It is also the one date ``resolve`` still MOVES.  Until plan step
        R7c-b the stated 2026-01-20 was kept as an opening bound and a
        separate ``first_occurrence`` function converted it; the field now
        holds the converted answer, so a stored first occurrence and a
        generated row cannot disagree.
        """
        calendar = build_calendar(
            first_payday=date(2026, 1, 2), cadence_days=14, count=10,
        )
        resolved = resolve(
            _resolution.RecurrenceSpec(
                user_id=_USER_ID,
                unit=RecurrenceUnitEnum.PERIOD,
                starts_on=date(2026, 1, 20),
            ),
            calendar,
        )

        assert resolved.newest.starts_on == date(2026, 1, 16)
        assert dates_through(
            resolved, calendar, date(2026, 3, 1),
        )[0] == date(2026, 1, 16)

    def test_a_calendar_rule_starts_on_its_own_firing_date(self):
        """A MONTH rule's first occurrence is the cadence's date, not a payday.

        The other half of the pair, hand-computed on the same schedule: a
        rule stating 2026-01-15, which is NOT a payday (they fall every 14
        days from 2026-01-02, so 01-02, 01-16, 01-30...).  The answer is
        **2026-01-15** unchanged, because the normalisation above applies to
        the paycheck unit and to nothing else -- a calendar cadence fires on
        the date it names.
        """
        calendar = build_calendar(
            first_payday=date(2026, 1, 2), cadence_days=14, count=10,
        )
        resolved = resolve(
            _resolution.RecurrenceSpec(
                user_id=_USER_ID,
                unit=RecurrenceUnitEnum.MONTH,
                starts_on=date(2026, 1, 15),
            ),
            calendar,
        )

        assert resolved.newest.starts_on == date(2026, 1, 15)
        assert dates_through(
            resolved, calendar, date(2026, 3, 1),
        )[0] == date(2026, 1, 15)
