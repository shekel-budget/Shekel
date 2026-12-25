"""
Shekel Budget App -- a bill stopped before the day its current dates begin

Step#5216, its task#6411.  "Ends on" is how an owner stops a bill.  Once its dates were moved
or how often it repeats was changed, the schedule's current dates begin later than its first
bill, and an end before that day stops all of them: what was due by then stays, nothing new is
planned, and setting it back to "Never" gives the same schedule again.

**The failing controls**, measured through the real pages before this.  Rent of $1,200.00 made
$600.00 every paycheck from Mar 6 and then ended Feb 25 planned $600.00 on Feb 6 and Feb 20,
which nobody owed.  A $50.00 gym put off to Apr 1 and then ended Mar 15 planned Feb 1 and Mar 1.

Paydays are every second Friday from Nov 28, 2025 (... Jan 23, Feb 6, Feb 20, Mar 6, Mar 20,
Apr 3 ...) to Jul 24, 2026, whose paycheck ends Aug 6.  Every figure is worked by hand.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.line_places import DefinitionLine
from app.services.off_schedule import taken_off_schedule
from app.services.recurrence import NEVER_ENDS, Closing, ClosesOn, EndsOnDate
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_a_change_of_rhythm import _made, _repeats, _starts
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import (
    _EVERY_WEEK,
    _PAID,
    _each,
    _on,
    _to_pay,
    _typed,
)
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import _rebuild
from tests.test_routes.test_a_schedule_takes_its_rows_into_its_line import _repriced
from tests.test_routes.test_an_answer_takes_the_whole_edit import _delete
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates, _saved, _url
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_the_next_due_box import _box, _refused_with

_JAN_1 = date(2026, 1, 1)
_JAN_20 = date(2026, 1, 20)
_FEB_1 = date(2026, 2, 1)
_FEB_2 = date(2026, 2, 2)
_FEB_3 = date(2026, 2, 3)
_FEB_16 = date(2026, 2, 16)
_FEB_25 = date(2026, 2, 25)
_FEB_28 = date(2026, 2, 28)
_MAR_6 = date(2026, 3, 6)
_MAR_25 = date(2026, 3, 25)
_APR_1 = date(2026, 4, 1)

#: The paydays from Mar 6 on that have a saved paycheck.
_PAYDAYS = [
    _MAR_6, date(2026, 3, 20), date(2026, 4, 3), date(2026, 4, 17), date(2026, 5, 1),
    date(2026, 5, 15), date(2026, 5, 29), date(2026, 6, 12), date(2026, 6, 26),
    date(2026, 7, 10), date(2026, 7, 24),
]
_SIX_HUNDRED = Decimal("600.00")
_HUNDRED = Decimal("100.00")
_FIFTY = Decimal("50.00")

#: What the list says of a bill an end drops for good.
_GONE = "will no longer be due"

_NEVER = {"recurrence_end_mode": "never"}


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


def _ends(day):
    """What the form posts for "Ends on *day*"."""
    return {"recurrence_end_mode": "on_date", "end_date": day.isoformat()}


def _ended(client, definition, today, **typed):
    """Save *definition* with *typed* and return what is left to pay, which its list said first."""
    listed = listed_by(client, definition, **typed)
    assert listed.refusal is None
    _saved(client, definition, **typed)
    left = _to_pay(definition, today)
    assert [one.due_after for one in listed.dates] == [day for day, _amount in left]
    return left


def _end_shown(client, definition):
    """``(mode, date)`` the edit page's "Ends" control opens on."""
    url = _url(definition)
    posted = dict(form_fields(client.get(f"{url}/edit").data.decode(), url))
    return posted["recurrence_end_mode"], posted.get("end_date")


@pytest.fixture(name="rent")
def _rent(auth_client, seed_user, kind):
    """$1,200.00 on the 1st, paid through Feb 1; on Feb 2 made $600.00 every paycheck.

    Feb 1's covers February, so the first $600.00 is Mar 6's, the line's third place.
    """
    rent = _made(seed_user, kind, MONTHLY, _JAN_1, "1200.00")
    with _later(auth_client, _FEB_2):
        for day in (_JAN_1, _FEB_1):
            _pay(auth_client, _row_of(rent, day))
        left = _typed(
            auth_client, rent, _FEB_2, amount="600.00",
            **_repeats(RecurrenceUnitEnum.PERIOD),
        )
        assert left == _each(_PAYDAYS, _SIX_HUNDRED)
        assert _starts(rent) == (_MAR_6, 3)
    return rent


