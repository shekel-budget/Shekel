"""
Shekel Budget App -- where a line starts and ends once the paydays move

``pay_period_lines.restated`` over calendars built from plain paydays, for the shapes the
page cannot reach cheaply (step#5216, its task#5692): a rhythm counted by the month, a line
already over, a schedule wiped whole, and the payroll line of a paycheck, which has no rows.
What a rebuild does to the bills themselves is
``tests/test_routes/test_a_pay_rebuild_keeps_each_bill.py``.
"""

from dataclasses import replace
from datetime import date

import pytest

from app.enums import BusinessDayShiftEnum, PaycheckLineKindEnum
from app.services import pay_period_admin
from app.services.pay_calendar import PayCalendar
from app.services.pay_period_lines import EnvelopesMoved, restated
from app.services.pay_rhythm import Era, FixedDays, Monthly, Rhythm, SemiMonthly
from app.services.payday_move import PaydayMove
from app.services.recurrence import NEVER_ENDS, DueOn, EndsOnDate, recurrence_spec
from app.utils.leftover import EnvelopePaychecks, EnvelopeTurn
from tests._test_helpers import (
    freeze_today,
    make_cadence_rule,
    make_expense_template,
    make_flat_paycheck_line,
    make_salary_profile,
    rhythm_of,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD

_NONE = BusinessDayShiftEnum.NONE
_PRIOR = BusinessDayShiftEnum.PRIOR

_JUN_15 = date(2026, 6, 15)
_JUL_15 = date(2026, 7, 15)
_AUG_15 = date(2026, 8, 15)


def _calendar(spec, paydays, *eras, started=None):
    """*spec*'s owner's calendar: *paydays* saved, on *eras*' ``(from, cadence, shift)``.

    *started* is the day they say their paychecks started, or ``None`` where they do not.
    """
    return PayCalendar.from_paydays(
        paydays=list(enumerate(paydays, start=1)),
        eras=tuple(
            Era(effective_from=day, rhythm=Rhythm(cadence=cadence, shift=shift))
            for day, cadence, shift in eras
        ),
        user_id=spec.user_id, history_opens_on=started,
    )


@pytest.fixture(name="every_paycheck")
def _every_paycheck(app, db, seed_user, seed_periods):  # pylint: disable=unused-argument
    """The stored spec of an every-paycheck bill, for a case to date as it needs.

    Pylint: ``unused-argument`` -- *seed_periods* is asked for only so the paychecks exist.
    """
    with app.app_context():
        return recurrence_spec(
            make_expense_template(db.session, seed_user).recurrence_rule,
        )


def _starting(spec, starts_on, place, end=None):
    """*spec* first due *starts_on* at *place*, through *end* when one is given."""
    return replace(
        spec, starts_on=DueOn(starts_on), starts_at_place=place,
        end_bound=NEVER_ENDS if end is None else EndsOnDate(on=end),
    )


class TestARhythmCountedByTheMonth:
    """Paid on the 15th; June 15 is kept and the paydays from July 15 are rebuilt."""

    def _moved(self, spec, starts_on, after):
        """Where the line of *starts_on*, place 3, starts once *after* replaces the plan."""
        move = PaydayMove(
            before=_calendar(spec, [_JUN_15, _JUL_15], (_JUN_15, Monthly(15), _NONE)),
            after=after, kept=frozenset({_JUN_15}),
        )
        new = restated(_starting(spec, starts_on, 3), move)
        return new.stated_day, new.starts_at_place

    def test_a_saturday_payday_paid_before_the_weekend(self, every_paycheck):
        """Aug 15, 2026 is a Saturday: Aug 14 is that paycheck, not Sep 15."""
        after = _calendar(
            every_paycheck, [_JUN_15, _JUL_15, date(2026, 8, 14)],
            (_JUN_15, Monthly(15), _NONE), (_JUL_15, Monthly(15), _PRIOR),
        )
        assert self._moved(every_paycheck, _AUG_15, after) == (date(2026, 8, 14), 3)

    def test_another_day_of_the_month(self, every_paycheck):
        """Paid on the 20th from July: still one paycheck a month, so Aug 20's."""
        jul_20 = date(2026, 7, 20)
        after = _calendar(
            every_paycheck, [_JUN_15, jul_20],
            (_JUN_15, Monthly(15), _NONE), (jul_20, Monthly(20), _NONE),
        )
        assert self._moved(every_paycheck, _AUG_15, after) == (date(2026, 8, 20), 3)

    def test_every_two_weeks_instead(self, every_paycheck):
        """From Jul 15: Jul 15, 29, Aug 12, 26.  The first on or after Aug 15 is Aug 26.

        By position it would be Jul 29, two weeks before the bill was to start.
        """
        after = _calendar(
            every_paycheck, [_JUN_15, _JUL_15],
            (_JUN_15, Monthly(15), _NONE), (_JUL_15, FixedDays(14), _NONE),
        )
        assert self._moved(every_paycheck, _AUG_15, after) == (date(2026, 8, 26), 3)

    def test_twice_a_month_made_once(self, every_paycheck):
        """Paid the 1st and 15th, then the 15th alone: a line from Aug 1 starts Aug 15."""
        jul_1, aug_1 = date(2026, 7, 1), date(2026, 8, 1)
        move = PaydayMove(
            before=_calendar(every_paycheck, [jul_1], (jul_1, SemiMonthly((1, 15)), _NONE)),
            after=_calendar(
                every_paycheck, [jul_1, _JUL_15],
                (jul_1, SemiMonthly((1, 15)), _NONE), (_JUL_15, Monthly(15), _NONE),
            ),
            kept=frozenset({jul_1}),
        )
        new = restated(_starting(every_paycheck, aug_1, 3), move)
        assert (new.stated_day, new.starts_at_place) == (_AUG_15, 3)


class TestALineWithNothingToMove:
    """A line no new payday is about is stored as it was."""

    def test_one_already_over(self, every_paycheck):
        """Jan 2 through Jan 20 is two bills, both on kept paydays."""
        before = _calendar(
            every_paycheck,
            [date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30)],
            (date(2026, 1, 2), FixedDays(14), _NONE),
        )
        after = _calendar(
            every_paycheck,
            [date(2026, 1, 2), date(2026, 1, 16), date(2026, 2, 2)],
            (date(2026, 1, 2), FixedDays(14), _NONE),
            (date(2026, 2, 2), FixedDays(14), _NONE),
        )
        spec = _starting(every_paycheck, date(2026, 1, 2), 1, end=date(2026, 1, 20))
        assert restated(spec, PaydayMove(
            before=before, after=after,
            kept=frozenset({date(2026, 1, 2), date(2026, 1, 16)}),
        )) == spec


