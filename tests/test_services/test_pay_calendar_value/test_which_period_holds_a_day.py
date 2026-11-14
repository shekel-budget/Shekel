"""Which period a day falls in: containment, the projecting span and the clamping filing rule,
which part past the horizon; the filing rule graded equal to the chain it deleted, over every
materialised shape and the stored-style shapes no calendar can hold; and the inclusive and
strict searches by payday, the strict pair skipping an unsaved candidate.
"""

from datetime import date, timedelta

import pytest

from app.services.pay_calendar import (
    DerivedPeriod,
    PayCalendar,
    PayCalendarError,
    latest_started_period,
)

from tests._test_helpers import eras_of

from ._helpers import BIWEEKLY, OFF_CADENCE, WITH_UNSAVED, WITH_INTERIOR_UNSAVED, calendar


#: The shapes whose paydays are all SAVED.  The filing-rule equivalence is
#: claimed over these only: the chain it replaces reads ORM rows.
MATERIALISED_SHAPES = [
    ("contiguous biweekly", BIWEEKLY, 14),
    ("off-cadence paydays", OFF_CADENCE, 14),
    ("one payday only", [(1, date(2026, 1, 2))], 14),
    (
        "paydays a day apart",
        [(1, date(2026, 1, 2)), (2, date(2026, 1, 3)), (3, date(2026, 1, 4))],
        14,
    ),
    ("a long stretch between paydays",
     [(1, date(2026, 1, 2)), (2, date(2026, 3, 20))], 14),
    ("monthly cadence", [(1, date(2026, 1, 1)), (2, date(2026, 2, 1))], 30),
]