@pytest.fixture(name="gym")
def _gym(auth_client, seed_user, kind):
    """$50.00 on the 1st, January's paid; on Jan 20 February's is put off to Apr 1."""
    gym = _made(seed_user, kind, MONTHLY, _JAN_1, "50.00")
    with _later(auth_client, _JAN_20):
        _pay(auth_client, _row_of(gym, _JAN_1))
        left = _typed(
            auth_client, gym, _JAN_20, starts_on="2026-04-01", next_due_taken_by="2",
        )
        assert left == _each(_on(1, 4, 5, 6, 7, 8), _FIFTY)
        assert _starts(gym) == (_APR_1, 2)
    return gym


@pytest.fixture(name="put_off")
def _put_off(auth_client, seed_user, kind):
    """$100.00 on the 25th from Feb 25, none paid; on Feb 16 April's is typed as due Apr 20."""
    bill = _made(seed_user, kind, MONTHLY, _FEB_25, "100.00")
    with _later(auth_client, _FEB_16):
        left = _typed(auth_client, bill, _FEB_16, starts_on="2026-04-20")
        assert left == _each([_FEB_25, _MAR_25, *_on(20, 4, 5, 6, 7)], _HUNDRED)
        assert _starts(bill) == (date(2026, 4, 20), 3)
    return bill


class TestNothingNewIsPlanned:
    """The end stops every date the schedule has now, and names none of its own."""

    def test_rent_made_every_paycheck(self, auth_client, rent):
        """"Ends Feb 25": the two paid ones stay and nothing is due.  It left $1,200.00."""
        with _later(auth_client, _FEB_3):
            assert _ended(
                auth_client, rent, _FEB_3, **_ends(date(2026, 2, 25)),
            ) == []
            assert _live_dates(rent) == [_JAN_1, _FEB_1]

    def test_a_bill_put_off(self, auth_client, gym):
        """"Ends Mar 15": nothing is due.  It left $50.00 on Feb 1 and on Mar 1."""
        with _later(auth_client, _JAN_20):
            assert _ended(
                auth_client, gym, _JAN_20, **_ends(date(2026, 3, 15)),
            ) == []
            assert _live_dates(gym) == [_JAN_1]

    @pytest.mark.parametrize("end, due", [
        (date(2026, 3, 5), []), (_MAR_6, [_MAR_6]), (date(2026, 3, 19), [_MAR_6]),
        (date(2026, 3, 20), _PAYDAYS[:2]),
    ])
    def test_either_side_of_the_day_they_begin(self, auth_client, rent, end, due):
        """An end on Mar 6 keeps that day's $600.00, and one the day before keeps none."""
        with _later(auth_client, _FEB_3):
            assert _ended(
                auth_client, rent, _FEB_3, **_ends(end),
            ) == _each(due, _SIX_HUNDRED)

    def test_an_end_after_a_number_of_times(self, auth_client, rent):
        """"After 2 times": the two rents were those.  "After 3" keeps Mar 6's $600.00."""
        with _later(auth_client, _FEB_3):
            after = {"recurrence_end_mode": "after_occurrences"}
            assert _ended(
                auth_client, rent, _FEB_3, **after, max_occurrences="3",
            ) == _each([_MAR_6], _SIX_HUNDRED)
            assert _ended(
                auth_client, rent, _FEB_3, **after, max_occurrences="2",
            ) == []


