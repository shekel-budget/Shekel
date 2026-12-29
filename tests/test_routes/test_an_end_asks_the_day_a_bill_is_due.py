"""
Shekel Budget App -- an end is asked of the day a bill is due, not of a day gone by

Step#5216, its task#6585.  A bill whose new date has passed keeps the day it had
(**ruling#5204**), so the schedule gives its place one day and its row another.  An end typed
afterwards was asked of the schedule's: $100.00 due Feb 25 with "the 10th" typed on Feb 16 stayed
due after "ends Feb 20", and $100.00 due Feb 14 with Feb 17 typed on Feb 18 was dropped by "ends
Feb 15" with nothing said, then came back on Feb 17 once the end was taken away.

The new dates begin with the first bill they really give a day, so such a bill keeps the dates
it had and is judged by them like any other (step#5218), and "Never" plans it again.  A card
payment left on its old day by corrected terms has no such dates, only its row: once stopped it
is gone for good, and the page says so.

Paychecks are ``seed_periods``'s ten, every second Friday from Jan 2, 2026 (... Jan 30, Feb 13,
Feb 27 ...), the last ending May 21.  Every figure is worked by hand.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._empty import EMPTY_LIST
from tests._events import transferred
from tests._held_clock import signed_in_on
from tests._recurring_items import recurring_item, row_answering
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _starts
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _each, _on, _to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_schedule_takes_its_rows_into_its_line import _repriced
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _card_with_payment,
    _corrected,
)
from tests.test_routes.test_an_end_before_the_current_dates import (
    _NEVER,
    _ended,
    _ends,
)
from tests.test_routes.test_an_older_bill_outlives_an_end_the_app_set import _pressed
from tests.test_routes.test_the_next_due_box import _refused_with

pytestmark = pytest.mark.usefixtures("seed_periods")

_JAN_14 = date(2026, 1, 14)
_JAN_25 = date(2026, 1, 25)
_JAN_27 = date(2026, 1, 27)
_FEB_10 = date(2026, 2, 10)
_FEB_11 = date(2026, 2, 11)
_FEB_14 = date(2026, 2, 14)
_FEB_15 = date(2026, 2, 15)
_FEB_16 = date(2026, 2, 16)
_FEB_17 = date(2026, 2, 17)
_FEB_18 = date(2026, 2, 18)
_FEB_20 = date(2026, 2, 20)
_FEB_25 = date(2026, 2, 25)
_FEB_27 = date(2026, 2, 27)
_FEB_28 = date(2026, 2, 28)

_HUNDRED = Decimal("100.00")
_TWO_HUNDRED = Decimal("200.00")

#: What "Never" leaves due of the 10th and of the 17th, from March on.
_TENTHS = _each(_on(10, 3, 4, 5), _HUNDRED)
_SEVENTEENTHS = _each(_on(17, 3, 4, 5), _HUNDRED)


def _after(count):
    """What the form posts for "Ends after *count* times"."""
    return {"recurrence_end_mode": "after_occurrences", "max_occurrences": str(count)}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="kept_after")
def _kept_after(auth_client, seed_user, kind):
    """Make the bill of a case and leave it due on its old day; called while signed in.

    $100.00 a month from *first*, moved on *today* to a day gone by: from Jan 25 the 10th is
    typed, so Feb 25's stays and Mar 10's is next; from the 14th it is Feb 17, so Feb 14's stays
    and Mar 17's is next.  January's is paid where it has one.
    """
    def made(first, today):
        bill = recurring_item(seed_user, kind, MONTHLY, first, "100.00")
        typed, kept = (
            (_FEB_10, _FEB_25) if first.day == _FEB_25.day else (_FEB_17, _FEB_14)
        )
        if first < kept:
            _pay(auth_client, row_answering(bill, first))
        save_edit(auth_client, bill, starts_on=typed.isoformat())
        assert _to_pay(bill, today) == _each([kept, *_on(typed.day, 3, 4, 5)], _HUNDRED)
        # The bill kept has the dates it had, so the new ones begin with March's: the 3rd
        # counted from January, the 2nd from February.
        assert _starts(bill) == (date(2026, 3, typed.day), 3 if first < kept else 2)
        return bill
    return made


class TestOneDueAfterTheEnd:
    """Feb 25's $100.00, the 10th typed for it: "ends Feb 20" leaves nothing due."""

    @pytest.fixture(name="today", params=[_FEB_11, _FEB_16])
    def _today(self, request):
        """While Feb 10's paycheck is open, and once it has ended."""
        return request.param

    @pytest.fixture(name="bill")
    def _bill(self, auth_client, kept_after, today):
        """The bill, on *today*."""
        with signed_in_on(auth_client, today):
            return kept_after(_JAN_25, today)

    @pytest.mark.parametrize("end", [
        _ends(_FEB_20), _ends(date(2026, 2, 5)), _after(1),
    ])
    def test_it_goes_and_never_brings_it_back(self, auth_client, bill, today, end):
        """A rename plans nothing on Feb 10; "Never" plans Feb 25 again, and still no Feb 10.

        "Ends Feb 5" and "after 1 time" stop both of its days.
        """
        with signed_in_on(auth_client, today):
            assert _ended(auth_client, bill, today, **end) == EMPTY_LIST
            assert _ended(auth_client, bill, today, name="Renamed") == EMPTY_LIST

            save_edit(auth_client, bill, **_NEVER)
            assert _to_pay(bill, today) == [(_FEB_25, _HUNDRED), *_TENTHS]

    @pytest.mark.parametrize("end", [_ends(_FEB_28), _after(2)])
    def test_an_end_that_leaves_it_moves_no_start(self, auth_client, bill, today, end):
        """The end is after its day, so it stays, and the dates begin where they did."""
        with signed_in_on(auth_client, today):
            assert _ended(auth_client, bill, today, **end) == [(_FEB_25, _HUNDRED)]
            assert _starts(bill) == (date(2026, 3, 10), 3)

            save_edit(auth_client, bill, **_NEVER)
            assert _to_pay(bill, today) == [(_FEB_25, _HUNDRED), *_TENTHS]

    def test_one_changed_by_hand_is_asked_about(self, auth_client, bill, today):
        """Typed as $80.00: the save asks whether to keep it."""
        with signed_in_on(auth_client, today):
            _repriced(row_answering(bill, _FEB_25), Decimal("80.00"))

            listed = listed_by(auth_client, bill, **_ends(_FEB_20))

            assert "You changed Feb 25, 2026 by hand" in listed.text

    def test_one_deleted_is_not_planned_again(self, auth_client, bill, today):
        """Feb 25's deleted, then ended Feb 20: "Never" plans nothing in February."""
        with signed_in_on(auth_client, today):
            delete_by_its_popover(auth_client, row_answering(bill, _FEB_25))
            assert _ended(auth_client, bill, today, **_ends(_FEB_20)) == EMPTY_LIST

            save_edit(auth_client, bill, **_NEVER)
            assert _to_pay(bill, today) == _TENTHS


