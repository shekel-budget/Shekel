"""
Shekel Budget App -- which old bills a new repeat replaces is asked of the day each is due

Step#5216, its task#6710 and that task's two Decisions.  A change of how often a bill repeats
went on from the place after the last PAID one, and read the repeat just before it alone.  So
$1,200.00 a month on the 6th with April's paid ahead, made $600.00 every paycheck from Feb 6,
kept March's $1,200.00 beside the new March 6: $3,600.00 through Mar 20 where $2,400.00 is
owed.  An unpaid one due on or after the new repeat's first date goes, whatever else was paid
and whichever repeat it is of; and a date of the new repeat already paid for is not owed again.

Paydays are every other Friday from Nov 28, 2025 (Feb 6, Feb 20, Mar 6, Mar 20, Apr 3, Apr 17,
May 1); the last saved paycheck begins Jul 24, 2026.  Each case reads the edit page's list,
saves, and holds the bills left to the list, over a bill and over a transfer to savings.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, StatusEnum
from app.services.row_valuation import settled_amounts_by_key
from app.services.transfer_legs import item_of
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import price_read_at, recurring_item, row_answering
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes._paid_items import doors_of
from tests.test_routes.test_a_change_of_rhythm import _repeats, _still_to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _answered, _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_routes.test_the_list_and_its_save_agree import _agree, _short
from tests.test_routes.test_the_next_due_box import _refused_with

_JAN_30 = date(2026, 1, 30)
_FEB_1 = date(2026, 2, 1)
_FEB_3 = date(2026, 2, 3)
_FEB_6 = date(2026, 2, 6)
_FEB_13 = date(2026, 2, 13)
_FEB_20 = date(2026, 2, 20)
_FEB_25 = date(2026, 2, 25)
_MAR_3 = date(2026, 3, 3)
_MAR_6 = date(2026, 3, 6)
_MAR_10 = date(2026, 3, 10)
_MAR_12 = date(2026, 3, 12)
_MAR_20 = date(2026, 3, 20)
_APR_3 = date(2026, 4, 3)
_APR_6 = date(2026, 4, 6)
_APR_10 = date(2026, 4, 10)
_APR_17 = date(2026, 4, 17)
_MAY_1 = date(2026, 5, 1)
_MAY_15 = date(2026, 5, 15)


def _every_paycheck():
    """What the "Repeats" controls post for every paycheck."""
    return _repeats(RecurrenceUnitEnum.PERIOD)


@pytest.fixture(name="paychecks", autouse=True)
def _paychecks(seed_user):
    """The module docstring's 18 paychecks."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="rent")
def _rent(auth_client, seed_user, kind):
    """$1,200.00 on the 6th from March's, on Jan 30, April's paid ahead and March's not."""
    paying = recurring_item(seed_user, kind, MONTHLY, _MAR_6, "1200.00")
    with signed_in_on(auth_client, _JAN_30):
        _pay(auth_client, row_answering(paying, _APR_6))
        yield paying


def _lines(listed, how_many):
    """The first *how_many* lines as ``(its dot, due now, due once saved)``."""
    return [
        (one.dot, _short(one.due_now), _short(one.due_after))
        for one in listed.dates[:how_many]
    ]


def _paid_amount(row):
    """What *row*'s payment recorded."""
    (amount,) = settled_amounts_by_key([item_of(row)]).values()
    return amount


def _prices(definition, days, as_of):
    """What *definition*'s bill on each of *days* comes to, read on *as_of*."""
    return [str(price_read_at(row_answering(definition, day), as_of)) for day in days]