class TestAnEndBeforeEveryBill:
    """It would leave the schedule with none, so the save is refused and the list says why."""

    @pytest.mark.parametrize("end, is_refused", [
        (date(2025, 12, 31), True), (_JAN_1, False),
    ])
    def test_once_its_dates_have_moved(self, auth_client, rent, end, is_refused):
        """The first bill is January's, paid: an end on its day is the earliest there is."""
        with _later(auth_client, _FEB_3):
            if is_refused:
                self._refused(auth_client, rent, "Dec 31, 2025", "Jan 1, 2026", end)
            else:
                assert _ended(auth_client, rent, _FEB_3, **_ends(end)) == []

    def test_with_none_paid(self, auth_client, put_off):
        """Feb 25 and Mar 25 unpaid, then Apr 20 on: "ends Feb 20" would drop all $200.00."""
        with _later(auth_client, _FEB_16):
            self._refused(
                auth_client, put_off, "Feb 20, 2026", "Feb 25, 2026", date(2026, 2, 20),
            )

    def test_where_its_dates_never_moved(self, auth_client, seed_user, kind):
        """Monthly from Feb 25: the save was refused before too, and the list did not say so."""
        bill = _made(seed_user, kind, MONTHLY, _FEB_25, "100.00")
        with _later(auth_client, _FEB_16):
            self._refused(
                auth_client, bill, "Feb 20, 2026", "Feb 25, 2026", date(2026, 2, 20),
            )

    def test_a_rename_once_its_last_one_is_deleted(self, auth_client, put_off):
        """Ended Feb 28 with Feb 25's left, then deleted: its name can still be changed."""
        with _later(auth_client, _FEB_16):
            _saved(auth_client, put_off, **_ends(_FEB_28))
            _delete(auth_client, _row_of(put_off, _FEB_25))

            assert "Put off" in _saved(auth_client, put_off, name="Put off")
            assert _to_pay(put_off, _FEB_16) == []

    def test_while_it_is_archived(self, auth_client, put_off):
        """Both older bills are hidden, not gone: "ends Feb 28" is taken, and Feb 25 comes back."""
        with _later(auth_client, _FEB_16):
            url = _url(put_off)
            assert auth_client.post(f"{url}/archive").status_code == 302
            assert _to_pay(put_off, _FEB_16) == []

            _saved(auth_client, put_off, **_ends(_FEB_28))
            assert auth_client.post(f"{url}/unarchive").status_code == 302

            assert _to_pay(put_off, _FEB_16) == [(_FEB_25, _HUNDRED)]

    @staticmethod
    def _refused(client, definition, end, first, day):
        """The list and the save both refuse an end on *day*, naming it and the first bill."""
        sentence = (
            f"This stops repeating on {end}, before it first happens on {first}, so it would "
            "never happen. Choose a later end date. To stop it now, archive it."
        )
        assert sentence in listed_by(client, definition, **_ends(day)).refusal
        _refused_with(client, definition, sentence, **_ends(day))


