"""What the value is: periods derived from the paydays it stores, never supplied or reassigned;
equality on its facts, the history bound among them; a saved span tiled with no hole; an empty
calendar's bounds and a horizon the projection does not move; and the one period shape every
consumer reads, saved or projected.
"""

from datetime import date, timedelta

import pytest

from app.services.pay_calendar import DerivedPeriod, PayCalendar, PayCalendarError

from tests._empty import EMPTY_TUPLE
from tests._test_helpers import eras_of

from ._helpers import BIWEEKLY, SHAPES, calendar, calendar_over


class TestThePeriodsAreDerivedAndCannotBeSuppliedOrChanged:
    """The value stores the paydays and derives everything else."""

    def test_periods_are_not_an_init_argument(self):
        """Supplying periods is refused, so no caller can plant a hole.

        The whole tiling argument rests on the periods coming from the
        derivation.  If they could be passed in, every invariant this package
        asserts would be a claim about a well-behaved caller.  Every other
        argument is given as the constructor takes it, so ``periods`` is what
        is refused.
        """
        stated = {
            "user_id": 1, "paydays": (), "eras": eras_of(BIWEEKLY, 14),
            "history_opens_on": None,
        }
        assert PayCalendar(**stated).periods == EMPTY_TUPLE
        pytest.raises(TypeError, PayCalendar, **stated, periods=()).match("'periods'")

    def test_the_value_is_frozen(self):
        """A derived value that could be reassigned would need a reconciler."""
        cal = calendar()
        with pytest.raises(AttributeError):
            cal.periods = ()

    def test_paydays_are_canonicalised_so_input_order_does_not_leak(self):
        """One payday SET is one value, whatever order it arrived in.

        The firing control for a real defect: before ``__post_init__``
        rewrote ``paydays`` off the derivation, these two compared UNEQUAL
        while every answer they gave was identical.
        """
        forward = calendar(BIWEEKLY)
        backward = calendar(list(reversed(BIWEEKLY)))
        assert forward == backward
        assert forward.paydays == backward.paydays == tuple(BIWEEKLY)

    def test_equality_is_on_the_facts(self):
        """Owner and cadence are facts; changing either is a different calendar."""
        assert calendar() != calendar(user_id=2)
        assert calendar() != calendar(cadence=15)

    def test_a_bad_payday_set_is_refused_at_construction(self):
        """Validation happens once, where the fact enters."""
        with pytest.raises(PayCalendarError):
            calendar([(1, date(2026, 1, 2)), (2, date(2026, 1, 2))])


class TestThePeriodsTile:
    """``[opening_bound(), horizon()]`` is covered once, with no hole."""

    @pytest.mark.parametrize(
        "name,paydays,eras", SHAPES, ids=[s[0][:40] for s in SHAPES],
    )
    def test_every_day_in_the_saved_span_has_exactly_one_period(
        self, name, paydays, eras,
    ):
        """Consecutive paydays define adjacent intervals, by construction.

        This is what made the recurrence arc's ``PeriodCalendar.__post_init__``
        refusals -- an overlapping or reversed schedule -- unconstructible here
        rather than merely unchecked; plan step **C2-b2** then deleted that
        class, so this assertion is what the property rests on now.  A fence
        whose subject went, followed by the fence.
        """
        cal = calendar_over(paydays, eras)
        day = cal.opening_bound()
        while day <= cal.horizon():
            covering = [
                period for period in cal.periods
                if period.start_date <= day <= period.end_date
            ]
            assert len(covering) == 1, f"{name}: {day} covered by {len(covering)}"
            day += timedelta(days=1)

    def test_a_gap_between_paydays_is_absorbed_not_left_as_a_hole(self):
        """The state five runtime fences police is not expressible here.

        Paydays 2026-01-02, 01-16 then a jump to 02-20 -- a five-day hole under
        the STORED model, where ``end_date`` would sit at 01-29 and nothing
        would cover 01-30..02-19.  Derived, the second period simply runs to
        the day before the next payday.
        """
        cal = calendar(
            [(1, date(2026, 1, 2)), (2, date(2026, 1, 16)), (3, date(2026, 2, 20))],
        )
        assert cal.periods[1].end_date == date(2026, 2, 19)
        for day in (date(2026, 1, 30), date(2026, 2, 19)):
            assert cal.period_containing(day) is cal.periods[1]