class TestTheThreeQuestionsAnswerDifferently:
    """Containment, the span, and the filing rule diverge past the horizon."""

    def test_at_the_horizon_all_three_agree(self):
        """Inside the schedule there is one answer, which is why P6 went unnoticed."""
        cal = calendar()
        last_day = cal.horizon()
        assert cal.period_containing(last_day) is cal.periods[-1]
        assert cal.span_containing(last_day) is cal.periods[-1]
        assert cal.filing_period(last_day) is cal.periods[-1]

    def test_one_day_past_the_horizon_they_split(self):
        """The edge the six implementations disagreed at, pinned.

        Containment refuses, the span projects a period no foreign key can
        point at, and the filing rule clamps back onto a saved row.
        """
        cal = calendar()
        beyond = cal.horizon() + timedelta(days=1)

        assert cal.period_containing(beyond) is None

        span = cal.span_containing(beyond)
        assert span is not None
        assert span.period_id is None
        assert span.period_index == cal.periods[-1].period_index + 1
        assert span.start_date == beyond
        assert span.end_date == beyond + timedelta(days=13)
        assert span.end_is_projected is True

        filed = cal.filing_period(beyond)
        assert filed is cal.periods[-1]
        assert filed.period_id == 13

    def test_a_period_says_itself_whether_it_is_projected(self):
        """``is_projected`` is the named form of *this period has no row*.

        Ruling **R-SAL18** (plan step salary:S3-e-2): a consumer that must
        know whether the schedule has reached a period asks the period, by
        name, rather than being handed a boundary date -- and never reads
        ``period_id`` raw, because pay-calendar plan step C2-f2c stopped that
        consumer knowing how a period spells its key.  Every saved period of
        a calendar answers ``False``; every period a projection axis adds
        past the horizon answers ``True``; and the boundary between the two
        is the horizon exactly, on both the saved-only value and the axis
        that projects beyond it.
        """
        cal = calendar()
        assert all(period.is_projected is False for period in cal.periods)
        assert cal.saved()[-1].is_projected is False

        axis = cal.projection_axis(
            cal.opening_bound(), cal.horizon() + timedelta(days=100),
        )
        flags = [period.is_projected for period in axis]
        assert flags[:len(cal.periods)] == [False] * len(cal.periods)
        assert flags[len(cal.periods):] == [True] * (len(axis) - len(cal.periods))
        assert len(axis) > len(cal.periods)
        first_projected = axis[len(cal.periods)]
        assert first_projected.start_date == cal.horizon() + timedelta(days=1)
        assert first_projected is not cal.span_containing(cal.horizon())

    def test_before_the_first_payday_the_span_refuses_and_filing_clamps(self):
        """Nothing is projected backwards; a record still needs a paycheck.

        This is production's own state: four ``loan_opening`` entries are dated
        2018-12-01 and 2023-02-14 against a first payday of 2026-03-26.
        """
        cal = calendar()
        long_before = date(2018, 12, 1)
        assert cal.period_containing(long_before) is None
        assert cal.span_containing(long_before) is None
        assert cal.filing_period(long_before) is cal.periods[0]

    def test_the_span_is_total_from_the_opening_payday_onward(self):
        """Two years of days, every one covered by the span it reports."""
        cal = calendar()
        day = cal.opening_bound()
        end = day + timedelta(days=730)
        while day <= end:
            span = cal.span_containing(day)
            assert span is not None, day
            assert span.start_date <= day <= span.end_date, day
            day += timedelta(days=1)

    def test_projected_spans_are_contiguous_with_the_saved_ones(self):
        """The projection continues the schedule rather than restarting it."""
        cal = calendar()
        previous = cal.periods[-1]
        for step in range(1, 30):
            day = cal.horizon() + timedelta(days=step * 14 - 13)
            span = cal.span_containing(day)
            assert span.start_date == previous.end_date + timedelta(days=1)
            assert span.period_index == previous.period_index + 1
            previous = span

    def test_the_span_projects_at_the_owners_cadence_not_a_fixed_fortnight(self):
        """Ledger row P20: the axis this replaces was hardcoded to 14 days.

        Hand-computed on the era's grid (plan step ``C17-b-2``): every 30
        days from 2026-01-01 is 01-31, 03-02, 04-01, 05-01, so 04-15 falls in
        the paycheck 04-01 .. 04-30.  *It read 04-02 .. 05-01 while the
        projection stepped from the recorded 02-01, which is the 01-31
        paycheck paid a day late.*
        """
        cal = calendar([(1, date(2026, 1, 1)), (2, date(2026, 2, 1))], cadence=30)
        span = cal.span_containing(date(2026, 4, 15))
        assert span.start_date == date(2026, 4, 1)
        assert span.end_date == date(2026, 4, 30)

    def test_containment_SKIPS_an_unsaved_candidate(self):
        """The materialisation filter on the containment search itself.

        ``period_containing`` said "the SAVED period" in its first line and
        searched all of them until plan step **C2-f2b**, the last of the five
        searches here to rest on the argument that no calendar holding an
        unsaved candidate reaches it.  That argument was true and this package
        has twice ruled true is not structural -- ``filing_period`` and
        ``period_starting_after`` were each corrected after an adversarial
        review fed them a candidate and got a ``period_id`` of ``None`` back
        for a ``NOT NULL`` column.

        The consumers are why it matters, and both write or filter that same
        column: ``recurrence._occurrence`` PLACES a generated row on this
        answer, and ``companion_service`` SCOPES its transaction query by it --
        where ``pay_period_id == None`` is not an error but ``IS NULL``, which
        returns no rows silently.  ``WITH_INTERIOR_UNSAVED`` puts the candidate
        BETWEEN two saved paydays, the position a head-or-tail shape cannot
        test.

        ``span_containing`` is the control on the same day: it answers, because
        being TOTAL is its whole contract -- so this pins the filter rather
        than the calendar's contents.
        """
        cal = PayCalendar.from_paydays(WITH_INTERIOR_UNSAVED, eras_of(WITH_INTERIOR_UNSAVED, 14), user_id=1, history_opens_on=None)
        candidate = cal.periods[1]
        assert candidate.period_id is None
        inside = candidate.start_date + timedelta(days=3)

        assert cal.period_containing(inside) is None

        span = cal.span_containing(inside)
        assert span is not None
        assert span.period_id is None

        # The saved periods either side still answer, so the filter removed
        # the candidate and nothing else.
        assert cal.period_containing(cal.periods[0].start_date) is cal.periods[0]
        assert cal.period_containing(cal.periods[2].start_date) is cal.periods[2]