class TestOneDueBeforeTheEnd:
    """Feb 14's $100.00, Feb 17 typed for it on Feb 18: "ends Feb 15" leaves it due."""

    @pytest.mark.parametrize("first", [_JAN_14, _FEB_14])
    def test_it_stays_on_its_day(self, auth_client, kept_after, first):
        """Through the end, a rename and "Never", with a bill before it or as the first.

        As the first the save was refused, as before a first bill on Feb 17.
        """
        with signed_in_on(auth_client, _FEB_18):
            bill = kept_after(first, _FEB_18)
            only = [(_FEB_14, _HUNDRED)]

            assert _ended(auth_client, bill, _FEB_18, **_ends(_FEB_15)) == only
            assert _ended(auth_client, bill, _FEB_18, name="Renamed") == only

            save_edit(auth_client, bill, **_NEVER)
            assert _to_pay(bill, _FEB_18) == [*only, *_SEVENTEENTHS]

    def test_an_end_typed_while_it_is_archived(self, auth_client, kept_after):
        """Its row is hidden and not gone: unarchived, Feb 14's is due."""
        with signed_in_on(auth_client, _FEB_18):
            bill = kept_after(_JAN_14, _FEB_18)
            _pressed(auth_client, bill, "archive")
            save_edit(auth_client, bill, **_ends(_FEB_15))
            _pressed(auth_client, bill, "unarchive")

            assert _to_pay(bill, _FEB_18) == [(_FEB_14, _HUNDRED)]

    def test_one_paid_then_marked_unpaid(self, auth_client, kept_after, kind):
        """Paid when "ends Feb 15" is typed and marked unpaid after it, a rename leaves it."""
        with signed_in_on(auth_client, _FEB_18):
            bill = kept_after(_JAN_14, _FEB_18)
            february = row_answering(bill, _FEB_14)
            _pay(auth_client, february)
            assert _ended(auth_client, bill, _FEB_18, **_ends(_FEB_15)) == EMPTY_LIST
            door = "transfers/instance" if kind == "transfer" else "transactions"
            assert auth_client.patch(f"/{door}/{february.id}", data={
                "status_id": ref_cache.status_id(StatusEnum.PROJECTED),
            }).status_code == 200

            save_edit(auth_client, bill, name="Renamed")

            assert _to_pay(bill, _FEB_18) == [(_FEB_14, _HUNDRED)]


