"""What one period answers about its own span: covers, the inclusive containment test asked of a
period already held; attribution_day, the budget clamp that lands an item inside its own
period's span; and label, naming the derived span rather than a stored column.
"""

from datetime import date, timedelta

import pytest

from ._helpers import OFF_CADENCE, WITH_UNSAVED, SHAPES, calendar


class TestTheContainmentRuleOnOnePeriod:
    """Pin ``DerivedPeriod.covers``, the one-period span test (**C4-a-3**).

    Ruled at **R-PC31** and landed with plan step C4-a-3 for the three sites
    that open-coded ``start_date <= day <= end_date``: the purchase-date
    warning (``entry_service._sums.entry_list_view``), the recurrence engine's
    base-month scan (``recurrence.compute_due_date``) and this
    package's own ``_searches.containing_index``.

    **The five point cases below came from
    ``entry_service.check_purchase_date_in_period``**, which this method
    replaced and which was DELETED with the ORM read it made: it asked
    ``transaction.pay_period`` for the STORED ``end_date`` plan step C4-c
    drops.  They assert exactly what they asserted there -- inside, before,
    after, on the payday, on the last covered day -- against the DERIVED span
    rather than the column, which is the whole of the move.

    The class does not stop at those five, because five point assertions on
    one biweekly shape cannot say the rule holds for the one-day period, the
    long stretch or the cadence-projected end.  The sweep at the bottom does.
    """

    def test_a_day_inside_the_period_is_covered(self):
        """The ordinary answer: a purchase made mid-paycheck is in period."""
        period = calendar().periods[0]

        assert period.start_date == date(2026, 1, 2)
        assert period.end_date == date(2026, 1, 15)
        assert period.covers(date(2026, 1, 5)) is True

    def test_a_day_BEFORE_the_payday_is_not_covered(self):
        """The lower bound excludes, so the previous paycheck keeps its days."""
        assert calendar().periods[0].covers(date(2025, 12, 31)) is False

    def test_a_day_AFTER_the_last_covered_day_is_not_covered(self):
        """The upper bound excludes, so the next paycheck keeps its days."""
        assert calendar().periods[0].covers(date(2026, 1, 20)) is False

    def test_BOTH_boundary_days_are_covered(self):
        """Inclusive at both ends -- the payday and the day before the next.

        Writing the rule out twice is how a chained comparison comes to carry
        ``<`` on one end, so both ends are asserted rather than one.
        """
        period = calendar().periods[0]

        assert period.covers(date(2026, 1, 2)) is True
        assert period.covers(date(2026, 1, 15)) is True

    def test_the_PROJECTED_last_period_answers_on_its_projected_end(self):
        """The last period's end comes from the cadence, and it still bounds.

        A consumer holding one period cannot tell a fact-derived end from a
        cadence-projected one, which is why this method does not ask: a
        purchase is in or out of its own paycheck's span either way.
        """
        cal = calendar()
        last = cal.periods[-1]

        assert last.end_is_projected is True
        assert last.covers(last.end_date) is True
        assert last.covers(last.end_date + timedelta(days=1)) is False

    def test_it_does_NOT_ask_whether_the_period_is_SAVED(self):
        """An unsaved candidate covers its span; the SEARCH still skips it.

        The two questions are different and this pins the difference rather
        than leaving the search's filter to look like part of the containment
        rule.  ``period_containing`` answers a period a ``NOT NULL``
        ``pay_period_id`` can point at, so it filters to the materialised
        subset first (plan step C2-f2b); ``covers`` is asked OF a period a
        caller is already holding and answers about its span alone.
        """
        cal = calendar(WITH_UNSAVED)
        candidate = next(p for p in cal.periods if p.period_id is None)

        assert candidate.covers(candidate.start_date) is True
        assert cal.period_containing(candidate.start_date) is None

    @pytest.mark.parametrize(
        "name,paydays,cadence", SHAPES, ids=[s[0][:40] for s in SHAPES],
    )
    def test_it_equals_the_predicate_it_replaced_on_every_day_of_every_shape(
        self, name, paydays, cadence,
    ):
        """The method and the open-coded pair agree, day by day, everywhere.

        ``TestTheFilingRuleEqualsTheChainItDeletes``' shape (in
        ``test_which_period_holds_a_day.py``), one rule smaller:
        the expectation is the comparison the three retired sites wrote out,
        SPELLED HERE, so the two sides come from two places.  That matters
        because the arm a reader would reach for first cannot work --
        ``_searches.containing_index`` now DELEGATES to this method, so an
        assertion that the search and ``covers`` agree has one producer behind
        both sides and stays green through any mutation of the rule (measured:
        flipping the upper bound to ``<`` left exactly that arm passing).

        Walked from a fortnight below the opening payday to a fortnight past
        the horizon, over every shape the payday model can express, so the
        one-day period and the cadence-projected last end are both in range.
        """
        cal = calendar(paydays, cadence)
        first = min(day for _pid, day in paydays)
        last = max(period.end_date for period in cal.periods)

        day = first - timedelta(days=14)
        while day <= last + timedelta(days=14):
            for period in cal.periods:
                expected = period.start_date <= day <= period.end_date
                assert period.covers(day) is expected, (
                    f"{name}: period {period.period_index} "
                    f"({period.start_date}..{period.end_date}) answered "
                    f"{period.covers(day)} for {day}"
                )
            day += timedelta(days=1)