class TestTheFilingRuleEqualsTheChainItDeletes:
    """The 2026-08-10 ruling's evidence, re-run as a test."""

    @staticmethod
    def chain(periods, day):
        """Answer as ``loan_ledger`` did: containment, else two fallbacks.

        A transcription of ``find_period_containing_date`` composed with
        ``resolve_anchor_pay_period``, kept here rather than imported because
        plan step C2-d DELETED both -- so this is the only surviving statement
        of the rule the clamp replaced, and the equivalence has to be graded
        against it rather than against a live function.

        **It reduces by ``period_index``, and that is not decoration.**  Both
        fallbacks take the highest index and the last resort takes
        ``periods[0]`` -- position in an index-ordered list.  The clamp reduces
        by ``start_date``.  On a schedule where those two orders disagree the
        rules part company, which is what
        :meth:`test_index_order_disagreeing_with_date_order_is_the_one_divergence`
        pins.

        Takes a period SEQUENCE rather than a calendar, so the same
        transcription grades both datasets: the shapes a
        :class:`~app.services.pay_calendar.PayCalendar` can hold, and the
        stored-style shapes below that it cannot.

        Args:
            periods: The periods to answer over, as the stored rows would be --
                index order, whatever their dates do.
            day: The date to file.

        Returns:
            The :class:`~app.services.pay_calendar.DerivedPeriod` the old chain
            would choose.
        """
        containing, fallback = None, None
        for period in periods:
            if period.start_date <= day <= period.end_date:
                if containing is None or period.period_index > containing.period_index:
                    containing = period
            elif period.end_date < day:
                if fallback is None or period.period_index > fallback.period_index:
                    fallback = period
        located = containing if containing is not None else fallback
        return located if located is not None else periods[0]

    @staticmethod
    def clamp(periods, day):
        """Answer as the SHIPPED rule does, over a bare period sequence.

        :meth:`~app.services.pay_calendar.PayCalendar.filing_period` cannot be
        asked these shapes -- a calendar DERIVES its periods from paydays, so
        it tiles and can hold neither a hole nor an overlap.  This composes the
        two shipped pieces that method is built from
        (:func:`~app.services.pay_calendar.latest_started_period` plus the
        clamp to the earliest), so the rule under test is production code and
        not a second transcription.

        Args:
            periods: The periods to answer over, in any order.
            day: The date to file.

        Returns:
            The :class:`~app.services.pay_calendar.DerivedPeriod` the clamp
            chooses.
        """
        by_date = tuple(sorted(periods, key=lambda p: p.start_date))
        located = latest_started_period(by_date, day)
        return located if located is not None else by_date[0]

    @pytest.mark.parametrize(
        "name,paydays,cadence", MATERIALISED_SHAPES,
        ids=[s[0][:40] for s in MATERIALISED_SHAPES],
    )
    def test_the_two_rules_agree_on_every_day_of_every_shape(
        self, name, paydays, cadence,
    ):
        """One clamp replaces three branches over two functions.

        Over MATERIALISED shapes only, and the scope is the honest one:
        the chain being deleted reads ``PayPeriod`` ORM rows, every one of
        which is saved, so it has no behaviour over an unsaved candidate to
        be equivalent TO.  Where the calendar holds one the new rule
        deliberately differs -- it skips it, because the answer feeds a
        ``NOT NULL`` foreign key.
        """
        cal = calendar(paydays, cadence)
        day = cal.opening_bound() - timedelta(days=40)
        end = cal.horizon() + timedelta(days=200)
        while day <= end:
            assert cal.filing_period(day) == self.chain(cal.periods, day), f"{name} {day}"
            day += timedelta(days=1)

    def test_the_comparison_can_fail(self):
        """The firing control: the old chain and a WRONG rule must not agree.

        Without this the test above would pass over any rule that happened to
        equal the transcription, including a transcription that had drifted.
        """
        cal = calendar()
        beyond = cal.horizon() + timedelta(days=1)
        assert self.chain(cal.periods, beyond) is cal.periods[-1]
        assert cal.periods[0] != self.chain(cal.periods, beyond)

    def test_filing_never_returns_an_unsaved_or_projected_period(self):
        """A ``NOT NULL`` foreign key cannot point at ``period_id = None``.

        ``WITH_UNSAVED`` is the shape that made this fire.  Before an
        adversarial review of this step, ``filing_period`` searched every
        payday and returned the unsaved one -- on the ordinary containment path
        as well as the clamp -- because "not a projection" was mistaken for
        "saved".
        """
        for paydays in (BIWEEKLY, OFF_CADENCE, WITH_UNSAVED):
            cal = calendar(paydays)
            for offset in (-500, 0, 5, 400, 5000):
                filed = cal.filing_period(
                    cal.opening_bound() + timedelta(days=offset),
                )
                assert filed.period_id is not None, (paydays, offset)

    def test_filing_raises_when_every_payday_is_an_unsaved_candidate(self):
        """There is no id to point at, so there is no safe value to invent."""
        cal = calendar([(None, date(2026, 1, 2)), (None, date(2026, 1, 16))])
        with pytest.raises(PayCalendarError, match="no materialised pay period"):
            cal.filing_period(date(2026, 1, 5))

    def test_filing_on_an_empty_calendar_raises_rather_than_guessing(self):
        """The companion role holds no paydays, and production has one."""
        empty = PayCalendar.from_paydays([], eras_of([], 14), user_id=2, history_opens_on=None)
        with pytest.raises(PayCalendarError, match="no materialised pay period"):
            empty.filing_period(date(2026, 1, 1))

    # ---- the shapes a calendar CANNOT hold ---------------------------

    #: STORED-style period rows: a hole, two holes, an overlap, a stored end
    #: far past the cadence, and index order disagreeing with date order.  A
    #: :class:`PayCalendar` can express none of them -- it derives its periods
    #: from paydays, so they tile -- which is why the equivalence over these
    #: shapes had lived only in the session probe that drove the 2026-08-10
    #: ruling, an artifact outside the repository.  Built as
    #: :class:`~app.services.pay_calendar.DerivedPeriod` values by hand,
    #: bypassing the derivation on purpose: the point is to feed both rules a
    #: schedule the DELETED chain could receive from ``budget.pay_periods`` and
    #: the new one never builds.
    STORED_SHAPES = [
        (
            "a 14-day hole -- the P27 shape",
            [(1, 0, date(2026, 1, 2), date(2026, 1, 15)),
             (2, 1, date(2026, 1, 30), date(2026, 2, 12))],
        ),
        (
            "two holes",
            [(1, 0, date(2026, 1, 2), date(2026, 1, 15)),
             (2, 1, date(2026, 2, 1), date(2026, 2, 14)),
             (3, 2, date(2026, 3, 1), date(2026, 3, 14))],
        ),
        (
            "an overlap -- a stored end past the next payday",
            [(1, 0, date(2026, 1, 2), date(2026, 1, 20)),
             (2, 1, date(2026, 1, 16), date(2026, 1, 29))],
        ),
        (
            "a shared boundary day -- the pair BA-04 cannot see",
            [(1, 0, date(2026, 1, 2), date(2026, 1, 15)),
             (2, 1, date(2026, 1, 15), date(2026, 1, 28))],
        ),
        (
            "a stored end 400 days past the cadence",
            [(1, 0, date(2026, 1, 2), date(2027, 3, 1)),
             (2, 1, date(2027, 3, 2), date(2027, 3, 15))],
        ),
    ]

    @staticmethod
    def _rows(spec):
        """Build stored-style periods from ``(id, index, start, end)`` tuples.

        Args:
            spec: The tuples, in the index order the old loader returned.

        Returns:
            A list of :class:`~app.services.pay_calendar.DerivedPeriod`.
        """
        return [
            DerivedPeriod(
                period_id=pid, period_index=idx, start_date=start,
                end_date=end, end_is_projected=False,
            )
            for pid, idx, start, end in spec
        ]

    @pytest.mark.parametrize(
        "name,spec", STORED_SHAPES, ids=[s[0][:40] for s in STORED_SHAPES],
    )
    def test_the_two_rules_agree_over_shapes_a_calendar_cannot_hold(
        self, name, spec,
    ):
        """A hole, an overlap and a runaway end are all invisible to the clamp.

        **This is the half of the equivalence the suite could not previously
        state**, and its absence was the load-bearing gap: the ruling's
        gapped evidence lived in a session probe nobody could re-run, while the
        docstrings cited it as proof.  A hole is what plan row **P27** is
        about, and it is the reason the arc's four OTHER cutover leaves wait on
        ``balance:X-ad`` and ``C3``.  C2-d is exempt because the clamp asks
        which period most recently OPENED, and a hole changes only which period
        a day is INSIDE.

        Every day from 60 before the first payday to 60 past the last stored
        end, so both fallback branches and the pre-schedule clamp are crossed.
        """
        rows = self._rows(spec)
        day = min(p.start_date for p in rows) - timedelta(days=60)
        end = max(p.end_date for p in rows) + timedelta(days=60)
        while day <= end:
            assert self.clamp(rows, day) == self.chain(rows, day), f"{name} {day}"
            day += timedelta(days=1)

    def test_index_order_disagreeing_with_date_order_is_the_one_divergence(self):
        """The precondition, stated as the counterexample that violates it.

        The two rules are equal on a schedule that is non-overlapping AND
        index-ordered by date.  Both halves matter, and an earlier draft of this
        step's prose named only the first.  Here the stored ordinals run
        BACKWARDS against the dates: the old chain's last resort is
        ``periods[0]`` -- lowest INDEX -- while the clamp takes the earliest
        DATE, so every day below both paydays parts them.

        Unreachable today, and the citation matters more than the reachability:
        ``pay_period_service`` holds the property with the batch guard
        ``_reject_overlapping_batch`` plus a tail-append at ``max_index + 1``,
        and **plan step C3 deletes the first of those**.  That is safe only
        because the chain needing it dies at C2-d -- which is a claim C3 must
        not have to rediscover.
        """
        rows = self._rows([
            (1, 0, date(2026, 3, 1), date(2026, 3, 14)),
            (2, 1, date(2026, 1, 2), date(2026, 1, 15)),
        ])
        below = date(2025, 12, 1)
        # The chain falls to periods[0], the row with the LOWEST index, whose
        # payday is the LATER of the two; the clamp takes the earlier payday.
        assert self.chain(rows, below).period_id == 1
        assert self.clamp(rows, below).period_id == 2
        # And they agree everywhere the two orders happen to coincide -- inside
        # each period, which is the containment branch.
        for inside in (date(2026, 1, 8), date(2026, 3, 8)):
            assert self.chain(rows, inside) == self.clamp(rows, inside)


