"""
Shekel Budget App -- the edit page of a card bill its owner gave a date of its own

Step#5216, its task#6626 and the Decision of 2026-12-24 for it.  A repeating bill on a card,
or a standing transfer into one, that its owner moves to another paycheck takes the date they
type in its popover (**ruling#2991**), and that is the day it is due.  The date its schedule
gave it still says which month it is for.  So:

* the list names it on its own date, and a date typed is refused on that day;
* the "Next due" box, which is the schedule's, opens on the first one still on it, and says so;
* a date typed for it moves it, the one its schedule gave it too; a change of how often it
  repeats with the box left alone does not.

**The case unless it says otherwise.**  $100.00 on the card on the 25th, from Feb 25.  Today is
Mar 15, Feb 25's is paid, and March's is in Apr 3's paycheck, dated Apr 10.  Paydays are every
two weeks: Mar 6, Mar 20, Apr 3, Apr 17, May 1, May 15 and May 29, the last one saved.
"""

import html
from datetime import date

import pytest

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from tests._card_terms import a_visa
from tests._definition_edits import edit_door, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import (
    every_row_of,
    monthly_bill,
    monthly_transfer,
    recurring_item,
    row_answering,
)
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY, MONTHLY_FIRST
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_routes.test_the_next_due_box import _box, _refused_with

_JAN_25 = date(2026, 1, 25)
_FEB_16 = date(2026, 2, 16)
_FEB_20 = date(2026, 2, 20)
_FEB_25 = date(2026, 2, 25)
_MAR_10 = date(2026, 3, 10)
_MAR_15 = date(2026, 3, 15)
_MAR_20 = date(2026, 3, 20)
_MAR_25 = date(2026, 3, 25)
_APR_3 = date(2026, 4, 3)
_APR_10 = date(2026, 4, 10)
_APR_12 = date(2026, 4, 12)
_APR_17 = date(2026, 4, 17)
_APR_25 = date(2026, 4, 25)
_MAY_1 = date(2026, 5, 1)
_MAY_10 = date(2026, 5, 10)
_MAY_12 = date(2026, 5, 12)
_MAY_15 = date(2026, 5, 15)
_MAY_25 = date(2026, 5, 25)
_MAY_29 = date(2026, 5, 29)

_EVERY_2_MONTHS = (RecurrenceUnitEnum.MONTH, 2)
_ALREADY_ONE = "There is already one of these on Apr {day}, 2026"
_KEEPS_ITS_DATE = "The next one on this schedule. One you moved keeps its own date"


@pytest.fixture(name="paychecks")
def _paychecks(seed_user):
    """``{payday: its paycheck}``, the module docstring's."""
    periods = rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)
    return {period.start_date: period for period in periods}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="paying")
def _paying(seed_user, paychecks, kind):
    """The bill on the card, or the transfer into it, its rows written."""
    assert _APR_3 in paychecks
    make = monthly_bill if kind == "bill" else monthly_transfer
    return make(seed_user, a_visa(seed_user), _FEB_25)


@pytest.fixture(name="on_mar_15")
def _on_mar_15(auth_client):
    """Today is Mar 15."""
    with signed_in_on(auth_client, _MAR_15):
        yield


@pytest.fixture(name="put_off")
def _put_off(auth_client, on_mar_15, paying, paychecks):
    """The definition, its March one in Apr 3's paycheck and dated Apr 10."""
    assert on_mar_15 is None
    _pay(auth_client, row_answering(paying, _FEB_25))
    _dated(auth_client, row_answering(paying, _MAR_25), paychecks[_APR_3], _APR_10)
    return paying


def _dated(client, row, paycheck, day):
    """Move *row* to *paycheck* by its popover, then give it *day* in its date box."""
    moved = _move(client, row, paycheck)
    assert _save(client, moved, due_date=day.isoformat()).status_code == 200
    db.session.refresh(moved)
    assert moved.due_date == day


def _to_pay(definition):
    """``[(the day it is due, its paycheck's payday)]`` of each unpaid one, by day."""
    db.session.expire_all()
    return sorted(
        (row.due_date, row.pay_period.start_date) for row in every_row_of(definition).values()
        if not row.is_deleted and not row.status.is_immutable
    )


def _pairs(listed, how_many=3):
    """The first *how_many* lines of the list as ``(due now, due once saved)``."""
    return [(one.due_now, one.due_after) for one in listed.dates[:how_many]]


def _help_text(client, definition):
    """What the form says under its date box."""
    page = client.get(f"{edit_door(definition)}/edit").data.decode()
    start = page.index(">", page.index('id="starts-on-help"')) + 1
    return html.unescape(" ".join(page[start:page.index("</div>", start)].split()))