class TestALineItsEndHasStopped:
    """From Feb 13 at place 5, older bills before it, and an end before Feb 13.

    Paydays Jan 2 and 16 are kept; Jan 30 and Feb 13 are rebuilt.
    """

    def _moved(self, spec, end, *rebuilt):
        """``(start, place, end)`` once *rebuilt* are the paydays after Jan 16."""
        kept = [date(2026, 1, 2), date(2026, 1, 16)]
        first = (date(2026, 1, 2), FixedDays(14), _NONE)
        new = restated(_starting(spec, date(2026, 2, 13), 5, end=end), PaydayMove(
            before=_calendar(
                spec, [*kept, date(2026, 1, 30), date(2026, 2, 13)], first,
            ),
            after=_calendar(
                spec, [*kept, *rebuilt], first, (rebuilt[0], FixedDays(14), _NONE),
            ),
            kept=frozenset(kept),
        ))
        return new.stated_day, new.starts_at_place, new.end_bound.end_date

    def test_its_next_date_moves_and_its_end_stands(self, every_paycheck):
        """Three days later: Feb 13 is Feb 16, and it still ends Feb 5."""
        end = date(2026, 2, 5)
        assert self._moved(
            every_paycheck, end, date(2026, 2, 2), date(2026, 2, 16),
        ) == (date(2026, 2, 16), 5, end)

    def test_a_payday_moving_inside_its_end_brings_no_bill_in(self, every_paycheck):
        """Three days earlier: Feb 13 is Feb 10, inside an end of Feb 11, so it ends Feb 9."""
        assert self._moved(
            every_paycheck, date(2026, 2, 11), date(2026, 1, 27), date(2026, 2, 10),
        ) == (date(2026, 2, 10), 5, date(2026, 2, 9))


