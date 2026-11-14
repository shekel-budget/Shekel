"""The paychecks from a day on: current_and_future, counting the one the day falls in and answering
empty past the horizon; paychecks_from, continuing past the saved schedule at the owner's
cadence to the app's last calendar day; and span_starting_on_or_after, the next paycheck whether
or not the schedule has reached it.
"""

from datetime import date, timedelta
from itertools import islice

import pytest

from app.services.pay_calendar import (
    PayCalendar,
    PayCalendarError,
    paychecks_from,
    span_starting_on_or_after,
)
from app.utils.dates import CALENDAR_DATE_MAX

from tests._test_helpers import eras_of

from ._helpers import OFF_CADENCE, WITH_INTERIOR_UNSAVED, SHAPES, calendar


class TestCurrentAndFuture:
    """"How many paychecks are left", counting the one the day falls in.

    Plan step **C4**, finding **P70**: the rolling top-up compared its target
    against a ``PayPeriod.end_date >= as_of`` count in SQL, which was the last
    query in ``pay_period_admin`` naming a column plan step C4-c dropped.  The rule
    is this method now, so it is graded here rather than only through the door.
    """

    def test_the_period_containing_the_day_is_counted(self):
        """"Keep N ahead" counts the current period as one of the N.

        The boundary is INCLUSIVE at both ends of the current period: asked on
        a period's own last covered day it is still counted, and asked on the
        day after, it is not.  Both are asserted, because a reader off by one
        passes the first alone.
        """
        cal = calendar()
        assert [p.period_id for p in cal.current_and_future(date(2026, 1, 15))] == [
            10, 11, 12, 13,
        ]
        assert [p.period_id for p in cal.current_and_future(date(2026, 1, 16))] == [
            11, 12, 13,
        ]

    def test_it_reads_the_DERIVED_end_and_not_the_cadence_projection(self):
        """Graded on ``OFF_CADENCE``, where the two rules disagree.

        On ``BIWEEKLY`` ``lead(start) - 1`` and ``start + cadence - 1`` give
        the same day, so an assertion written there passes against the defect
        it is meant to catch.  Here the 01-16 period ends 01-19 (the day before
        the 01-20 payday) and NOT 01-29 (its own payday plus a cadence), so a
        count taken on 01-20 drops it -- and a reader using the projection
        would keep it.

        The second assertion is a SEPARATE defect's control and is why one day
        is not enough: on 01-20 a reader comparing ``start_date`` instead of
        the end gives the same ``[12]`` and passes.  On 01-17 -- a day INSIDE
        the 01-16 period rather than on a payday -- the end rule keeps that
        period and the start rule drops it, so the two days together pin both.
        """
        cal = calendar(OFF_CADENCE)
        assert [p.period_id for p in cal.current_and_future(date(2026, 1, 20))] == [
            12,
        ]
        assert [p.period_id for p in cal.current_and_future(date(2026, 1, 17))] == [
            11, 12,
        ]

    def test_past_the_horizon_it_ANSWERS_empty_where_overlapping_REFUSES(self):
        """The one behaviour that makes this its own producer.

        ``overlapping(day, horizon())`` is the same question with its bounds
        written out, and it is the wrong door: past the horizon those bounds
        cross, which that producer treats as a caller defect because an empty
        range and a crossed one are indistinguishable in ITS answer.  Here they
        are not -- "every paycheck has already ended" is exactly the state the
        rolling top-up exists to repair, so it must come back as a count of
        zero rather than as a 500 on ``/grid`` and ``/dashboard``.

        The control is the pair: the refusal is shown FIRING on the same
        calendar and the same day, so this cannot pass by both doors being
        lenient.
        """
        cal = calendar()
        past_horizon = date(2026, 2, 27)
        assert cal.horizon() == date(2026, 2, 26)
        assert len(cal.current_and_future(past_horizon)) == 0
        with pytest.raises(PayCalendarError, match="ends before it starts"):
            cal.overlapping(past_horizon, cal.horizon())

    def test_an_empty_calendar_answers_an_empty_window(self):
        """An owner with no payday has no paycheck left, which is not an error."""
        assert len(PayCalendar.from_paydays([], eras_of([], 14), 7, history_opens_on=None,
        ).current_and_future(date(2026, 1, 2))) == 0

    @pytest.mark.parametrize("name,paydays,cadence", SHAPES + [
        # The one shape ``SHAPES`` omits and the only one on which this
        # claim BITES: an unsaved candidate BETWEEN two saved paydays is
        # where ``saved()`` legitimately leaves a hole and a slice cannot
        # (ledger row **P39**).  Naming it in the docstring and not running
        # it was found by an adversarial review of plan step C4.
        ("an INTERIOR unsaved candidate", WITH_INTERIOR_UNSAVED, 14),
    ])
    def test_the_result_is_a_SUFFIX_of_the_calendar_on_every_shape(
        self, name, paydays, cadence,
    ):
        """A slice of a tiling tiles, so no shape can produce a gapped window.

        The window type refuses a hole, and this producer FILTERS rather than
        slicing an index range -- so the claim that it cannot leave one rests
        on the ends ascending with the paydays.  That is asserted directly
        here, over every shape the payday model can express including the
        interior unsaved candidate on which ``saved()`` legitimately refuses.

        **Each period is probed on its LAST covered day as well as its first,
        and the last is what carries the case.**  Probing openings alone made
        this vacuous against a reader comparing ``start_date``: asking on a
        payday, "starts on or after it" and "ends on or after it" name the same
        suffix, and a mutation run measured this test passing on that defect.
        A period's own end is INSIDE it, so only the end rule keeps it there.

        Args:
            name: The shape's name, for the failure message.
            paydays: Its ``(period_id, payday)`` pairs.
            cadence: Its cadence.
        """
        cal = calendar(paydays, cadence)
        for period in cal.periods:
            expected = [
                p for p in cal.periods if p.period_index >= period.period_index
            ]
            for probe in (period.start_date, period.end_date):
                assert list(cal.current_and_future(probe)) == expected, (
                    name, period.period_index, probe,
                )