class TestWhatThePageSays:
    """The list names it on its own date, and the box is the schedule's."""

    @pytest.mark.parametrize("renamed", [False, True])
    def test_its_own_date(self, auth_client, put_off, renamed):
        """Apr 10 out of Apr 3's paycheck, then Apr 25 and May 25; a new name moves none."""
        if renamed:
            save_edit(auth_client, put_off, name="Another name")

        listed = listed_by(auth_client, put_off)

        assert _pairs(listed) == [
            (_APR_10, _APR_10), (_APR_25, _APR_25), (_MAY_25, _MAY_25),
        ]
        assert [one.paycheck for one in listed.dates[:3]] == [_APR_3, _APR_17, _MAY_15]
        assert _to_pay(put_off) == [(_APR_10, _APR_3), (_APR_25, _APR_17), (_MAY_25, _MAY_15)]
        assert _box(auth_client, put_off) == ("2026-04-25", "3")
        assert _help_text(auth_client, put_off).startswith(_KEEPS_ITS_DATE)

    def test_nothing_else_left_on_the_schedule(self, auth_client, put_off):
        """Ended Mar 31, March's is still due Apr 10: the box is blank and says where it is."""
        listed = listed_by(
            auth_client, put_off, recurrence_end_mode="on_date", end_date="2026-03-31",
        )
        assert _pairs(listed) == [(_APR_10, _APR_10)]

        save_edit(auth_client, put_off, recurrence_end_mode="on_date", end_date="2026-03-31")

        assert _to_pay(put_off) == [(_APR_10, _APR_3)]
        assert _box(auth_client, put_off) == ("", None)
        assert _help_text(auth_client, put_off) == (
            "Nothing more is due on this schedule. One you moved is still due on its own "
            "date: see the list below."
        )

    def test_the_one_an_end_asks_about(self, auth_client, put_off):
        """Ended Mar 20, before March's own Mar 25, the save asks about the one due Apr 10."""
        listed = listed_by(
            auth_client, put_off, recurrence_end_mode="on_date", end_date="2026-03-20",
        )

        assert _pairs(listed) == [(_APR_10, _APR_10)]
        assert "You changed Apr 10, 2026 by hand" in listed.text

    @pytest.mark.usefixtures("paychecks")
    def test_one_moved_with_its_date_left_as_it_was(self, auth_client, seed_user, paychecks):
        """A card bill whose day has passed keeps it in a later paycheck (ruling#2991)."""
        bill = monthly_bill(seed_user, a_visa(seed_user), _MAR_25)
        with signed_in_on(auth_client, date(2026, 3, 28)):
            _move(auth_client, row_answering(bill, _MAR_25), paychecks[_APR_3])

            listed = listed_by(auth_client, bill)

            assert _pairs(listed, 2) == [(_MAR_25, _MAR_25), (_APR_25, _APR_25)]
            assert listed.dates[0].paycheck == _APR_3
            assert _box(auth_client, bill) == ("2026-03-25", "1")
            assert "keeps its own date" not in _help_text(auth_client, bill)

    @pytest.mark.usefixtures("on_mar_15")
    def test_one_the_app_dated(self, auth_client, seed_user, paychecks):
        """Mar 10's put on the card Mar 15 is due that day (ruling#4836), a date nobody typed.

        Moved with it, the list has it on Mar 15 and the box, the schedule's, on Mar 10; given
        Apr 12 by its owner, the list has it on Apr 12 and the box goes on to April's.
        """
        card = a_visa(seed_user)
        bill = recurring_item(seed_user, "bill", MONTHLY, _MAR_10, "100.00")
        save_edit(auth_client, bill, account_id=str(card.id))
        moved = _move(auth_client, row_answering(bill, _MAR_10), paychecks[_APR_3])
        assert moved.due_date == _MAR_15

        assert _pairs(listed_by(auth_client, bill), 1) == [(_MAR_15, _MAR_15)]
        assert _box(auth_client, bill) == ("2026-03-10", "1")

        assert _save(auth_client, moved, due_date="2026-04-12").status_code == 200
        assert _pairs(listed_by(auth_client, bill), 2) == [(_APR_10, _APR_10), (_APR_12, _APR_12)]
        assert _box(auth_client, bill) == ("2026-04-10", "2")

    @pytest.mark.usefixtures("on_mar_15")
    def test_one_off_a_card(self, auth_client, seed_user, paychecks, kind):
        """In another paycheck by hand, it is due the day its schedule says."""
        paying = recurring_item(seed_user, kind, MONTHLY, _MAR_25, "100.00")
        _move(auth_client, row_answering(paying, _MAR_25), paychecks[_APR_3])

        listed = listed_by(auth_client, paying)

        assert _pairs(listed, 2) == [(_MAR_25, _MAR_25), (_APR_25, _APR_25)]
        assert listed.dates[0].paycheck == _APR_3
        assert _box(auth_client, paying) == ("2026-03-25", "1")

    @pytest.mark.usefixtures("on_mar_15")
    def test_one_off_a_card_still_on_an_older_payday(
        self, auth_client, seed_user, paychecks, kind,
    ):
        """Due Apr 3, the payday after Mar 25, and moved: no date its owner gave it.

        Its schedule is then paid for by the paycheck each date falls in, so Mar 25 is due
        that day, and the one moved keeps the Apr 3 it was written with.
        """
        paying = recurring_item(seed_user, kind, MONTHLY_FIRST, _MAR_25, "100.00")
        moved = _move(auth_client, row_answering(paying, _MAR_25), paychecks[_APR_17])
        save_edit(auth_client, paying, recurrence_placement=str(
            ref_cache.period_placement_id(PeriodPlacementEnum.CONTAINING_DATE),
        ))
        assert row_answering(paying, _APR_25).due_date == _APR_25
        db.session.refresh(moved)
        assert (moved.due_date, moved.pay_period.start_date) == (_APR_3, _APR_17)

        assert _pairs(listed_by(auth_client, paying), 1) == [(_MAR_25, _MAR_25)]
        assert _box(auth_client, paying) == ("2026-03-25", "1")