class TestTheRemainingLookupsMovedIntact:
    """What the recurrence arc's calendar already answered, unchanged."""

    def test_the_bounds_of_an_empty_calendar_are_none_not_an_error(self):
        """The companion role, which by design holds no paydays of its own."""
        empty = PayCalendar.from_paydays([], eras_of([], 14), user_id=2, history_opens_on=None)
        assert empty.opening_bound() is None
        assert empty.horizon() is None
        assert empty.period_containing(date(2026, 1, 1)) is None
        assert empty.span_containing(date(2026, 1, 1)) is None

    def test_the_horizon_is_the_saved_end_and_does_not_move_with_the_projection(self):
        """The recurrence engine bounds generation by it to tell hole from "not yet"."""
        cal = calendar()
        assert cal.horizon() == date(2026, 2, 26)
        cal.span_containing(date(2030, 1, 1))
        assert cal.horizon() == date(2026, 2, 26)


class TestTheHistoryBoundIsAFactOfTheCALENDAR:
    """Plan step **balance:X-bh-2**: the second bound the rhythm is read to.

    The value carries ``history_opens_on`` rather than taking it at each
    question, for the reason it carries ``cadence_days``: the paydays and the
    bounds on them are one owner's one rhythm.  What that buys is graded here;
    what the bound DOES is graded in ``test_pay_calendar_rhythm.py``.

    *This class replaced ``TestEarliestStartInMonthIsWhatMonthlyFirstAsks``,
    whose subject the same step deleted as unreached in ``app/`` (ledger row
    **N-396**).  Its five cases were not dropped: they moved to
    ``test_pay_calendar_rhythm.py::TestSavedPaydaysInMonthThrough``, the
    producer that answers the same question over the same set.*
    """

    def test_it_is_carried_and_read_back(self):
        """The fact the loader threads is the fact the rhythm reads."""
        stated = date(2020, 6, 1)

        assert calendar().history_opens_on is None
        assert PayCalendar.from_paydays(
            BIWEEKLY, eras_of(BIWEEKLY, 14), user_id=1, history_opens_on=stated,
        ).history_opens_on == stated

    def test_two_calendars_differing_only_in_it_are_not_equal(self):
        """It is a FACT, so it is compared, and the derivation is not.

        ``periods`` is excluded from equality because it is derived; this is
        an input, and two owners with the same paydays and different stated
        histories are answered differently by the engine.  Equality that
        ignored it would let a memo hand back the wrong one.
        """
        unbounded = PayCalendar.from_paydays(
            BIWEEKLY, eras_of(BIWEEKLY, 14), user_id=1, history_opens_on=None,
        )
        bounded = PayCalendar.from_paydays(
            BIWEEKLY, eras_of(BIWEEKLY, 14), user_id=1, history_opens_on=date(2026, 1, 2),
        )

        assert unbounded != bounded
        assert unbounded.periods == bounded.periods

    def test_the_constructor_requires_it(self):
        """No default, because ``None`` is a real answer as well as an easy one.

        A defaulted argument would let a calendar claim an unbounded rhythm
        its owner never stated -- a wrong figure rather than an error, which
        is the expensive direction.  The rule is graded here rather than
        trusted, because the whole point is that forgetting it must not be
        possible.
        """
        pytest.raises(
            TypeError, PayCalendar.from_paydays, BIWEEKLY, eras_of(BIWEEKLY, 14), user_id=1,
        ).match("'history_opens_on'")


class TestTheDerivedPeriodContract:
    """What every consumer reads off the value."""

    def test_exactly_one_saved_period_reports_a_projected_end(self):
        """C1's flag, unchanged: the last one, and only when there is one."""
        cal = calendar()
        assert [period.end_is_projected for period in cal.periods] == [
            False, False, False, True,
        ]
        assert PayCalendar.from_paydays(
            [], eras_of([], 14), 1, history_opens_on=None,
        ).periods == EMPTY_TUPLE

    def test_a_projected_span_is_a_derived_period_like_any_other(self):
        """One shape for saved and projected, discriminated only by ``period_id``."""
        span = calendar().span_containing(date(2027, 1, 1))
        assert isinstance(span, DerivedPeriod)
        assert span.period_id is None