class TestAScheduleWipedWhole:
    """A reset keeps no payday and reads no old calendar."""

    @pytest.mark.parametrize("place, start", [
        # Its first bill of all: an end before it is no schedule, so it stays as stored.
        (1, date(2026, 2, 13)),
        # Older bills before it: it is over, and its next date is the new payday.
        (2, date(2026, 2, 16)),
    ])
    def test_a_start_moved_past_its_end(self, every_paycheck, place, start):
        """From Feb 13 through Feb 14, the paydays wiped and recorded from Feb 2."""
        end = date(2026, 2, 14)
        new = restated(_starting(every_paycheck, date(2026, 2, 13), place, end=end), PaydayMove(
            before=None, kept=frozenset(),
            after=_calendar(
                every_paycheck, [date(2026, 2, 2), date(2026, 2, 16)],
                (date(2026, 2, 2), FixedDays(14), _NONE),
            ),
        ))
        assert (new.stated_day, new.starts_at_place, new.end_bound.end_date) == (
            start, place, end,
        )

    @pytest.mark.parametrize("stated,stored", [
        # Before the first new payday: the owner's own date, and the line opens Feb 2.
        (date(2026, 1, 16), date(2026, 1, 16)),
        (date(2026, 2, 13), date(2026, 2, 16)),
        # Past the last recorded payday, on the plan: Feb 2, 16, Mar 2, 16.
        (date(2026, 3, 13), date(2026, 3, 16)),
    ])
    def test_the_start_is_the_first_new_payday_on_or_after_it(
        self, every_paycheck, stated, stored,
    ):
        """Its place stays the one it had."""
        move = PaydayMove(
            before=None, kept=frozenset(),
            after=_calendar(
                every_paycheck, [date(2026, 2, 2), date(2026, 2, 16)],
                (date(2026, 2, 2), FixedDays(14), _NONE),
            ),
        )
        new = restated(_starting(every_paycheck, stated, 2), move)
        assert (new.stated_day, new.starts_at_place) == (stored, 2)