class TestOnePaidAhead:
    """April's paid and March's not: March's is judged as if April's were not paid."""

    def test_an_unpaid_one_after_the_first_date_goes(self, auth_client, rent):
        """$600.00 every paycheck from Feb 6: one bill on Mar 6, and $2,400.00 through Mar 20."""
        listed = _agree(
            auth_client, rent, starts_on="2026-02-06", amount="600.00", **_every_paycheck(),
        )

        assert _lines(listed, 4) == [
            (1, None, "Feb 6"), (None, None, "Feb 20"), (None, "Mar 6", "Mar 6"),
            (None, None, "Mar 20"),
        ]
        assert _live_dates(rent)[:7] == [
            _FEB_6, _FEB_20, _MAR_6, _MAR_20, _APR_3, _APR_6, _APR_17,
        ]
        due = [_FEB_6, _FEB_20, _MAR_6, _MAR_20]
        assert _prices(rent, due, _JAN_30) == ["600.00"] * 4
        assert _paid_amount(row_answering(rent, _APR_6)) == Decimal("1200.00")

    def test_one_due_that_day_goes(self, auth_client, rent):
        """The box left alone and March's dot pressed: the bill due Mar 6 is the new repeat's."""
        listed = _agree(
            auth_client, rent, next_due_taken_by="1", amount="600.00", **_every_paycheck(),
        )

        assert _lines(listed, 2) == [(1, "Mar 6", "Mar 6"), (None, None, "Mar 20")]
        assert _still_to_pay(rent)[:4] == [_MAR_6, _MAR_20, _APR_3, _APR_17]
        assert _prices(rent, [_MAR_6], _JAN_30) == ["600.00"]

    def test_one_due_before_it_stays(self, auth_client, rent):
        """From Mar 20: Mar 6's $1,200.00 is still owed, and May's makes way."""
        listed = _agree(
            auth_client, rent, starts_on="2026-03-20", amount="600.00", **_every_paycheck(),
        )

        assert _lines(listed, 3) == [
            (1, "Mar 6", "Mar 6"), (3, "May 6", "Mar 20"), (None, None, "Apr 3"),
        ]
        assert _still_to_pay(rent)[:4] == [_MAR_6, _MAR_20, _APR_3, _APR_17]
        assert _prices(rent, [_MAR_6, _MAR_20], _JAN_30) == ["1200.00", "600.00"]

    def test_the_one_before_picked(self, auth_client, rent):
        """The same with March's dot: March's is due Mar 20, and nothing is due Mar 6."""
        _agree(
            auth_client, rent, starts_on="2026-03-20", next_due_taken_by="1",
            **_every_paycheck(),
        )

        assert _live_dates(rent)[:4] == [_MAR_20, _APR_3, _APR_6, _APR_17]

    def test_with_no_date_typed_april_stays_paid_for(self, auth_client, rent):
        """The box left alone: April is paid for, so it starts May 1, and March's stays due."""
        _agree(auth_client, rent, amount="600.00", **_every_paycheck())

        assert _still_to_pay(rent)[:3] == [_MAR_6, _MAY_1, _MAY_15]
        assert _prices(rent, [_MAR_6, _MAY_1], _JAN_30) == ["1200.00", "600.00"]

    def test_one_paid_ahead_is_not_one_of_the_count(self, auth_client, rent):
        """"After 3" is three of the new repeat's: Feb 6, Feb 20 and Mar 6."""
        _agree(
            auth_client, rent, starts_on="2026-02-06",
            recurrence_end_mode="after_occurrences", max_occurrences="3",
            **_every_paycheck(),
        )

        assert _live_dates(rent) == [_FEB_6, _FEB_20, _MAR_6, _APR_6]

    def test_a_deleted_one_before_it_is_one_of_the_count(self, auth_client, rent):
        """March's deleted, not unpaid: "after 3" is Feb 6, Feb 20 and Mar 6, never owed again."""
        delete_by_its_popover(auth_client, row_answering(rent, _MAR_6))
        _agree(
            auth_client, rent, starts_on="2026-02-06",
            recurrence_end_mode="after_occurrences", max_occurrences="3",
            **_every_paycheck(),
        )

        assert _live_dates(rent) == [_FEB_6, _FEB_20, _APR_6]

    def test_one_changed_by_hand_is_asked_about(self, auth_client, seed_user, kind):
        """March 10's typed as $1,250.00 and kept: due beside the new ones, as it is."""
        paying = recurring_item(seed_user, kind, MONTHLY, _MAR_10, "1200.00")
        with signed_in_on(auth_client, _JAN_30):
            _pay(auth_client, row_answering(paying, _APR_10))
            march = row_answering(paying, _MAR_10)
            _type_over(auth_client, march, "1250.00")

            _answered(
                auth_client, paying, {f"conflict_decision_{march.id}": "keep"},
                starts_on="2026-02-06", amount="600.00", **_every_paycheck(),
            )

            assert _still_to_pay(paying)[:5] == [_FEB_6, _FEB_20, _MAR_6, _MAR_10, _MAR_20]
            assert _prices(paying, [_MAR_10, _MAR_20], _JAN_30) == ["1250.00", "600.00"]