class TestTheAttributionClamp:
    """Pin the shared BUDGET-attribution rule (plan step **C4-a-2**).

    ``DerivedPeriod.attribution_day`` is the one rule the calendar's day cells,
    the balance seam's planned tier and the reconcile panel's offer bound all
    use, so no two of them can place one row on different days.  An item lands
    on its ``due_date`` (fallback: the period's ``start_date``), clamped into
    the period's inclusive span so a period's flows always sum by its
    ``end_date`` -- the calendar/grid reconciliation invariant.

    **It was ``utils.dates.attribution_date(preferred, start, end)`` and these
    cases came with it**, unchanged in what they assert and rewritten to ask
    the period rather than to pass its two dates.  That is the whole point of
    the move: the three-argument form let a caller pair one period's item with
    another period's bounds, which is not a crash but a row rendered on the
    wrong day.  The pairing is asserted directly below rather than left as
    prose, since the signature is now the only thing enforcing it.

    Asserted on the SPAN a calendar derives, never on a hand-built pair: the
    projected last period is included for exactly that reason -- its end comes
    from the cadence rather than from a following payday, and a consumer
    holding one cannot tell the difference.
    """

    def test_a_due_date_inside_the_period_is_the_landing_day_verbatim(self):
        """No clamp applies, so the item lands where it is dated."""
        period = calendar().periods[0]

        assert period.start_date == date(2026, 1, 2)
        assert period.end_date == date(2026, 1, 15)
        assert period.attribution_day(date(2026, 1, 6)) == date(2026, 1, 6)

    def test_no_due_date_falls_back_to_the_PAYDAY(self):
        """A row with no ``due_date`` is budgeted on the day money arrived."""
        period = calendar().periods[0]

        assert period.attribution_day(None) == date(2026, 1, 2)

    def test_a_due_date_BEFORE_the_period_clamps_up_to_the_payday(self):
        """A stray early date does not escape onto the previous paycheck.

        The recurrence engine can date a row just outside its own period's
        range; pulling it back is what keeps that period's running balance
        summing to the period-end figure the grid shows.
        """
        period = calendar().periods[1]

        assert period.start_date == date(2026, 1, 16)
        assert period.attribution_day(date(2026, 1, 9)) == date(2026, 1, 16)

    def test_a_due_date_AFTER_the_period_clamps_down_to_its_last_day(self):
        """The same rule at the other boundary, which is the load-bearing one.

        Every contributing item must fall on or before ``end_date`` or the
        period's daily sum stops equalling its period-end balance.
        """
        period = calendar().periods[1]

        assert period.end_date == date(2026, 1, 29)
        assert period.attribution_day(date(2026, 2, 4)) == date(2026, 1, 29)

    def test_both_boundary_days_are_THEMSELVES_valid_landing_days(self):
        """The clamp is inclusive at both ends, so neither boundary moves."""
        period = calendar().periods[1]

        assert period.attribution_day(date(2026, 1, 16)) == date(2026, 1, 16)
        assert period.attribution_day(date(2026, 1, 29)) == date(2026, 1, 29)

    def test_the_PROJECTED_last_period_clamps_to_its_projected_end(self):
        """A cadence-derived end bounds the clamp as a fact-derived one does.

        The one span whose end no payday dictates, and the one a caller reading
        ``pay_periods.end_date`` would have answered differently the moment the
        stored cadence moved (plan finding **P12**).
        """
        period = calendar().periods[-1]

        assert period.end_is_projected is True
        assert period.end_date == date(2026, 2, 26)
        assert period.attribution_day(date(2026, 3, 20)) == date(2026, 2, 26)

    def test_the_SPAN_it_clamps_against_is_THIS_periods_and_no_other(self):
        """The mis-pairing the deleted three-argument signature allowed.

        One date, asked of three adjacent periods of one calendar, answers
        three different days -- and each answer is inside the period that was
        asked.  A caller that could supply the bounds separately could produce
        the WRONG one of these with no error, which is why the rule moved onto
        the value that carries the span.
        """
        cal = calendar()
        stray = date(2026, 1, 20)

        assert cal.periods[0].attribution_day(stray) == date(2026, 1, 15)
        assert cal.periods[1].attribution_day(stray) == date(2026, 1, 20)
        assert cal.periods[2].attribution_day(stray) == date(2026, 1, 30)