class TestPaychecksFromContinuesPastTheSavedSchedule:
    """:func:`~app.services.pay_calendar.paychecks_from`, plan step **R16-b-1**.

    ``current_and_future``'s TOTAL companion: the saved producer answers where
    the schedule reaches, this one keeps naming paydays past it at the owner's
    cadence.  It exists because its absence was a SILENT wrong answer one
    package over -- ``recurrence._occurrence._period_walk`` iterated the saved
    periods, so ``occurrences(..., through=X)`` returned fewer dates than *X*
    asked for and raised nothing.

    Graded HERE and not only through that consumer.  A producer tested only
    through the thing that calls it is the hole plan step R16-a's adversarial
    review measured: replacing ``_charges_for`` (the forward plan's charge
    calendar, since deleted at plan step recurrence:R16-c-2) wholesale left
    5,427 tests green, because every control built its input by hand.
    """

    def test_the_saved_run_ends_exactly_where_the_saved_producer_does(self):
        """The saved prefix is ``current_and_future``, and the SEAM is graded.

        The equality itself is structural since this method yields
        ``current_and_future_window`` rather than restating its admission test,
        so asserting only that would grade nothing.  What is graded here is the
        JOIN: the saved run is exactly as long as the saved producer's answer,
        and the very next value is a PROJECTION that continues it -- adjacent,
        one ordinal on, and carrying no ``period_id``.  A composition that
        dropped a saved period, repeated one, or restarted the projection at the
        wrong payday fails on the element after the prefix, which is the one
        place the two halves meet.
        """
        for name, paydays, cadence in SHAPES:
            cal = calendar(paydays, cadence)
            for probe in (cal.opening_bound(), cal.horizon()):
                saved = list(cal.current_and_future(probe))
                assert len(saved) > 0, (name, probe)
                run = list(islice(paychecks_from(cal, probe), len(saved) + 1))
                assert run[:-1] == saved, (name, probe)
                seam, last_saved = run[-1], saved[-1]
                assert seam.period_id is None, (name, probe)
                assert seam.end_is_projected, (name, probe)
                assert seam.start_date == last_saved.end_date + timedelta(days=1), (
                    name, probe, last_saved, seam,
                )
                assert seam.period_index == last_saved.period_index + 1, (
                    name, probe,
                )

    def test_it_projects_at_the_cadence_once_the_saved_run_ends(self):
        """Past the horizon the paydays continue, marked as projections.

        The dates are computed from the last SAVED payday plus 14n rather than
        read off the value: ``BIWEEKLY`` ends at ``2026-02-13`` (index 3), so
        the next two paychecks open ``2026-02-27`` and ``2026-03-13`` at
        indices 4 and 5.  ``period_id`` is ``None`` on both, which is what
        stops a caller writing a projection into a foreign key.
        """
        cal = calendar()
        first_six = list(islice(paychecks_from(cal, date(2026, 1, 2)), 6))

        assert [p.period_id for p in first_six] == [10, 11, 12, 13, None, None]
        assert [p.period_index for p in first_six] == [0, 1, 2, 3, 4, 5]
        assert [p.start_date for p in first_six[4:]] == [
            date(2026, 2, 27), date(2026, 3, 13),
        ]
        assert [p.end_date for p in first_six[4:]] == [
            date(2026, 3, 12), date(2026, 3, 26),
        ]
        assert all(p.end_is_projected for p in first_six[4:])

    def test_asked_far_past_the_horizon_it_opens_at_the_covering_paycheck(self):
        """The projection is arithmetic, so a distant opening costs one step.

        ``2030-01-01`` is 101 cadences past ``BIWEEKLY``'s last payday
        (``2026-02-13 + 14 x 101 = 2029-12-28``, which is why the index is
        ``3 + 101``).  The
        first value yielded is the paycheck COVERING that day -- opening
        ``2029-12-28`` at index 104 -- rather than the sequence walking there a
        fortnight at a time and yielding every paycheck in between.
        """
        cal = calendar()
        first = next(iter(paychecks_from(cal, date(2030, 1, 1))))

        assert first.start_date == date(2029, 12, 28)
        assert first.end_date == date(2030, 1, 10)
        assert first.period_index == 104
        assert first.period_id is None
        # It COVERS the day asked for -- the admission test is "has not ended
        # before it", so the covering paycheck qualifies and is the first.
        assert first.start_date <= date(2030, 1, 1) <= first.end_date

    def test_a_day_below_the_opening_bound_yields_the_whole_schedule(self):
        """Nothing is projected BACKWARDS (the 2026-08-10 ruling).

        Before an owner's first payday there is no paycheck, so a *day* under
        the opening bound cannot pull earlier ones into existence -- it simply
        admits every paycheck there is, starting at the first saved one.
        """
        cal = calendar()
        taken = list(islice(paychecks_from(cal, date(2020, 1, 1)), 5))

        assert [p.period_id for p in taken] == [10, 11, 12, 13, None]
        assert taken[0].start_date == date(2026, 1, 2)

    def test_an_owner_with_no_payday_is_answered_nothing(self):
        """An empty calendar has no last payday to continue from.

        The same answer :meth:`PayCalendar.current_and_future` gives them.  The
        sequence returns before the projection, so the cadence this calendar
        carries is never read -- *which is what the paragraph here used to
        argue made ``cadence_days is None`` SAFE beside an empty payday set.
        Plan step ``pay_calendar:C4-d`` made a cadence required, so the
        property is now that the walk is empty rather than that an absent value
        goes unread.*
        """
        empty = PayCalendar.from_paydays([], eras_of([], 14), 7, history_opens_on=None)

        assert list(paychecks_from(empty, date(2026, 1, 1))) == []
        assert len(empty.current_and_future(date(2026, 1, 1))) == 0

    def test_the_sequence_is_finite_and_stops_at_the_apps_last_calendar_day(self):
        """It ENDS, so a consumer that forgets to stop pulling does not hang.

        Bounded at :data:`~app.utils.dates.CALENDAR_DATE_MAX` exactly as
        ``recurrence._months.walk_months`` is -- the comment on that constant
        names THIS projection as the ``OverflowError`` it was introduced for.
        ``2026-02-13 + 14 x 1953 = 2100-12-24``; the next payday, ``2101-01-07``,
        lies outside the calendar this application can express and is never
        named.
        """
        cal = calendar()
        every = list(paychecks_from(cal, date(2026, 1, 2)))

        assert every[-1].start_date == date(2100, 12, 24)
        assert every[-1].period_index == 1956
        assert len(every) == 1957
        assert all(p.start_date <= CALENDAR_DATE_MAX for p in every)

    def test_every_paycheck_is_ascending_and_adjacent(self):
        """The projected run tiles exactly as the saved run does.

        The tiling invariant :class:`PayCalendar` makes structural for its
        saved periods has to hold across the seam too, or a consumer walking
        this sequence would meet a gap or an overlap at the horizon -- the
        states ledger row **P25** and three retired runtime fences are about.
        Asserted over every shape, and the seam is inside the slice taken.
        """
        for name, paydays, cadence in SHAPES:
            cal = calendar(paydays, cadence)
            run = list(islice(paychecks_from(cal, cal.opening_bound()), 12))
            for earlier, later in zip(run, run[1:]):
                assert earlier.end_date + timedelta(days=1) == later.start_date, (
                    name, earlier, later,
                )
                assert later.period_index == earlier.period_index + 1, (
                    name, earlier, later,
                )