class TestOneMovedPastTheNext:
    """January's $1,200.00 put off to Mar 10, with nothing to pay in February."""

    @pytest.fixture(name="put_off", params=[_pay, delete_by_its_popover], ids=["paid", "deleted"])
    def _put_off(self, request, auth_client, seed_user, kind):
        """The 25th from January's; on Jan 20 February's done with, "Mar 10" for January's."""
        paying = recurring_item(seed_user, kind, MONTHLY, date(2026, 1, 25), "1200.00")
        with signed_in_on(auth_client, date(2026, 1, 20)):
            request.param(auth_client, row_answering(paying, _FEB_25))
            save_edit(auth_client, paying, starts_on="2026-03-10", next_due_taken_by="1")
            assert _still_to_pay(paying)[:2] == [_MAR_10, date(2026, 5, 10)]
            yield paying

    def test_a_date_typed(self, auth_client, put_off):
        """Every paycheck from Mar 12: Mar 10's is the one due then."""
        listed = _agree(auth_client, put_off, starts_on="2026-03-12", **_every_paycheck())

        assert _lines(listed, 1) == [(1, "Mar 10", "Mar 12")]
        assert _still_to_pay(put_off)[:3] == [_MAR_12, _MAR_20, _APR_3]

    def test_the_box_left_alone(self, auth_client, put_off):
        """The new repeat starts in March, and Mar 10's makes way."""
        _agree(auth_client, put_off, **_every_paycheck())

        assert _still_to_pay(put_off)[:3] == [_MAR_6, _MAR_20, _APR_3]


class TestOnePutOffPastOneMovedByHand:
    """February's moved into Mar 6's paycheck, then January's put off to Mar 10.

    Every paycheck from Mar 3: February's, due Feb 25, is before it and stays where its owner
    put it.  January's is due after it, though its place comes before February's.
    """

    @pytest.fixture(name="put_off")
    def _put_off(self, auth_client, seed_user, kind, paychecks):
        """$1,200.00 on the 25th from January's, on Jan 20."""
        paying = recurring_item(seed_user, kind, MONTHLY, date(2026, 1, 25), "1200.00")
        with signed_in_on(auth_client, date(2026, 1, 20)):
            _move(auth_client, row_answering(paying, _FEB_25), paychecks[7])
            save_edit(auth_client, paying, starts_on="2026-03-10", next_due_taken_by="1")
            assert _still_to_pay(paying)[:2] == [_FEB_25, _MAR_10]
            yield paying

    def test_it_goes(self, auth_client, put_off, paychecks):
        """Nobody changed January's: it is no longer due, and the list says so."""
        listed = _agree(auth_client, put_off, starts_on="2026-03-03", **_every_paycheck())

        assert (1, "Mar 10", None) in _lines(listed, 6)
        assert _still_to_pay(put_off)[:4] == [_FEB_25, _MAR_3, _MAR_6, _MAR_20]
        assert row_answering(put_off, _FEB_25).pay_period_id == paychecks[7].id

    def test_changed_by_hand_it_is_asked_about(self, auth_client, put_off):
        """January's typed as $1,250.00: the list shows it due, and "Keep" leaves it so."""
        january = row_answering(put_off, _MAR_10)
        _type_over(auth_client, january, "1250.00")
        typed = {"starts_on": "2026-03-03"} | _every_paycheck()

        listed = listed_by(auth_client, put_off, **typed)
        assert (1, "Mar 10", "Mar 10") in _lines(listed, 6)

        _answered(auth_client, put_off, {f"conflict_decision_{january.id}": "keep"}, **typed)
        assert _still_to_pay(put_off)[:5] == [_FEB_25, _MAR_3, _MAR_6, _MAR_10, _MAR_20]


class TestARepeatBeforeTheLast:
    """$100.00 every paycheck from Feb 20, made every 2 months from Apr 11, then changed again."""

    @pytest.fixture(name="changed")
    def _changed(self, auth_client, seed_user, kind):
        """On Feb 1, once it is every 2 months: Feb 20, Mar 6 and Mar 20 are still due."""
        paying = recurring_item(seed_user, kind, EVERY_PERIOD, _FEB_20, "100.00")
        with signed_in_on(auth_client, _FEB_1):
            save_edit(
                auth_client, paying, starts_on="2026-04-11",
                **_repeats(RecurrenceUnitEnum.MONTH, 2),
            )
            assert _live_dates(paying)[:4] == [
                _FEB_20, _MAR_6, _MAR_20, date(2026, 4, 11),
            ]
            yield paying

    def test_those_after_the_first_date_go(self, auth_client, changed):
        """$80.00 every paycheck from Feb 14: each payday once, at the new amount."""
        _agree(auth_client, changed, starts_on="2026-02-14", amount="80.00", **_every_paycheck())

        assert _live_dates(changed)[:6] == [
            date(2026, 2, 14), _FEB_20, _MAR_6, _MAR_20, _APR_3, _APR_17,
        ]
        assert _prices(changed, [_FEB_20, _MAR_6, _MAR_20], _FEB_1) == ["80.00"] * 3

    def test_those_before_it_stay_and_have_no_dot(self, auth_client, changed):
        """From Mar 10: Feb 20's and Mar 6's $100.00 are still owed, and Mar 20's goes."""
        listed = _agree(
            auth_client, changed, starts_on="2026-03-10", amount="80.00", **_every_paycheck(),
        )

        assert _lines(listed, 4) == [
            (None, "Feb 20", "Feb 20"), (None, "Mar 6", "Mar 6"), (3, None, "Mar 10"),
            (None, "Mar 20", "Mar 20"),
        ]
        assert _live_dates(changed)[:5] == [_FEB_20, _MAR_6, _MAR_10, _MAR_20, _APR_3]
        assert _prices(changed, [_FEB_20, _MAR_6, _MAR_20], _FEB_1) == [
            "100.00", "100.00", "80.00",
        ]