class TestTheTwoOrderingSearchesAreMirrors:
    """``on_or_after`` and ``on_or_before`` bracket any day."""

    def test_on_or_before_is_the_missing_mirror(self):
        """Three modules open-coded this; one of them as a scan with fallbacks."""
        cal = calendar()
        assert cal.period_starting_on_or_before(date(2026, 1, 15)) is cal.periods[0]
        assert cal.period_starting_on_or_before(date(2026, 1, 16)) is cal.periods[1]
        assert cal.period_starting_on_or_before(date(2025, 1, 1)) is None

    def test_on_or_after_answers_the_next_paycheck(self):
        """The half the recurrence placement axis already used."""
        cal = calendar()
        assert cal.period_starting_on_or_after(date(2026, 1, 3)) is cal.periods[1]
        assert cal.period_starting_on_or_after(date(2026, 1, 16)) is cal.periods[1]
        assert cal.period_starting_on_or_after(date(2030, 1, 1)) is None

    def test_they_bracket_every_day_inside_the_schedule(self):
        """A day is between the paycheck that opened and the one that follows."""
        cal = calendar()
        day = cal.opening_bound()
        while day <= cal.horizon():
            before = cal.period_starting_on_or_before(day)
            after = cal.period_starting_on_or_after(day)
            assert before is not None
            assert before.start_date <= day
            if after is not None:
                assert after.start_date >= day
                assert after.period_index - before.period_index in (0, 1)
            day += timedelta(days=1)

    def test_on_or_before_and_containment_differ_only_past_the_horizon(self):
        """Where they differ is exactly where P6's implementations disagreed."""
        cal = calendar()
        day = cal.opening_bound()
        while day <= cal.horizon():
            assert cal.period_containing(day) is cal.period_starting_on_or_before(day)
            day += timedelta(days=1)
        beyond = cal.horizon() + timedelta(days=1)
        assert cal.period_containing(beyond) is None
        assert cal.period_starting_on_or_before(beyond) is cal.periods[-1]