class TestSpanStartingOnOrAfterProjectsPastTheHorizon:
    """:func:`~app.services.pay_calendar.span_starting_on_or_after`, plan step **R16-b-2**.

    ``period_starting_on_or_after``'s TOTAL companion, the pairing
    ``span_containing`` already makes against ``period_containing``.  The
    balance seam's ESTIMATED loan tier places a ``Monthly First`` occurrence on
    "the NEXT paycheck" whether or not the schedule has reached it (ruling
    **R-R69**), so the search has to keep answering past the horizon at the
    owner's cadence.  Graded here and not only through that consumer, for the
    reason the sibling class above gives.

    ``BIWEEKLY`` saves paydays 01-02, 01-16, 01-30 and 02-13 (ids 10-13); the
    last saved period covers 02-13..02-26 and the projection opens 02-27.
    """

    def test_inside_the_saved_schedule_it_is_the_saved_search(self):
        """Where the schedule reaches, the answer is the saved period, id and all."""
        cal = calendar()
        found = span_starting_on_or_after(cal, date(2026, 1, 17))

        assert found == cal.period_starting_on_or_after(date(2026, 1, 17))
        assert found.period_id == 12
        assert found.start_date == date(2026, 1, 30)

    def test_a_day_after_the_last_saved_payday_opens_the_first_projection(self):
        """Inside the LAST saved period, past its payday, the next paycheck is projected.

        02-20 sits in the saved 02-13..02-26 period, so no saved period opens
        on or after it; the answer is the first projected paycheck, which opens
        the day after the saved horizon.
        """
        cal = calendar()
        found = span_starting_on_or_after(cal, date(2026, 2, 20))

        assert found.period_id is None
        assert found.end_is_projected
        assert found.start_date == cal.horizon() + timedelta(days=1)
        assert found.start_date == date(2026, 2, 27)
        assert found.period_index == 4

    def test_a_day_inside_a_projected_span_steps_to_the_next_projection(self):
        """Past the horizon and past a projected payday, the NEXT projection answers.

        03-01 falls inside the projected 02-27..03-12 paycheck, so the first
        span opening on or after it is the one after: 03-13.
        """
        cal = calendar()
        found = span_starting_on_or_after(cal, date(2026, 3, 1))

        assert found.period_id is None
        assert found.start_date == date(2026, 3, 13)
        assert found.end_date == date(2026, 3, 26)
        assert found.period_index == 5

    def test_a_projected_payday_itself_is_admitted(self):
        """"On or after" is inclusive past the horizon exactly as it is inside it."""
        cal = calendar()
        found = span_starting_on_or_after(cal, date(2026, 3, 13))

        assert found.start_date == date(2026, 3, 13)
        assert found.period_index == 5

    def test_it_agrees_with_the_walk_on_every_shape(self):
        """The answer is what :func:`paychecks_from` yields first with ``start_date >= day``.

        Two producers of "the next paycheck" would be ledger row **P6**'s
        shape; this pins that the arithmetic search and the walk name the same
        paycheck on every shape, on the horizon, one day past it, and a year
        past it.
        """
        for name, paydays, cadence in SHAPES:
            cal = calendar(paydays, cadence)
            horizon = cal.horizon()
            for probe in (
                horizon, horizon + timedelta(days=1), horizon + timedelta(days=365),
            ):
                found = span_starting_on_or_after(cal, probe)
                walked = next(
                    period for period in paychecks_from(cal, probe)
                    if period.start_date >= probe
                )
                assert found == walked, (name, probe, found, walked)

    def test_a_day_below_the_opening_bound_is_the_first_saved_period(self):
        """Nothing is projected BACKWARDS: the first paycheck opens on or after any earlier day."""
        cal = calendar()
        found = span_starting_on_or_after(cal, date(2020, 1, 1))

        assert found.period_id == 10
        assert found.start_date == date(2026, 1, 2)

    def test_an_owner_with_no_payday_is_answered_none(self):
        """An empty calendar has no payday to continue from."""
        empty = PayCalendar.from_paydays([], eras_of([], 14), 7, history_opens_on=None)

        assert span_starting_on_or_after(empty, date(2026, 1, 1)) is None