class TestAnEndBeforeEveryBill:
    """Refused by the day the first bill is due, and nothing is saved."""

    @pytest.mark.parametrize("first, today, end", [
        (_FEB_25, _FEB_16, _FEB_20), (_FEB_14, _FEB_18, date(2026, 2, 13)),
    ])
    def test_it_names_the_day_the_first_is_due(
        self, auth_client, kept_after, *, first, today, end,
    ):
        """Not Feb 10 or Feb 17, the days gone by.  The list and the save say the same."""
        sentence = (
            f"This stops repeating on {end:%b %-d, %Y}, "
            f"before it first happens on {first:%b %-d, %Y}, so it would never happen. "
            "Choose a later end date. To stop it now, archive it."
        )
        with signed_in_on(auth_client, today):
            bill = kept_after(first, today)
            before = _to_pay(bill, today), _starts(bill)

            assert sentence in listed_by(auth_client, bill, **_ends(end)).refusal
            _refused_with(auth_client, bill, sentence, **_ends(end))

            assert (_to_pay(bill, today), _starts(bill)) == before


def test_a_date_after_a_short_month_keeps_the_day_it_means(auth_client, seed_user, kind):
    """Jan 25 paid and "Jan 31" typed on Feb 3; ended Jan 28, "Never" gives Feb 28 and Mar 31.

    January's day is within the end and the 31st is not, so the dates begin with February's,
    whose last day is the 28th and which is still read as the 31st.
    """
    today = date(2026, 2, 3)
    bill = recurring_item(seed_user, kind, MONTHLY, _JAN_25, "100.00")
    with signed_in_on(auth_client, today):
        _pay(auth_client, row_answering(bill, _JAN_25))
        save_edit(auth_client, bill, starts_on="2026-01-31")
        due = _each([_FEB_28, date(2026, 3, 31), date(2026, 4, 30)], _HUNDRED)
        assert _to_pay(bill, today) == due

        assert _ended(auth_client, bill, today, **_ends(date(2026, 1, 28))) == EMPTY_LIST
        assert _starts(bill) == (_FEB_28, 2)

        save_edit(auth_client, bill, **_NEVER)
        assert _to_pay(bill, today) == due