class TestADayItsOwnerTyped:
    """Paydays Jan 2, 16, 30 and Feb 13, and a first due Feb 4, which Jan 30's paycheck pays.

    ``step#5216``'s task#6624: the day stands while the paycheck that takes its own one's
    place covers it, and is that paycheck's payday where it does not.
    """

    @pytest.fixture(name="due")
    def _due(self, every_paycheck):
        """The bill at place 3, first due Feb 4 unless told, through an end when given one."""
        def made(typed=date(2026, 2, 4), end=None):
            return _starting(every_paycheck, typed, 3, end=end)
        return made

    def _moved(self, spec, rebuilt, *, kept=2, is_envelope=False, turns=None):
        """``(start, place, end)`` with the paydays after the first *kept* now *rebuilt*.

        *turns* is the payday it stops being an envelope from, before and after the change.
        """
        paydays = [date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 13)]
        first = (paydays[0], FixedDays(14), _NONE)
        new = restated(spec, PaydayMove(
            before=_calendar(spec, paydays, first),
            after=_calendar(
                spec, [*paydays[:kept], *rebuilt], first, (rebuilt[0], FixedDays(14), _NONE),
            ),
            kept=frozenset(paydays[:kept]),
        ), EnvelopesMoved(*(
            EnvelopePaychecks(first=is_envelope) if day is None else EnvelopePaychecks(
                first=True, turns=(EnvelopeTurn(effective_date=day, is_envelope=False),),
            ) for day in turns or (None, None)
        )))
        return new.stated_day, new.starts_at_place, new.end_bound.end_date

    @pytest.mark.parametrize("is_envelope, end", [
        (True, date(2026, 2, 5)), (False, date(2026, 2, 3)),
    ])
    def test_an_end_between_the_payday_and_it(self, due, is_envelope, end):
        """Ended Feb 3: an envelope is due Jan 30 and goes on to Feb 5, a bill is stopped."""
        assert self._moved(
            due(end=date(2026, 2, 3)), [date(2026, 2, 5), date(2026, 2, 19)],
            is_envelope=is_envelope,
        ) == (date(2026, 2, 5), 3, end)

    @pytest.mark.parametrize("rebuilt, end, now_ends", [
        # Stopped by Feb 3: Jan 30's is a bill due Feb 4.  Read as the envelope the moved
        # change would make it, it would be due Jan 30 and go on to Feb 5.
        ([date(2026, 2, 5), date(2026, 2, 19)], date(2026, 2, 3), date(2026, 2, 3)),
        # Stopped by Feb 3 still, a bill due Feb 4 in Jan 27's paycheck too.  Read as an
        # envelope there, the change left on Jan 30, it would be due Jan 27 and end Jan 26.
        ([date(2026, 1, 27), date(2026, 2, 10)], date(2026, 2, 3), date(2026, 2, 3)),
    ])
    def test_each_calendar_is_read_with_its_own_answers(self, due, rebuilt, end, now_ends):
        """step#6852: an envelope until Jan 30's paycheck, and the change goes with it."""
        _start, place, ends = self._moved(
            due(end=end), rebuilt, turns=(date(2026, 1, 30), rebuilt[0]),
        )
        assert (place, ends) == (3, now_ends)

    def test_an_envelopes_is_still_the_rules(self, due):
        """Due Jan 30, then Feb 2, and Feb 4 again should it be made a bill."""
        assert self._moved(
            due(), [date(2026, 2, 2), date(2026, 2, 16)], is_envelope=True,
        ) == (date(2026, 2, 4), 3, None)

    @pytest.mark.parametrize("rebuilt, now_due", [
        # Feb 2 to Feb 15 covers Feb 4, and so does Jan 27 to Feb 9.
        ([date(2026, 2, 2), date(2026, 2, 16)], date(2026, 2, 4)),
        ([date(2026, 1, 27), date(2026, 2, 10)], date(2026, 2, 4)),
        # Feb 6 to Feb 19 does not, nor Jan 20 to Feb 2.
        ([date(2026, 2, 6), date(2026, 2, 20)], date(2026, 2, 6)),
        ([date(2026, 1, 20), date(2026, 2, 3)], date(2026, 1, 20)),
    ])
    def test_its_paycheck_is_rebuilt(self, due, rebuilt, now_due):
        """The payday Jan 30 became, or Feb 4 where that paycheck covers it."""
        assert self._moved(due(), rebuilt) == (now_due, 3, None)

    def test_its_paycheck_is_kept_and_cut_short(self, due):
        """Feb 13 rebuilt as Feb 3: Jan 30's paycheck ends Feb 2, so it is due Jan 30."""
        assert self._moved(
            due(), [date(2026, 2, 3)], kept=3,
        ) == (date(2026, 1, 30), 3, None)

    def test_a_later_paycheck_is_rebuilt(self, due):
        """Due Jan 20, paid by Jan 16's paycheck, which is kept with the one after it."""
        jan_20 = date(2026, 1, 20)
        assert self._moved(
            due(jan_20), [date(2026, 2, 16)], kept=3,
        ) == (jan_20, 3, None)

    def test_its_end_follows_it(self, due):
        """Due Feb 4 and ending that day: due Feb 6, it ends Feb 6 and is still owed once."""
        assert self._moved(
            due(end=date(2026, 2, 4)), [date(2026, 2, 6), date(2026, 2, 20)],
        ) == (date(2026, 2, 6), 3, date(2026, 2, 6))

    def test_its_end_brings_no_later_bill_in(self, due):
        """Due Feb 4, ending Feb 10 with Feb 13 next: Feb 13 is Feb 3 now, so it ends Feb 2.

        Feb 4's is due Jan 30, its paycheck cut short, and is still the last one owed.
        """
        assert self._moved(
            due(end=date(2026, 2, 10)), [date(2026, 2, 3), date(2026, 2, 17)], kept=3,
        ) == (date(2026, 1, 30), 3, date(2026, 2, 2))

    def test_a_reset_reads_no_old_paycheck(self, every_paycheck):
        """Paydays recorded from Feb 2 with none kept: the first on or after Feb 4, Feb 16."""
        new = restated(_starting(every_paycheck, date(2026, 2, 4), 1), PaydayMove(
            before=None, kept=frozenset(),
            after=_calendar(
                every_paycheck, [date(2026, 2, 2), date(2026, 2, 16)],
                (date(2026, 2, 2), FixedDays(14), _NONE),
            ),
        ))
        assert new.starts_on == DueOn(date(2026, 2, 16))


