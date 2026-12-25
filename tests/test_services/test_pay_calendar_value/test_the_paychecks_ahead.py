"""The paychecks from a day on: current_and_future, counting the one the day falls in and answering
empty past the horizon; paydays_from, continuing past the saved schedule at the owner's
cadence to the app's last calendar day; and span_starting_on_or_after, the next paycheck whether
or not the schedule has reached it.
"""

from datetime import date, timedelta
from itertools import islice

import pytest

from app.services.pay_calendar import (
    PayCalendar,
    PayCalendarError,
    paydays_from,
    span_starting_on_or_after,
)
from app.utils.dates import CALENDAR_DATE_MAX

from tests._test_helpers import eras_of

from ._helpers import OFF_CADENCE, SHAPES, calendar, calendar_over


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

    @pytest.mark.parametrize(
        "name,paydays,eras", SHAPES, ids=[s[0][:40] for s in SHAPES],
    )
    def test_the_result_is_a_SUFFIX_of_the_calendar_on_every_shape(
        self, name, paydays, eras,
    ):
        """A slice of a tiling tiles, so no shape can produce a gapped window.

        The window type refuses a hole, and this producer FILTERS rather than
        slicing an index range -- so the claim that it cannot leave one rests
        on the ends ascending with the paydays.  That is asserted directly
        here, over every row of :data:`SHAPES`, and the row the claim BITES on
        is the unsaved candidate between two saved paydays, where ``saved()``
        legitimately leaves a hole and refuses (ledger row **P39**).

        **Each period is probed on its LAST covered day as well as its first,
        and the last is what carries the case.**  Probing openings alone made
        this vacuous against a reader comparing ``start_date``: asking on a
        payday, "starts on or after it" and "ends on or after it" name the same
        suffix, and a mutation run measured this test passing on that defect.
        A period's own end is INSIDE it, so only the end rule keeps it there.

        Args:
            name: The shape's name, for the failure message.
            paydays: Its ``(period_id, payday)`` pairs.
            eras: Its eras.
        """
        cal = calendar_over(paydays, eras)
        for period in cal.periods:
            expected = [
                p for p in cal.periods if p.period_index >= period.period_index
            ]
            for probe in (period.start_date, period.end_date):
                assert list(cal.current_and_future(probe)) == expected, (
                    name, period.period_index, probe,
                )


class TestPaydaysFromContinuesPastTheSavedSchedule:
    """:func:`~app.services.pay_calendar.paydays_from` past the record, over every shape.

    ``current_and_future``'s TOTAL companion: the saved producer answers where
    the schedule reaches, this one keeps naming paydays past it at the owner's
    cadence.  A walk that stopped at the horizon was a SILENT wrong answer one
    package over (plan step **R16-b-1**): ``occurrences(..., through=X)``
    returned fewer dates than *X* asked for and raised nothing.  What the
    sequence says BELOW the record, and its two searches, are graded in
    ``test_pay_calendar_known_paydays``.
    """

    def test_the_saved_run_ends_exactly_where_the_saved_producer_does(self):
        """The saved prefix is ``current_and_future``'s paydays, and the SEAM is graded.

        The saved run is exactly as long as the saved producer's answer, and
        the very next payday is the day after the horizon.  A composition that
        dropped a saved payday, repeated one, or restarted the projection at
        the wrong one fails on the element after the prefix, which is the one
        place the two halves meet.
        """
        for name, paydays, eras in SHAPES:
            cal = calendar_over(paydays, eras)
            for probe in (cal.opening_bound(), cal.horizon()):
                saved = [period.start_date for period in cal.current_and_future(probe)]
                assert len(saved) > 0, (name, probe)
                run = list(islice(paydays_from(cal, probe), len(saved) + 1))
                assert run == saved + [cal.horizon() + timedelta(days=1)], (name, probe)

    def test_it_projects_at_the_cadence_once_the_saved_run_ends(self):
        """Past the horizon the paydays continue.

        ``BIWEEKLY`` ends at ``2026-02-13``, so the next two paychecks open
        14 and 28 days on: ``2026-02-27`` and ``2026-03-13``.
        """
        assert list(islice(paydays_from(calendar(), date(2026, 1, 2)), 6)) == [
            date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 13),
            date(2026, 2, 27), date(2026, 3, 13),
        ]

    def test_asked_far_past_the_horizon_it_opens_at_the_covering_paycheck(self):
        """The first payday is the one COVERING the day, not the next saved one.

        ``2030-01-01`` is 101 cadences past ``BIWEEKLY``'s last payday
        (``2026-02-13 + 14 x 101 = 2029-12-28``), whose paycheck runs through
        2030-01-10.
        """
        assert next(paydays_from(calendar(), date(2030, 1, 1))) == date(2029, 12, 28)

    def test_the_sequence_is_finite_and_stops_at_the_apps_last_calendar_day(self):
        """It ENDS, so a consumer that forgets to stop pulling does not hang.

        ``2026-02-13 + 14 x 1953 = 2100-12-24``; the next payday,
        ``2101-01-07``, lies outside the calendar this application can express.
        So the run holds the four saved paydays and 1,953 projected ones.
        """
        every = list(paydays_from(calendar(), date(2026, 1, 2)))

        assert every[-1] == date(2100, 12, 24)
        assert len(every) == 4 + 1953
        assert every[-1] <= CALENDAR_DATE_MAX

    def test_every_payday_is_the_day_after_the_paycheck_before_it_ends(self):
        """The projected run tiles exactly as the saved run does.

        A gap or an overlap at the horizon is what ledger row **P25** and three
        retired runtime fences are about.  Asserted over every shape, and the
        seam is inside the slice taken.
        """
        for name, paydays, eras in SHAPES:
            cal = calendar_over(paydays, eras)
            run = list(islice(paydays_from(cal, cal.opening_bound()), 12))
            assert len(run) == 12, name
            for earlier, later in zip(run, run[1:]):
                assert cal.span_containing(earlier).end_date + timedelta(days=1) == later, (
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
        """The answer opens on the first payday :func:`paydays_from` yields on or after the day.

        Two producers of "the next paycheck" would be ledger row **P6**'s
        shape; this pins that the arithmetic search and the walk name the same
        paycheck on every shape, on the horizon, one day past it, and a year
        past it.
        """
        for name, paydays, eras in SHAPES:
            cal = calendar_over(paydays, eras)
            horizon = cal.horizon()
            for probe in (
                horizon, horizon + timedelta(days=1), horizon + timedelta(days=365),
            ):
                found = span_starting_on_or_after(cal, probe)
                walked = next(
                    payday for payday in paydays_from(cal, probe) if payday >= probe
                )
                assert found.start_date == walked, (name, probe, found, walked)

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
