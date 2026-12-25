"""
Shekel Budget App -- an item that starts before the first recorded paycheck, when paydays change

Step#5216, its task#6943.  An owner who has said when their paychecks began has paydays before
the first recorded one, and an item of every paycheck can start on one of them.  A change of
the paydays counted only a recorded payday as kept.  So a deduction from Jan 2 started on Jan 30,
the first one recorded, after any change at all: what it had taken this year was forgotten, and
a yearly cap had that much too much left.

Paychecks are every second Friday, recorded from Jan 30 to May 8 and said to have begun
Nov 7, 2025, so Jan 2 and Jan 16 are before the record.  Each item starts Jan 2, so Jan 30's is
its third.  Today is Feb 1.  Every date is worked by hand.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.services.income_service import derived_paycheck_pricing
from app.services.recurrence import EndsAfterOccurrences
from tests._test_helpers import (
    make_cadence_rule,
    make_flat_paycheck_line,
    make_salary_profile,
    shift_form_value,
)
from tests.oracles.recurrence_baseline import EVERY_N_PERIODS, EVERY_PERIOD
from tests.test_routes.test_a_limited_bill_keeps_its_dates import (
    _limited,
    _ok,
    _paychecks_started,
    _remove_before,
)
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import (
    _line,
    _on_its_payday,
    _rebuild,
    _starts,
)
from tests.test_routes.test_a_line_re_dated import _re_date
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at

_NOV_7 = "2025-11-07"
_JAN_2 = date(2026, 1, 2)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_30 = date(2026, 1, 30)
_FEB_2 = date(2026, 2, 2)
_FEB_13 = date(2026, 2, 13)
_FEB_16 = date(2026, 2, 16)
_FEB_27 = date(2026, 2, 27)
_MAR_13 = date(2026, 3, 13)
_MAR_27 = date(2026, 3, 27)
_APR_10 = date(2026, 4, 10)
_APR_24 = date(2026, 4, 24)
_MAY_8 = date(2026, 5, 8)

_THIRD_ON = (
    (3, _JAN_30), (4, _FEB_13), (5, _FEB_27), (6, _MAR_13), (7, _MAR_27), (8, _APR_10),
    (9, _APR_24), (10, _MAY_8),
)


@pytest.fixture(name="on_feb_1", autouse=True)
def _on_feb_1():
    """Today is Feb 1, inside Jan 30's paycheck."""
    with _held_at(date(2026, 2, 1)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which engine's rows the case is over."""
    return request.param


@pytest.fixture(name="paychecks", autouse=True)
def _paychecks(auth_client, seed_periods):
    """The ids of the eight recorded from Jan 30's, the owner's paychecks begun Nov 7."""
    ids = [period.id for period in seed_periods]
    _paychecks_started(auth_client, _NOV_7)
    _remove_before(auth_client, ids[2])
    return ids[2:]


def _whole(client, door, first, **typed):
    """Rebuild every paycheck from *first*, 14 days apart unless *typed*: *door*'s page."""
    assert client.post(f"/pay-periods/{door}", data={
        "new_start_date": first.isoformat(), "num_periods": "8",
        "cadence_kind": "fixed_days", "cadence_days": "14", "shift": shift_form_value(),
        **({"confirm": "true"} if door == "reset" else {}), **typed,
    }).status_code == 302


@pytest.fixture(name="unchanged", params=[
    "said Dec 1", "added", "rebuilt the same", "a later payday moved",
])
def _unchanged(request, auth_client):
    """A change of the paydays that leaves each one through Jan 30 where it is."""
    def run():
        if request.param == "said Dec 1":
            _paychecks_started(auth_client, "2025-12-01")
        elif request.param == "added":
            _ok(auth_client, "earlier", num_periods="1")
        elif request.param == "rebuilt the same":
            _rebuild(auth_client, _FEB_13, num_periods="7")
        else:
            _rebuild(auth_client, _FEB_16, num_periods="7")
    return run


class TestABill:
    """What has a row in each recorded paycheck, at the place it had."""

    def test_its_start_is_a_payday_still(self, seed_user, kind, unchanged):
        """Jan 2 is a payday before and after, so the line starts there still."""
        item = _limited(seed_user, kind, _JAN_2, None)
        assert _line(item) == _on_its_payday(*_THIRD_ON)

        unchanged()

        assert _starts(item) == (_JAN_2, 1)
        assert _line(item)[-1][0] == 10

    def test_its_first_recorded_paycheck_is_removed(self, auth_client, seed_user, paychecks):
        """Jan 30 is before the record now, and a payday still."""
        item = _limited(seed_user, "bill", _JAN_2, None)

        _remove_before(auth_client, paychecks[1])

        assert _starts(item) == (_JAN_2, 1)
        assert _line(item) == _on_its_payday(*_THIRD_ON[1:])

    @pytest.mark.parametrize(("said", "goes_on"), [
        ("2026-01-10", (_JAN_16, 2)), ("", (_JAN_30, 3)),
    ])
    def test_its_start_is_no_payday_now(self, auth_client, seed_user, kind, said, goes_on):
        """They began Jan 10, or it is not said: it goes on from its second date or third.

        Said again as Nov 7, it has every row it had, where it was.
        """
        item = _limited(seed_user, kind, _JAN_2, None)

        for day in (said, _NOV_7):
            _paychecks_started(auth_client, day)

            assert _starts(item) == goes_on
            assert _line(item) == _on_its_payday(*_THIRD_ON)

    def test_every_paycheck_rebuilt_three_days_later(self, auth_client, seed_user, kind):
        """Jan 30 is Feb 2, with none kept: its third is Feb 2's, and one typed keeps its place."""
        item = _limited(seed_user, kind, _JAN_2, None)
        with _later(auth_client, _JAN_20):
            _type_over(auth_client, _row_of(item, _FEB_13), "75.00")

            _whole(auth_client, "regenerate", _FEB_2)

        assert _starts(item) == (_FEB_2, 3)
        assert _line(item)[:2] == _on_its_payday((3, _FEB_2), (4, _FEB_16))
        assert _row_of(item, _FEB_16).is_override is True

    def test_one_from_the_first_recorded_goes_with_it(self, auth_client, seed_user, kind):
        """From Jan 30, first of its line, and Jan 30 is Feb 2: the first is Feb 2's.

        Jan 19 is a payday before the record now, whose paycheck Jan 30 falls in.
        """
        item = _limited(seed_user, kind, _JAN_30, None)
        with _later(auth_client, _JAN_20):
            _whole(auth_client, "regenerate", _FEB_2)

        assert _starts(item) == (_FEB_2, 1)
        assert _line(item)[:2] == _on_its_payday((1, _FEB_2), (2, _FEB_16))

    def test_the_paychecks_said_to_begin_after_its_start(self, auth_client, seed_user, kind):
        """From Jan 30, the paychecks begun that day; then Feb 7 on, every week, from Jan 31.

        Jan 31 is a payday before the record now.  Jan 30's paycheck is Feb 7's, so its first
        is Feb 7's.
        """
        _paychecks_started(auth_client, _JAN_30.isoformat())
        item = _limited(seed_user, kind, _JAN_30, None)
        with _later(auth_client, _JAN_20):
            _whole(auth_client, "regenerate", date(2026, 2, 7), cadence_days="7")

        assert _starts(item) == (date(2026, 2, 7), 1)
        assert _line(item)[0] == (1, date(2026, 2, 7), date(2026, 2, 7))

    @pytest.mark.parametrize("door", ["reset", "regenerate"])
    def test_every_paycheck_rebuilt_the_same(self, auth_client, seed_user, kind, door):
        """The same paydays: Jan 2 is one of them still."""
        item = _limited(seed_user, kind, _JAN_2, None)
        with _later(auth_client, _JAN_20):
            _whole(auth_client, door, _JAN_30)

        assert _starts(item) == (_JAN_2, 1)
        assert _line(item) == _on_its_payday(*_THIRD_ON)

    def test_paid_every_week_from_an_earlier_one(self, auth_client, seed_user):
        """Weekly from Jan 22: Jan 30's is Jan 29's now, the third, and Jan 22's is the second.

        It was owed before the record, so the paycheck recorded earlier now has one too.
        """
        item = _limited(seed_user, "bill", _JAN_2, None)
        with _later(auth_client, _JAN_20):
            _whole(auth_client, "regenerate", date(2026, 1, 22), cadence_days="7")

        assert _starts(item) == (date(2026, 1, 22), 2)
        assert _line(item)[:3] == _on_its_payday(
            (2, date(2026, 1, 22)), (3, date(2026, 1, 29)), (4, date(2026, 2, 5)),
        )

    def test_paid_every_week_from_the_first_recorded(self, auth_client, seed_user, kind):
        """Weekly from Jan 30, the ones before it too: Jan 30's is the third still."""
        item = _limited(seed_user, kind, _JAN_2, None)
        with _later(auth_client, _JAN_20):
            _whole(auth_client, "regenerate", _JAN_30, cadence_days="7")

        assert _starts(item) == (_JAN_30, 3)
        assert _line(item)[0] == (3, _JAN_30, _JAN_30)


class TestADeduction:
    """$100.00 a paycheck, at most $250.00 a year: Jan 2 and Jan 16 $100.00, Jan 30 $50.00."""

    @pytest.fixture(name="dues")
    def _dues(self, seed_user):
        """The deduction from Jan 2, every paycheck at most $250.00 a year unless said."""
        def made(*, every=1, cap="250.00", end_date=None):
            profile = make_salary_profile(seed_user, db.session, name="Day Job")
            db.session.flush()
            line = make_flat_paycheck_line(
                profile, "Union dues", "100.00", PaycheckLineKindEnum.POST_TAX_DEDUCTION,
            )
            line.annual_cap = None if cap is None else Decimal(cap)
            make_cadence_rule(
                line, EVERY_PERIOD if every == 1 else EVERY_N_PERIODS, interval_n=every,
                starts_on=_JAN_2, end_date=end_date,
            )
            db.session.commit()
            return line
        return made

    @staticmethod
    def _taken(line, *paydays):
        """What the paycheck of each of *paydays* takes for *line*, read on a fresh pass."""
        db.session.expire_all()
        pricing = derived_paycheck_pricing(line.salary_profile.user_id)
        paychecks = pricing.for_profile(line.salary_profile)
        priced = (
            paychecks.at(pricing.calendar.span_containing(day)).priced_lines for day in paydays
        )
        return [
            sum((one.amount for one in lines if one.paycheck_line_id == line.id),
                Decimal("0.00"))
            for lines in priced
        ]

    def test_what_it_took_this_year_is_not_forgotten(self, dues, unchanged):
        """Jan 30's took the last $50.00 of the year, so the one holding Mar 20 takes nothing.

        Started again on Jan 30 it would take $100.00, $100.00 and $50.00 more.
        """
        line = dues()
        assert self._taken(line, _JAN_30, _FEB_13) == [Decimal("50.00"), Decimal("0.00")]

        unchanged()

        assert _starts(line) == (_JAN_2, 1)
        assert self._taken(line, date(2026, 3, 20)) == [Decimal("0.00")]

    def test_its_first_recorded_paycheck_is_removed(self, auth_client, paychecks, dues):
        """Jan 30 took the last $50.00 though its paycheck is before the record now."""
        line = dues()

        _remove_before(auth_client, paychecks[1])

        assert _starts(line) == (_JAN_2, 1)
        assert self._taken(line, _FEB_13) == [Decimal("0.00")]

    def test_the_day_taken_back_and_said_again(self, auth_client, dues):
        """Not said, Jan 30 is its first as far as the app knows: $100.00.  Said again, $50.00."""
        line = dues()

        _paychecks_started(auth_client, "")
        assert self._taken(line, _JAN_30, _FEB_13, _FEB_27) == [
            Decimal("100.00"), Decimal("100.00"), Decimal("50.00"),
        ]
        _paychecks_started(auth_client, _NOV_7)

        assert _starts(line) == (_JAN_2, 1)
        assert self._taken(line, _JAN_30, _FEB_13) == [Decimal("50.00"), Decimal("0.00")]

    def test_another_change_between_the_two(self, auth_client, dues):
        """A paycheck rebuilt while the day is not said does not lose the start."""
        line = dues()
        _paychecks_started(auth_client, "")
        _rebuild(auth_client, _FEB_13, num_periods="7")

        _paychecks_started(auth_client, _NOV_7)

        assert _starts(line) == (_JAN_2, 1)
        assert self._taken(line, _JAN_30) == [Decimal("50.00")]

    @pytest.mark.parametrize(("removed", "goes_on"), [
        # Jan 30, its second, is the first paycheck known: in step from either.
        (0, (_JAN_2, 1)),
        # Feb 13 is, which it skips: read from Jan 2 it would be taken that day.
        (1, (_FEB_27, 3)),
    ])
    def test_every_other_paycheck_stays_in_step(
        self, auth_client, paychecks, dues, removed, goes_on,
    ):
        """Jan 2, Jan 30, Feb 27, Mar 27: the ones to come are the same with the day not said."""
        line = dues(every=2, cap=None)
        if removed:
            _remove_before(auth_client, paychecks[removed])

        _paychecks_started(auth_client, "")

        assert _starts(line) == goes_on
        assert self._taken(line, _FEB_13, _FEB_27, _MAR_13, _MAR_27) == [
            Decimal("0.00"), Decimal("100.00"), Decimal("0.00"), Decimal("100.00"),
        ]

    def test_one_that_ends_after_five_times_still_does(self, auth_client, dues):
        """Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27: Mar 13 has none, the day said or not."""
        line = dues(cap=None)
        _re_date(line, _JAN_2, 1, end_bound=EndsAfterOccurrences(count=5))

        _paychecks_started(auth_client, "")

        assert _starts(line) == (_JAN_30, 3)
        assert self._taken(line, _FEB_27, _MAR_13) == [Decimal("100.00"), Decimal("0.00")]

    def test_its_end_date_stands(self, auth_client, dues):
        """Through Mar 1: Feb 27's is its last, whatever day is said."""
        line = dues(end_date=date(2026, 3, 1))

        for day in ("", _NOV_7):
            _paychecks_started(auth_client, day)

            assert _starts(line) == (_JAN_2, 1)
            assert line.recurrence_rule.end_date == date(2026, 3, 1)

    def test_every_paycheck_rebuilt_every_week(self, auth_client, dues):
        """Weekly from Jan 30, none kept: it is taken from every paycheck from Jan 2 still."""
        line = dues()
        with _later(auth_client, _JAN_20):
            _whole(auth_client, "regenerate", _JAN_30, cadence_days="7")

        assert _starts(line) == (_JAN_2, 1)
        # Jan 2, Jan 9 and Jan 16 took the $250.00.
        assert self._taken(line, _JAN_30) == [Decimal("0.00")]