class TestADayAlreadyPaid:
    """$50.00 every Friday, made $80.00 every paycheck from Tuesday, Feb 3."""

    @pytest.fixture(name="weekly")
    def _weekly(self, auth_client, seed_user, kind):
        """From Feb 6, on Feb 1."""
        paying = recurring_item(
            seed_user, kind, replace(EVERY_PERIOD, unit=RecurrenceUnitEnum.WEEK), _FEB_6,
            "50.00",
        )
        with signed_in_on(auth_client, _FEB_1):
            yield paying

    def test_one_paid_is_that_dates(self, auth_client, weekly):
        """Feb 6's paid: Feb 3 is due as typed, then Feb 20, and the $50.00 paid stays so."""
        _pay(auth_client, row_answering(weekly, _FEB_6))
        listed = _agree(
            auth_client, weekly, starts_on="2026-02-03", amount="80.00", **_every_paycheck(),
        )

        assert _lines(listed, 1) == [(2, "Feb 13", "Feb 3")]
        assert _live_dates(weekly)[:4] == [_FEB_3, _FEB_6, _FEB_20, _MAR_6]
        assert _still_to_pay(weekly)[:3] == [_FEB_3, _FEB_20, _MAR_6]
        assert _prices(weekly, [_FEB_3], _FEB_1) == ["80.00"]
        assert _paid_amount(row_answering(weekly, _FEB_6)) == Decimal("50.00")

    def test_marked_unpaid_again_it_is_the_new_repeats(self, auth_client, weekly):
        """The same, then Feb 6's payment undone: due Feb 6 at $80.00, once."""
        _pay(auth_client, row_answering(weekly, _FEB_6))
        save_edit(
            auth_client, weekly, starts_on="2026-02-03", amount="80.00", **_every_paycheck(),
        )
        response = _save(
            auth_client, row_answering(weekly, _FEB_6),
            status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
        )

        assert response.status_code == 200, response.data[:400]
        assert _still_to_pay(weekly)[:3] == [_FEB_3, _FEB_6, _FEB_20]
        assert price_read_at(row_answering(weekly, _FEB_6), _FEB_1) == Decimal("80.00")

    def test_one_cancelled_is_that_dates(self, auth_client, weekly):
        """Feb 6's cancelled: none is owed that day."""
        door = doors_of(row_answering(weekly, _FEB_6))[1]
        assert auth_client.post(f"{door}/cancel").status_code == 200

        _agree(auth_client, weekly, starts_on="2026-02-03", **_every_paycheck())

        assert _live_dates(weekly)[:4] == [_FEB_3, _FEB_6, _FEB_20, _MAR_6]

    def test_one_paid_on_no_new_date_stays_as_it_is(self, auth_client, weekly):
        """Feb 13's paid, no payday: it is a payment made, and Feb 6's is the new repeat's."""
        _pay(auth_client, row_answering(weekly, _FEB_13))

        _agree(auth_client, weekly, starts_on="2026-02-03", **_every_paycheck())

        assert _live_dates(weekly)[:4] == [_FEB_3, _FEB_6, _FEB_13, _FEB_20]
        assert _still_to_pay(weekly)[:3] == [_FEB_3, _FEB_6, _FEB_20]

    def test_the_day_typed_is_one_still_to_be_paid(self, auth_client, weekly):
        """Feb 6 typed, with Feb 6's paid: refused in words."""
        _pay(auth_client, row_answering(weekly, _FEB_6))

        _refused_with(
            auth_client, weekly, "There is already one of these on Feb 6, 2026",
            starts_on="2026-02-06", **_every_paycheck(),
        )