class TestAMonthlyLimit:
    """Task#6398: which paydays of a month a limited line comes from after a change."""

    def _moved(self, spec, limit, move):
        """``(start, place)`` of *spec*, at most *limit* a month, after *move*."""
        new = restated(replace(spec, max_per_month=limit), move)
        return new.stated_day, new.starts_at_place

    def test_a_third_payday_goes_on_in_the_next_month(self, every_paycheck):
        """Paid weekly from Dec 12, at most 2 a month from Dec 19, and Dec 5 is added.

        Dec 5 and 12 are December's two now, so Dec 19's stays by itself and the line goes
        on Jan 2 at place 2, where it was.
        """
        weekly = (date(2025, 12, 12), FixedDays(7), _NONE)
        kept = [date(2025, 12, 12), date(2025, 12, 19), date(2025, 12, 26), date(2026, 1, 2)]
        assert self._moved(
            _starting(every_paycheck, date(2025, 12, 19), 1), 2, PaydayMove(
                before=_calendar(every_paycheck, kept, weekly),
                after=_calendar(
                    every_paycheck, [date(2025, 12, 5), *kept],
                    (date(2025, 12, 5), FixedDays(7), _NONE),
                ),
                kept=frozenset(kept),
            ),
        ) == (date(2026, 1, 2), 2)

    def test_a_holiday_payday_paid_in_the_month_before(self, every_paycheck):
        """At most 2 a month from Jan 1, paid Dec 31 now: December's third, so Jan 15."""
        first, kept = date(2025, 12, 4), [date(2025, 12, 4), date(2025, 12, 18)]
        jan_1 = date(2026, 1, 1)
        assert self._moved(
            _starting(every_paycheck, jan_1, 1), 2, PaydayMove(
                before=_calendar(every_paycheck, [*kept, jan_1], (first, FixedDays(14), _NONE)),
                after=_calendar(
                    every_paycheck, [*kept, date(2025, 12, 31)],
                    (first, FixedDays(14), _NONE), (jan_1, FixedDays(14), _PRIOR),
                ),
                kept=frozenset(kept),
            ),
        ) == (date(2026, 1, 15), 1)

    @pytest.mark.parametrize("started, first_due", [
        # December has one payday, Dec 30, as far as the app knows.
        (None, date(2025, 12, 30)),
        # Dec 2 and Dec 16 came before it, so Jan 13 is the first of a month.
        (date(2025, 6, 1), date(2026, 1, 13)),
    ])
    def test_the_first_payday_corrected(self, every_paycheck, started, first_due):
        """Jan 2 is Dec 30 and none is kept, at most 1 a month from the first paycheck."""
        jan_2, dec_30 = date(2026, 1, 2), date(2025, 12, 30)
        assert self._moved(
            _starting(every_paycheck, jan_2, 1), 1, PaydayMove(
                before=_calendar(
                    every_paycheck, [jan_2], (jan_2, FixedDays(14), _NONE), started=started,
                ),
                after=_calendar(
                    every_paycheck, [dec_30], (dec_30, FixedDays(14), _NONE), started=started,
                ),
                kept=frozenset(),
            ),
        ) == (first_due, 1)

    def test_the_same_paydays_from_further_back(self, every_paycheck):
        """Jan 16's was January's, and Jan 2 is its first payday now: due Jan 2, not Feb 13."""
        jan_2, jan_16 = date(2026, 1, 2), date(2026, 1, 16)
        assert self._moved(
            _starting(every_paycheck, jan_16, 1), 1, PaydayMove(
                before=_calendar(every_paycheck, [jan_16], (jan_16, FixedDays(14), _NONE)),
                after=_calendar(every_paycheck, [jan_2, jan_16], (jan_2, FixedDays(14), _NONE)),
                kept=frozenset(),
            ),
        ) == (jan_2, 1)

    def test_a_start_with_no_bill_of_its_own(self, every_paycheck):
        """At most 1 a month from Jan 30, January's third: first due Feb 13 before and after.

        Reset on the same paydays.  Taken back to Jan 2, it would have a bill it never had.
        """
        jan_2 = date(2026, 1, 2)
        same = _calendar(every_paycheck, [jan_2], (jan_2, FixedDays(14), _NONE))
        assert self._moved(
            _starting(every_paycheck, date(2026, 1, 30), 1), 1,
            PaydayMove(before=same, after=same, kept=frozenset()),
        ) == (date(2026, 2, 13), 1)

    def test_a_month_paid_before_the_first_paycheck(self, every_paycheck):
        """At most 2 a month from Jan 16, paid every week from Jan 16 now: next is Feb 6.

        January's first two paydays, Jan 2 and 9, are before the first paycheck the app
        holds, so no bill can come from them.
        """
        jan_2, jan_16, started = date(2026, 1, 2), date(2026, 1, 16), date(2025, 6, 1)
        assert self._moved(
            _starting(every_paycheck, jan_16, 1), 2, PaydayMove(
                before=_calendar(
                    every_paycheck, [jan_2, jan_16], (jan_2, FixedDays(14), _NONE),
                    started=started,
                ),
                after=_calendar(
                    every_paycheck, [jan_16], (jan_16, FixedDays(7), _NONE), started=started,
                ),
                kept=frozenset(),
            ),
        ) == (date(2026, 2, 6), 1)