class TestWhatAnEndDropsForGood:
    """An older bill is dated by its own row alone, so the page names it before the save."""

    @pytest.mark.parametrize("end", [
        {"recurrence_end_mode": "on_date", "end_date": "2026-02-28"},
        {"recurrence_end_mode": "after_occurrences", "max_occurrences": "1"},
    ])
    def test_one_bill(self, auth_client, put_off, end):
        """Feb 25 kept, Mar 25's $100.00 named; Apr 20 is not, since "Never" gives it back."""
        with _later(auth_client, _FEB_16):
            listed = listed_by(auth_client, put_off, **end)
            assert [one.due_after for one in listed.dates] == [_FEB_25]
            assert (
                "Mar 25, 2026 ($100.00) will no longer be due. "
                "Removing this end later won't bring it back."
            ) in listed.text
            assert "Apr" not in listed.text

            _saved(auth_client, put_off, **end)
            assert _to_pay(put_off, _FEB_16) == [(_FEB_25, _HUNDRED)]
            assert _typed(auth_client, put_off, _FEB_16, **_NEVER) == _each(
                [_FEB_25, *_on(20, 4, 5, 6, 7)], _HUNDRED,
            )

    def test_two_of_an_older_schedule(self, auth_client, seed_user, kind):
        """$50.00 a week made $200.00 a month on Mar 10: "ends Mar 15" drops Mar 20 and 27."""
        bill = _made(seed_user, kind, _EVERY_WEEK, date(2026, 2, 6), "50.00")
        today = date(2026, 3, 10)
        with _later(auth_client, today):
            for day in _PAID:
                _pay(auth_client, _row_of(bill, day))
            _typed(
                auth_client, bill, today, amount="200.00", starts_on="2026-02-25",
                **_repeats(RecurrenceUnitEnum.MONTH),
            )

            listed = listed_by(auth_client, bill, **_ends(date(2026, 3, 15)))

            assert (
                "Mar 20, 2026 ($50.00) and Mar 27, 2026 ($50.00) will no longer be due. "
                "Removing this end later won't bring them back."
            ) in listed.text

    def test_one_changed_by_hand_is_asked_about_instead(self, auth_client, put_off):
        """Mar 25's typed as $80.00: the save asks whether to keep it, so it is not gone."""
        with _later(auth_client, _FEB_16):
            _repriced(_row_of(put_off, _MAR_25), Decimal("80.00"))

            listed = listed_by(auth_client, put_off, **_ends(_FEB_28))

            assert "You changed Mar 25, 2026 by hand" in listed.text
            assert _GONE not in listed.text

    def test_a_loans_payoff_is_no_end_to_remove(self, app, put_off):
        """The same two bills stopped on Feb 28 by a payoff: nobody can take that away."""
        with app.app_context():
            definition = db.session.get(type(put_off), put_off.id)
            line = DefinitionLine.of(
                definition, BalanceContext.build(definition.user_id, as_of=_FEB_16), _FEB_16,
            )

            def gone(closing):
                off = taken_off_schedule(
                    line, replace(line.resolved, closing=closing), None,
                    changes_the_end=True,
                )
                return [(one.day, one.amount) for one in off.gone_for_good]

            assert gone(Closing(authored=EndsOnDate(on=_FEB_28))) == [(_MAR_25, _HUNDRED)]
            assert gone(Closing(
                authored=NEVER_ENDS, derived=ClosesOn(on=_FEB_28),
            )) == []

    @pytest.mark.parametrize("typed", [
        {}, {"recurrence_end_mode": "on_date", "end_date": "2026-04-30"},
    ])
    def test_nothing_is_said_where_none_is_dropped(self, auth_client, put_off, typed):
        """With no end, and with one after both older bills."""
        with _later(auth_client, _FEB_16):
            assert _GONE not in listed_by(auth_client, put_off, **typed).text


class TestTheScheduleIsStillThere:
    """The end is kept as it was typed and the dates as they were, so neither loses the other."""

    def test_what_the_page_opens_on(self, auth_client, rent):
        """The date typed, beside a blank "Next due": nothing more is due."""
        with _later(auth_client, _FEB_3):
            _saved(auth_client, rent, **_ends(date(2026, 2, 25)))

            assert _end_shown(auth_client, rent) == ("on_date", "2026-02-25")
            assert _box(auth_client, rent)[0] in (None, "")
            assert _starts(rent) == (_MAR_6, 3)

    def test_never_gives_the_paychecks_back(self, auth_client, rent):
        """$600.00 every paycheck from Mar 6 again, at the place it had."""
        with _later(auth_client, _FEB_3):
            _saved(auth_client, rent, **_ends(date(2026, 2, 25)))

            assert _typed(
                auth_client, rent, _FEB_3, **_NEVER,
            ) == _each(_PAYDAYS, _SIX_HUNDRED)
            assert _starts(rent) == (_MAR_6, 3)

    def test_never_gives_the_bill_put_off_back(self, auth_client, gym):
        """$50.00 from Apr 1 again, and none in February or March."""
        with _later(auth_client, _JAN_20):
            _saved(auth_client, gym, **_ends(date(2026, 3, 15)))

            assert _typed(
                auth_client, gym, _JAN_20, **_NEVER,
            ) == _each(_on(1, 4, 5, 6, 7, 8), _FIFTY)

    def test_a_rename_an_archive_and_an_unarchive(self, auth_client, rent):
        """None of the three states a date, so nothing comes back."""
        with _later(auth_client, _FEB_3):
            _saved(auth_client, rent, **_ends(date(2026, 2, 25)))

            _saved(auth_client, rent, name="Rent by paycheck")
            for act in ("archive", "unarchive"):
                assert auth_client.post(f"{_url(rent)}/{act}").status_code == 302

            assert _to_pay(rent, _FEB_3) == []
            assert _live_dates(rent) == [_JAN_1, _FEB_1]
            assert _end_shown(auth_client, rent) == ("on_date", "2026-02-25")