class TestADateTyped:
    """Refused on its day, read as the schedule's, and able to move it."""

    @pytest.mark.parametrize("repeats", [{}, _EVERY_2_MONTHS])
    def test_on_its_day_is_refused(self, auth_client, put_off, repeats):
        """Apr 10 again, with the same repeat or another, would be two that day."""
        typed = {"starts_on": "2026-04-10"} | (_repeats(*repeats) if repeats else {})
        sentence = _ALREADY_ONE.format(day=10)

        assert sentence in listed_by(auth_client, put_off, **typed).refusal
        _refused_with(auth_client, put_off, sentence, **typed)

    def test_on_its_day_once_it_is_paid_is_refused(self, auth_client, put_off):
        """Paid early, it was still the one due Apr 10, and is no longer one still due."""
        _pay(auth_client, row_answering(put_off, _MAR_25))

        assert "keeps its own date" not in _help_text(auth_client, put_off)
        _refused_with(
            auth_client, put_off, _ALREADY_ONE.format(day=10), starts_on="2026-04-10",
        )

    def test_on_another_day_is_for_the_next_on_the_schedule(self, auth_client, put_off):
        """Apr 12 is April's: March's was put off, and each month still has its own."""
        listed = listed_by(auth_client, put_off, starts_on="2026-04-12")
        assert _pairs(listed) == [(_APR_10, _APR_10), (_APR_25, _APR_12), (_MAY_25, _MAY_12)]
        assert listed.marked == [3]

        save_edit(auth_client, put_off, starts_on="2026-04-12")

        assert _to_pay(put_off) == [(_APR_10, _APR_3), (_APR_12, _APR_3), (_MAY_12, _MAY_1)]

    def test_its_schedules_date_puts_it_back(self, auth_client, put_off):
        """Mar 25 typed is March's, which is then due Mar 25 out of Mar 20's paycheck."""
        listed = listed_by(auth_client, put_off, starts_on="2026-03-25")
        assert _pairs(listed) == [(_APR_10, _MAR_25), (_APR_25, _APR_25), (_MAY_25, _MAY_25)]
        assert listed.dates[0].paycheck == _MAR_20

        save_edit(auth_client, put_off, starts_on="2026-03-25")

        assert _to_pay(put_off) == [(_MAR_25, _MAR_20), (_APR_25, _APR_17), (_MAY_25, _MAY_15)]
        assert _box(auth_client, put_off) == ("2026-03-25", "2")

    def test_its_own_day_picked_for_it(self, auth_client, put_off):
        """Apr 10 with its dot pressed is the schedule's from then on: May 10 and Jun 10 next."""
        typed = {"starts_on": "2026-04-10", "next_due_taken_by": "2"}
        listed = listed_by(auth_client, put_off, **typed)
        assert _pairs(listed, 2) == [(_APR_10, _APR_10), (_APR_25, _MAY_10)]
        assert listed.marked == [2]

        save_edit(auth_client, put_off, **typed)

        assert _to_pay(put_off) == [
            (_APR_10, _APR_3), (_MAY_10, _MAY_1), (date(2026, 6, 10), _MAY_29),
        ]
        assert _box(auth_client, put_off) == ("2026-04-10", "2")
        assert "keeps its own date" not in _help_text(auth_client, put_off)

    def test_the_paycheck_it_was_for(self, auth_client, put_off, paychecks):
        """Made every paycheck from Apr 3, that one put off to Apr 10 and paid: Apr 10 is taken."""
        save_edit(
            auth_client, put_off, starts_on="2026-04-03",
            **_repeats(RecurrenceUnitEnum.PERIOD),
        )
        assert _to_pay(put_off)[:3] == [
            (_APR_3, _APR_3), (_APR_10, _APR_3), (_APR_17, _APR_17),
        ]
        _dated(auth_client, row_answering(put_off, _APR_3), paychecks[_APR_17], date(2026, 4, 14))
        _pay(auth_client, row_answering(put_off, _APR_3))

        _refused_with(
            auth_client, put_off, _ALREADY_ONE.format(day=14), starts_on="2026-04-14",
        )