@pytest.mark.usefixtures("seed_periods")
def test_a_payroll_line_starts_on_the_payday_that_replaced_its_own(
    app, db, seed_user, monkeypatch,
):
    """A deduction every second paycheck from Jan 30 has no row, only its rule.

    Rebuilt from Feb 2 it is taken Feb 2, Mar 2, Mar 30.  Left at Jan 30 it would start in
    the paycheck holding that day, Jan 16's, and every later one would be off by a paycheck.
    """
    with app.app_context():
        freeze_today(monkeypatch, date(2026, 1, 20))
        profile = make_salary_profile(seed_user, db.session, name="Day Job")
        db.session.flush()
        line = make_flat_paycheck_line(
            profile, "Union dues", "20.00", PaycheckLineKindEnum.POST_TAX_DEDUCTION,
        )
        make_cadence_rule(
            line, replace(EVERY_PERIOD, interval_n=2), starts_on=date(2026, 1, 30),
        )
        db.session.commit()

        pay_period_admin.regenerate_pay_periods(
            seed_user["user"].id, date(2026, 2, 2), 6, rhythm_of(14),
        )
        db.session.commit()

        rule = line.recurrence_rule
        assert (rule.newest.starts_on, rule.newest.from_place) == (date(2026, 2, 2), 1)