class TestTheLabelIsTheDERIVEDSpan:
    """``DerivedPeriod.label`` names the span this value derives, not a column.

    Pay-calendar plan step **C4-a-5**, and the reason it is graded on an
    OFF-CADENCE shape: on a contiguous biweekly schedule ``lead(start) - 1``
    and ``start + cadence - 1`` agree, so a label asserted there passes against
    the stored-column reader this step deletes.  ``OFF_CADENCE``'s second
    period is the shape that tells them apart.

    The FORMAT itself is ``utils.dates.pay_period_label``'s and is graded in
    ``tests/test_utils/test_dates.py``; what is graded here is which two dates
    reach it.
    """

    def test_the_end_is_the_next_paydays_eve_not_the_cadence_projection(self):
        """The middle period of ``OFF_CADENCE``, where the two rules differ.

        Paydays 01-02, 01-16, 01-20 at a 14-day cadence.  The second period
        ends 01-19 -- the day before the NEXT payday -- where a cadence
        projection off its own start would say 01-29.  The label carries the
        first.
        """
        cal = calendar(paydays=OFF_CADENCE)

        assert cal.periods[1].label == "01/16 - 01/19"
        assert cal.periods[1].label != "01/16 - 01/29"

    def test_the_LAST_periods_label_follows_its_projection(self):
        """The one end that IS a projection, so the label moves with it.

        The last period has no RECORDED next payday, so its end is the day
        before the PROJECTED one and :attr:`end_is_projected` says so.
        Asserted because it is the end the STORED column disagreed with most
        often -- plan findings **P12** and **P28** both move this one and only
        this one.  *It read ``start + cadence - 1`` until plan step
        ``pay_calendar:C14-c`` made both ends one rule; the VALUE asserted
        below is unchanged, because a projected payday is displaced only once
        ``C14-e`` turns the convention on.*  Plan step ``C17-b-2`` then moved
        it: the era's grid from 01-02 pays 01-16 and 01-30, the 01-20 record
        is the 01-16 paycheck paid four days late, and the period runs to the
        day before 01-30 rather than one cadence past 01-20.
        """
        cal = calendar(paydays=OFF_CADENCE)

        assert cal.periods[-1].end_is_projected is True
        assert cal.periods[-1].label == "01/20 - 01/29"

    def test_a_period_straddling_a_year_carries_the_year(self):
        """The shared rule reaches this type too, not just the format string."""
        cal = calendar(
            paydays=((1, date(2026, 12, 26)), (2, date(2027, 1, 9))),
        )

        assert cal.periods[0].label == "12/26/26 - 01/08/27"