class TestAChangeOfHowOften:
    """With the date box left alone, it stays on its own date."""

    def test_the_new_schedule_keeps_its_day(self, auth_client, put_off):
        """Every 2 months is Apr 25 and Jun 25, not the 10th."""
        repeats = _repeats(*_EVERY_2_MONTHS)
        assert _pairs(listed_by(auth_client, put_off, **repeats)) == [
            (_APR_10, _APR_10), (_APR_25, _APR_25), (date(2026, 6, 25), date(2026, 6, 25)),
        ]

        save_edit(auth_client, put_off, **repeats)

        assert _to_pay(put_off) == [(_APR_10, _APR_3), (_APR_25, _APR_17)]

    def test_picked_to_start_it(self, auth_client, put_off):
        """March's is the first of the new schedule, still due Apr 10; April's goes."""
        typed = _repeats(*_EVERY_2_MONTHS) | {"next_due_taken_by": "2"}
        listed = listed_by(auth_client, put_off, **typed)
        assert _pairs(listed) == [(_APR_10, _APR_10), (_APR_25, None), (_MAY_25, _MAY_25)]
        assert listed.marked == [2]

        save_edit(auth_client, put_off, **typed)

        assert _to_pay(put_off) == [(_APR_10, _APR_3), (_MAY_25, _MAY_15)]

    def test_the_one_the_app_starts_it_with(self, auth_client, seed_user, paychecks, kind):
        """On Feb 16, January paid: every 2 months starts with March's, which nobody moved."""
        make = monthly_bill if kind == "bill" else monthly_transfer
        paying = make(seed_user, a_visa(seed_user), _JAN_25)
        repeats = _repeats(*_EVERY_2_MONTHS)
        with signed_in_on(auth_client, _FEB_16):
            _pay(auth_client, row_answering(paying, _JAN_25))
            _dated(auth_client, row_answering(paying, _MAR_25), paychecks[_APR_3], _APR_10)
            listed = listed_by(auth_client, paying, **repeats)
            assert _pairs(listed) == [
                (_FEB_25, _FEB_25), (_APR_10, _APR_10), (_MAY_25, _MAY_25),
            ]
            assert listed.marked == [3]

            save_edit(auth_client, paying, next_due_taken_by="3", **repeats)

            assert _to_pay(paying) == [
                (_FEB_25, _FEB_20), (_APR_10, _APR_3), (_MAY_25, _MAY_15),
            ]

    def test_the_apps_own_date_can_be_its_day(self, auth_client, on_mar_15, paying, paychecks):
        """March's put off to Apr 3, then every paycheck: Apr 3 owes both; typed, it is refused."""
        assert on_mar_15 is None
        _pay(auth_client, row_answering(paying, _FEB_25))
        _dated(auth_client, row_answering(paying, _MAR_25), paychecks[_APR_3], _APR_3)
        repeats = _repeats(RecurrenceUnitEnum.PERIOD)
        _refused_with(
            auth_client, paying, _ALREADY_ONE.format(day=3), starts_on="2026-04-03", **repeats,
        )

        listed = listed_by(auth_client, paying, **repeats)
        assert sorted(_pairs(listed, 2)) == [(_APR_3, _APR_3), (_APR_25, _APR_3)]

        save_edit(auth_client, paying, **repeats)

        assert _to_pay(paying) == [
            (_APR_3, _APR_3), (_APR_3, _APR_3), (_APR_17, _APR_17), (_MAY_1, _MAY_1),
            (_MAY_15, _MAY_15), (_MAY_29, _MAY_29),
        ]