class TestPeriodStartingAfter:
    """The STRICT pair, which plan step C2-f1 moved here with two deleted queries.

    ``pay_period_service.get_next_period`` asked ``period_index + 1`` and
    ``companion_service.get_previous_period`` asked ``period_index - 1`` -- one
    rule written twice, on the stored ordinal.  The assertions below are the
    ones those two carried, re-pointed at the value, plus the property their
    ordinal form could not state: on a DERIVED calendar the ordinal IS payday
    order, so stepping by index and stepping by payday cannot disagree.
    """

    def test_next_of_a_period_is_the_one_after_it(self):
        """``get_next_period(periods[N])`` was ``periods[N + 1]``; it still is."""
        cal = calendar()
        assert cal.period_starting_after(cal.periods[1].start_date) is cal.periods[2]
        assert cal.period_starting_after(cal.periods[0].start_date) is cal.periods[1]

    def test_next_of_the_last_period_is_none(self):
        """Past the last payday the schedule has not reached there yet."""
        cal = calendar()
        assert cal.period_starting_after(cal.periods[-1].start_date) is None

    def test_previous_of_the_first_period_is_none(self):
        """The mirror's end of the schedule, which the companion nav hides."""
        cal = calendar()
        assert cal.period_starting_before(cal.periods[0].start_date) is None
        assert cal.period_starting_before(cal.periods[2].start_date) is cal.periods[1]

    def test_the_two_are_inverses_across_the_whole_schedule(self):
        """Step forward then back and land where you started, at every payday.

        The property the two ordinal queries could not have: they read a
        STORED ``period_index``, so a schedule whose index order disagreed with
        its payday order would step forward into one period and back into a
        different one.  Here the ordinal is derived from payday order, so the
        round trip is closed by construction -- this asserts it rather than
        assuming it.
        """
        cal = calendar()
        for period in cal.periods[:-1]:
            forward = cal.period_starting_after(period.start_date)
            assert forward is not None
            assert cal.period_starting_before(forward.start_date) is period

    def test_strict_is_what_separates_them_from_the_inclusive_pair(self):
        """A period's own payday is excluded -- the off-by-one five callers shared.

        ``period_starting_on_or_after(payday)`` answers that period ITSELF, so
        a caller that reached for the inclusive search to mean "the next one"
        would file a credit-card payback in the very period it pays back.
        """
        cal = calendar()
        payday = cal.periods[1].start_date
        assert cal.period_starting_on_or_after(payday) is cal.periods[1]
        assert cal.period_starting_after(payday) is cal.periods[2]
        assert cal.period_starting_on_or_before(payday) is cal.periods[1]
        assert cal.period_starting_before(payday) is cal.periods[0]

    def test_they_SKIP_an_unsaved_candidate(self):
        """The materialisation filter, which is what makes the FK write safe.

        ``create_cc_payback_transaction`` writes this answer's ``period_id``
        into ``transactions.pay_period_id``, which is ``NOT NULL``, with no
        guard of its own -- because the SEARCH cannot answer a period that has
        none.  A projection is not the risk (these never project); the risk is
        the other way ``period_id`` is ``None``, an unsaved candidate, which
        ``derive_periods`` accepts by design and which plan step C3's writer
        builds.  ``WITH_INTERIOR_UNSAVED`` puts one BETWEEN two saved paydays,
        which is the position a head-or-tail shape cannot test.

        The INCLUSIVE pair is the control: it still answers the candidate, so
        this pins the filter rather than the calendar's contents.
        """
        cal = PayCalendar.from_paydays(WITH_INTERIOR_UNSAVED, eras_of(WITH_INTERIOR_UNSAVED, 14), user_id=1, history_opens_on=None)
        candidate = cal.periods[1]
        assert candidate.period_id is None

        after = cal.period_starting_after(cal.periods[0].start_date)
        assert after is cal.periods[2]
        assert after.period_id == 12

        before = cal.period_starting_before(cal.periods[2].start_date)
        assert before is cal.periods[0]
        assert before.period_id == 10

        # The control: the inclusive searches are unfiltered and unchanged,
        # which is what the recurrence engine reads.
        assert cal.period_starting_on_or_after(candidate.start_date) is candidate
        assert cal.period_starting_on_or_before(candidate.start_date) is candidate

    def test_no_materialised_period_at_all_answers_none(self):
        """Every payday an unsaved candidate leaves nothing to answer with."""
        cal = PayCalendar.from_paydays([(None, date(2026, 1, 2)), (None, date(2026, 1, 16))], eras_of([(None, date(2026, 1, 2)), (None, date(2026, 1, 16))], 14), user_id=1,
            history_opens_on=None,
        )
        assert cal.period_starting_after(date(2026, 1, 2)) is None
        assert cal.period_starting_before(date(2026, 1, 16)) is None

    def test_a_day_before_the_first_payday_answers_the_first_period(self):
        """The forward search's other end, which the deleted query never reached.

        ``get_next_period`` took a PERIOD, so it could not be asked about a day
        below the schedule at all; the calendar can, and the answer is the
        opening paycheck rather than ``None``.
        """
        cal = calendar()
        assert cal.period_starting_after(date(2020, 1, 1)) is cal.periods[0]
        assert cal.period_starting_before(date(2020, 1, 1)) is None

    def test_they_answer_off_cadence_from_a_day_inside_a_period(self):
        """Asked mid-period rather than on a payday, on an irregular schedule.

        OFF_CADENCE on purpose: the searches key on ``start_date``, so a
        schedule whose paydays are one cadence apart cannot distinguish "the
        period after this payday" from "the period one cadence later".
        """
        cal = PayCalendar.from_paydays(OFF_CADENCE, eras_of(OFF_CADENCE, 14), user_id=1, history_opens_on=None)
        mid = cal.periods[1].start_date + timedelta(days=3)
        assert cal.period_starting_after(mid) is cal.periods[2]
        assert cal.period_starting_before(mid) is cal.periods[1]