class TestAnEndAndADateTogether:
    """A next due date typed beside an end is held to it, as on any other bill."""

    def test_a_date_past_the_end(self, auth_client, rent):
        """Mar 20 typed with "ends Feb 25" is refused, naming both."""
        with _later(auth_client, _FEB_3):
            _refused_with(
                auth_client, rent,
                "This stops repeating on Feb 25, 2026, before its next due date, "
                "Mar 20, 2026.",
                starts_on="2026-03-20", **_ends(date(2026, 2, 25)),
            )

    def test_a_date_typed_once_it_has_ended(self, auth_client, rent):
        """Ended Feb 25, then next due Mar 20 with "ends Apr 10": Mar 20 and Apr 3."""
        with _later(auth_client, _FEB_3):
            _saved(auth_client, rent, **_ends(date(2026, 2, 25)))

            assert _ended(
                auth_client, rent, _FEB_3, starts_on="2026-03-20",
                **_ends(date(2026, 4, 10)),
            ) == _each(_PAYDAYS[1:3], _SIX_HUNDRED)

    def test_a_bill_whose_dates_never_moved_started_again(
        self, auth_client, seed_user, kind,
    ):
        """$100.00 on the 25th ended Feb 28, then next due May 25: March and April stay stopped."""
        bill = _made(seed_user, kind, MONTHLY, _FEB_25, "100.00")
        with _later(auth_client, _FEB_16):
            _saved(auth_client, bill, **_ends(_FEB_28))

            assert _typed(
                auth_client, bill, _FEB_16, starts_on="2026-05-25", **_NEVER,
            ) == _each([_FEB_25, *_on(25, 5, 6, 7)], _HUNDRED)

    @pytest.mark.parametrize("end, refused", [
        (_FEB_28, False), (date(2026, 9, 30), True),
    ])
    def test_a_change_of_how_often_past_the_saved_paychecks(
        self, auth_client, seed_user, kind, end, refused,
    ):
        """Made every paycheck from Oct 2: Aug 25's, past the last payday, is lost if it is due.

        Ended Feb 28 it was stopped, and the paychecks may start; ended Sep 30 it is still to
        come, and the date is refused as it is with no end.
        """
        bill = _made(seed_user, kind, MONTHLY, _FEB_25, "100.00")
        with _later(auth_client, _FEB_16):
            _saved(auth_client, bill, **_ends(end))
            typed = {
                "starts_on": "2026-10-02", **_NEVER,
                **_repeats(RecurrenceUnitEnum.PERIOD),
            }

            if refused:
                _refused_with(
                    auth_client, bill,
                    "Oct 2, 2026 is too far ahead: Aug 25, 2026 comes before it", **typed,
                )
            else:
                assert _typed(auth_client, bill, _FEB_16, **typed) == [
                    (_FEB_25, _HUNDRED),
                ]
                assert _starts(bill)[0] == date(2026, 10, 2)

    def test_a_change_of_how_often_once_it_has_ended(self, auth_client, rent):
        """Ended Feb 25, then made monthly with the end left: refused, since none would be due."""
        with _later(auth_client, _FEB_3):
            _saved(auth_client, rent, **_ends(date(2026, 2, 25)))

            _refused_with(
                auth_client, rent, "This stops repeating on Feb 25, 2026, before",
                **_repeats(RecurrenceUnitEnum.MONTH),
            )


class TestItsDatesStillMove:
    """Stopped, it follows the paydays and its card's terms, so "Never" goes on from them."""

    def test_with_the_paydays(self, auth_client, rent):
        """$600.00 every paycheck from Mar 6, ended Feb 25; then paid three days later.

        Every payday from Feb 6 to Jul 24 is, so Mar 6 is Mar 9.  Left on Mar 6, a day inside
        Feb 23's paycheck, "Never" planned a $600.00 for Feb 23.  The first is Mar 9's, at the
        place Mar 6's had.
        """
        with _later(auth_client, _FEB_3):
            assert _ended(auth_client, rent, _FEB_3, **_ends(_FEB_25)) == []

            _rebuild(auth_client, date(2026, 2, 9), num_periods="13")

            assert _to_pay(rent, _FEB_3) == []
            assert _starts(rent) == (date(2026, 3, 9), 3)
            assert _typed(auth_client, rent, _FEB_3, **_NEVER) == _each(
                [day + timedelta(days=3) for day in _PAYDAYS], _SIX_HUNDRED,
            )