class TestTheStartIsLeftAlone:
    """Only a bill on another day than its schedule's, and one gone by, moves the start."""

    def test_past_a_bill_on_its_own_day(self, auth_client, seed_user, kind):
        """Feb 14's is where the schedule puts it, so "Never" gives it back after "ends Feb 10"."""
        bill = recurring_item(seed_user, kind, MONTHLY, _JAN_14, "100.00")
        with signed_in_on(auth_client, _FEB_18):
            _pay(auth_client, row_answering(bill, _JAN_14))

            assert _ended(auth_client, bill, _FEB_18, **_ends(_FEB_10)) == EMPTY_LIST
            assert _starts(bill) == (_JAN_14, 1)

            save_edit(auth_client, bill, **_NEVER)
            assert _to_pay(bill, _FEB_18) == _each(_on(14, 2, 3, 4, 5), _HUNDRED)

    def test_past_one_paid_early(self, auth_client, seed_user, kind):
        """Mar 25's paid on Feb 16, then the 20th typed for February: its Mar 20 is to come."""
        bill = recurring_item(seed_user, kind, MONTHLY, _JAN_25, "100.00")
        with signed_in_on(auth_client, _FEB_16):
            for day in (_JAN_25, date(2026, 3, 25)):
                _pay(auth_client, row_answering(bill, day))
            save_edit(auth_client, bill, starts_on="2026-02-20")
            assert _starts(bill) == (_FEB_20, 2)

            assert _ended(auth_client, bill, _FEB_16, **_ends(_FEB_25)) == [
                (_FEB_20, _HUNDRED),
            ]
            assert _starts(bill) == (_FEB_20, 2)


class TestACardPaymentWhoseTermsWereCorrected:
    """$200.00 on each due date, the 27th: Feb 27's stays where its new day has passed."""

    @staticmethod
    def _kept(client, seed_user, today, due):
        """The card and its payment on *today*, January's paid, due on *due*'s day from now on."""
        card, payment = _card_with_payment(seed_user)
        transferred(row_answering(payment, _JAN_27))
        db.session.commit()
        _corrected(client, card, payment_due_on=due.isoformat())
        assert _to_pay(payment, today)[:2] == _each(
            [_FEB_27, due.replace(month=3)], _TWO_HUNDRED,
        )
        return card, payment

    @pytest.mark.parametrize("corrected, end, days", [
        ((date(2026, 2, 22), date(2026, 1, 20)), _FEB_25, []),
        ((date(2026, 3, 1), date(2026, 1, 28)), _FEB_27, [_FEB_27]),
    ])
    def test_the_end_asks_the_day_it_is_due(
        self, auth_client, seed_user, *, corrected, end, days,
    ):
        """Corrected to the 20th, "ends Feb 25" drops it; to the 28th, "ends Feb 27" leaves it."""
        today, due = corrected
        left = _each(days, _TWO_HUNDRED)
        with signed_in_on(auth_client, today):
            _card, payment = self._kept(auth_client, seed_user, today, due)

            assert (
                "Feb 27, 2026 ($200.00) will no longer be due. "
                "Removing this end later won't bring it back."
                in listed_by(auth_client, payment, **_ends(end)).text
            ) == (not days)
            assert _ended(auth_client, payment, today, **_ends(end)) == left
            assert _ended(auth_client, payment, today, name="Visa") == left

            save_edit(auth_client, payment, **_NEVER)
            assert _to_pay(payment, today)[:len(left) + 1] == [
                *left, (due.replace(month=3), _TWO_HUNDRED),
            ]

    def _corrected_twice(self, client, seed_user, *between):
        """Due the 20th from Feb 22, each of *between* saved, then due the 25th on Feb 23."""
        first, second = date(2026, 2, 22), date(2026, 2, 23)
        with signed_in_on(client, first):
            card, payment = self._kept(client, seed_user, first, date(2026, 1, 20))
            for end in between:
                save_edit(client, payment, **end)
        with signed_in_on(client, second):
            _corrected(client, card, payment_due_on="2026-01-25")
            return _to_pay(payment, second)

    def test_one_dropped_does_not_come_back_with_new_terms(self, auth_client, seed_user):
        """Dropped by "ends Feb 25", then "Never": Mar 25's is next, and none is due Feb 25."""
        assert self._corrected_twice(
            auth_client, seed_user, _ends(_FEB_25), _NEVER,
        ) == _each(_on(25, 3, 4), _TWO_HUNDRED)

    @pytest.mark.parametrize("between", [(), (_ends(date(2026, 4, 30)),)])
    def test_a_second_correction_still_moves_it(self, auth_client, seed_user, between):
        """Feb 27's is due Feb 25 (**ruling#2671**), with "ends Apr 30" typed between or not.

        That end admits both its days, so the start its statement is counted from stays.
        """
        assert self._corrected_twice(auth_client, seed_user, *between) == _each(
            _on(25, 2, 3, 4), _TWO_HUNDRED,
        )
