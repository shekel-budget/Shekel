"""
Shekel Budget App -- a bill still due when its repeat changes keeps the old schedule's price

Step#5216, its task#6205.  A change of how often a bill repeats leaves the old schedule's
unpaid bill due (**ruling#5684**) and starts the new one after it.  An old bill is priced on
its own due date by its own schedule (**ruling#4960**), so an amount changed in the same
save is the new schedule's: rent of $1,200.00 due Dec 15, made $600.00 every paycheck on
Dec 10, still owes $1,200.00 on Dec 15.  Before, it read $600.00.

The paydays, and the definitions made, are :mod:`tests.test_routes.test_a_change_of_rhythm`'s:
every second Friday from Nov 28, 2025 (Dec 12, Dec 26, Jan 9, Jan 23, Feb 6, Feb 20, Mar 6).
Every figure is worked by hand from the two rulings and from the card's two Decisions on
this task (comments 3626 and 3630).
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.services import template_amount_service
from tests._card_terms import named_card
from tests._definition_edits import edit_door, post_edit, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import (
    empty_savings,
    every_row_of,
    price_read_at,
    recurring_item,
    row_answering,
)
from tests._statement_forms import form_fields
from tests._test_helpers import (
    leftover_answer_for,
    rebuild_calendar,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes.test_a_change_of_rhythm import _repeats, _still_to_pay, _taken_over
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_schedule_takes_its_rows_into_its_line import (
    _added_again,
    _cleared,
)
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_card_repeating_row_moved import _move

_DEC_1 = date(2025, 12, 1)
_DEC_10 = date(2025, 12, 10)
_DEC_11 = date(2025, 12, 11)
_DEC_12 = date(2025, 12, 12)
_DEC_15 = date(2025, 12, 15)
_DEC_20 = date(2025, 12, 20)
_JAN_1 = date(2026, 1, 1)
_JAN_9 = date(2026, 1, 9)
_JAN_23 = date(2026, 1, 23)
_FEB_1 = date(2026, 2, 1)
_FEB_6 = date(2026, 2, 6)
_FEB_20 = date(2026, 2, 20)
_MAR_1 = date(2026, 3, 1)
_MAR_6 = date(2026, 3, 6)

_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD
_EVERY_MONTH = RecurrenceUnitEnum.MONTH


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to May 29, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


class TestTheAmountIsTheNewSchedules:
    """The amount changed with the repeat prices the new schedule's bills alone."""

    def test_the_bill_still_due_keeps_its_price(self, auth_client, seed_user, kind):
        """$1,200.00 due Dec 15, made $600.00 every paycheck on Dec 10.

        Dec 15 covers December, so the first $600.00 is Jan 9's.  Through Jan 23:
        1,200 + 600 + 600 = $2,400.00.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, rent, amount="600.00", **_repeats(_EVERY_PAYCHECK))

            assert _still_to_pay(rent)[:3] == [_DEC_15, _JAN_9, _JAN_23]
            assert [
                price_read_at(row_answering(rent, day), _DEC_10) for day in (
                    _DEC_15, _JAN_9, _JAN_23,
                )
            ] == [Decimal("1200.00"), Decimal("600.00"), Decimal("600.00")]

    def test_the_amount_stated_the_next_day_leaves_it_too(
        self, auth_client, seed_user, kind,
    ):
        """The repeat changed on Dec 10 and the amount on Dec 11: Dec 15 is still $1,200.00.

        An amount belongs to the schedule it is typed for, whichever save says it.  The
        Amount box shows the new schedule's price.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, rent, **_repeats(_EVERY_PAYCHECK))

            assert price_read_at(row_answering(rent, _JAN_9), _DEC_10) == Decimal("1200.00")
        with signed_in_on(auth_client, _DEC_11):
            save_edit(auth_client, rent, amount="600.00")

            assert [
                price_read_at(row_answering(rent, day), _DEC_11) for day in (_DEC_15, _JAN_9)
            ] == [Decimal("1200.00"), Decimal("600.00")]
            page = auth_client.get(f"{edit_door(rent)}/edit").data.decode()
            assert dict(form_fields(page, edit_door(rent)))["amount"] == "600.00"

    def test_a_later_date_typed_is_taken_at_its_word(self, auth_client, seed_user, kind):
        """$600.00 from Mar 1: the paychecks before it, Jan 9 to Feb 20, cost $1,200.00."""
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            save_edit(
                auth_client, rent, amount="600.00", effective_from=_MAR_1.isoformat(),
                **_repeats(_EVERY_PAYCHECK),
            )

            assert [
                price_read_at(row_answering(rent, day), _DEC_10)
                for day in (_DEC_15, _JAN_9, _JAN_23, _FEB_6, _FEB_20, _MAR_6)
            ] == [Decimal("1200.00")] * 5 + [Decimal("600.00")]

    def test_a_schedule_begun_with_the_bill_still_due(self, auth_client, seed_user, kind):
        """Rent due Dec 15, $600.00 a paycheck starting with it, on Dec 13: Dec 15 is $600.00."""
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, date(2025, 12, 13)):
            save_edit(
                auth_client, rent, amount="600.00", next_due_taken_by="1",
                **_repeats(_EVERY_PAYCHECK),
            )

            assert _still_to_pay(rent)[:2] == [_DEC_15, date(2025, 12, 26)]
            assert price_read_at(row_answering(rent, _DEC_15), _DEC_15) == Decimal("600.00")

    def test_an_envelope_begun_on_the_payday_just_gone(self, auth_client, seed_user):
        """The same rent made an envelope: it covers Dec 12's paycheck, so Dec 12 is $600.00.

        The new schedule's first was due yesterday, and the amount starts there and not today.
        """
        rent = recurring_item(seed_user, "bill", MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, date(2025, 12, 13)):
            save_edit(
                auth_client, rent, amount="600.00", next_due_taken_by="1",
                leftover_answer_id=str(leftover_answer_for(is_envelope=True)),
                **_repeats(_EVERY_PAYCHECK),
            )

            assert _still_to_pay(rent)[:2] == [_DEC_12, date(2025, 12, 26)]
            assert price_read_at(row_answering(rent, _DEC_12), _DEC_12) == Decimal("600.00")


class TestARiseAlreadyStated:
    """Rent of $1,200.00 with $1,300.00 stated from Feb 1, made every paycheck on Dec 10."""

    @pytest.fixture(name="rent")
    def _rent(self, seed_user, kind):
        """The rent, due the 15th, its rise stated."""
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        state_template_price(rent, Decimal("1300.00"), effective_on=_FEB_1)
        db.session.commit()
        return rent

    def test_it_carries_on_where_the_amount_is_left_alone(self, auth_client, rent):
        """Nothing was said about the amount, so Feb 6 costs the $1,300.00 stated for it."""
        with signed_in_on(auth_client, _DEC_10):
            page = save_edit(auth_client, rent, **_repeats(_EVERY_PAYCHECK))

            assert [
                price_read_at(row_answering(rent, day), _DEC_10) for day in (
                    _DEC_15, _JAN_23, _FEB_6,
                )
            ] == [Decimal("1200.00"), Decimal("1200.00"), Decimal("1300.00")]
            assert "no longer lists" not in page

    def test_it_stops_where_the_amount_is_changed(self, auth_client, rent):
        """$1,300.00 a month from February is not $1,300.00 a paycheck, and the page says so.

        One save is one change to the counter the open forms are checked against.
        """
        with signed_in_on(auth_client, _DEC_10):
            before = rent.version_id
            page = save_edit(
                auth_client, rent, amount="600.00", **_repeats(_EVERY_PAYCHECK),
            )

            assert [
                price_read_at(row_answering(rent, day), _DEC_10) for day in (
                    _DEC_15, _JAN_23, _FEB_6,
                )
            ] == [Decimal("1200.00"), Decimal("600.00"), Decimal("600.00")]
            assert (
                "no longer lists $1,300.00 from Feb 1, 2026, because that was the amount "
                "for how often it repeated before."
            ) in page
            assert "because it is already" not in page
            assert rent.version_id == before + 1


class TestWhichPriceABillTheLineTakesInReads:
    """A bill already due keeps its own price; one still to come is the new schedule's."""

    def test_one_still_to_come_follows_a_later_change(self, auth_client, seed_user, kind):
        """Every 2 months at $2,400.00 from Mar 1, then $1,300.00 on Dec 12 (Decision 3630).

        December is paid, so the dates are Jan 1, Mar 1 and May 1, and January's bill of the
        old schedule answers Jan 1.  It costs $1,200.00 on Dec 10, before the amount
        starts, and $1,300.00 once that is stated.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            _pay(auth_client, row_answering(rent, _DEC_1))
            january = row_answering(rent, _JAN_1).id
            save_edit(
                auth_client, rent, amount="2400.00", effective_from=_MAR_1.isoformat(),
                **_repeats(_EVERY_MONTH, 2),
            )

            assert _still_to_pay(rent) == [_JAN_1, _MAR_1, date(2026, 5, 1)]
            assert row_answering(rent, _JAN_1).id == january
            assert [
                price_read_at(row_answering(rent, day), _DEC_10) for day in (_JAN_1, _MAR_1)
            ] == [Decimal("1200.00"), Decimal("2400.00")]
        with signed_in_on(auth_client, _DEC_12):
            save_edit(auth_client, rent, amount="1300.00")

            assert [
                price_read_at(row_answering(rent, day), _DEC_12) for day in (_JAN_1, _MAR_1)
            ] == [Decimal("1300.00"), Decimal("2400.00")]

    @pytest.mark.parametrize("today, typed, costs", [
        (_DEC_20, {}, "1200.00"),
        (_DEC_15, {}, "600.00"),
        (_DEC_20, {"amount": "700.00", "effective_from": "2025-12-14"}, "700.00"),
    ], ids=[
        "already due", "due today", "already due, and an amount typed from before it",
    ])
    def test_a_schedule_stopped_and_added_again(
        self, auth_client, seed_user, today, typed, costs,
    ):
        """Dec 15's $1,200.00, left when $600.00 a paycheck began, is taken into a third schedule.

        Its schedule is cleared and a monthly one added from Dec 15, a copy of whose prices
        it opens (task#6441).
        Due before today it is the first schedule's bill at $1,200.00; due today it is the
        new schedule's, at the $600.00 in effect since Dec 10; and a price typed from Dec 14
        reaches it.  A bill alone: a transfer's page deletes what is unpaid with the schedule.
        """
        rent = recurring_item(seed_user, "bill", MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, rent, amount="600.00", **_repeats(_EVERY_PAYCHECK))
        with signed_in_on(auth_client, today):
            _cleared(auth_client, rent)
            _added_again(auth_client, rent, _DEC_15, **typed)

            december = row_answering(rent, _DEC_15)
            assert december.place_in_line is not None
            assert price_read_at(december, today) == Decimal(costs)

    def test_one_put_on_a_card_in_the_same_save_keeps_it(self, auth_client, seed_user):
        """The first case above, the schedule added on Dec 20 with the bill put on the Visa.

        It comes onto the card that day, so it is due Dec 20 there (**ruling#4836**).  It was
        an old bill before the save, so it costs what it did: $1,200.00 (the card's Decision
        on which day says so).
        """
        rent = recurring_item(seed_user, "bill", MONTHLY, _DEC_15, "1200.00")
        visa = named_card(seed_user)
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, rent, amount="600.00", **_repeats(_EVERY_PAYCHECK))
        with signed_in_on(auth_client, _DEC_20):
            _cleared(auth_client, rent)
            _added_again(auth_client, rent, _DEC_15, account_id=str(visa.id))

            december = row_answering(rent, _DEC_15)
            assert december.place_in_line is not None
            assert (december.account_id, december.due_date) == (visa.id, _DEC_20)
            assert price_read_at(december, _DEC_20) == Decimal("1200.00")

    def test_two_bills_on_one_date_both_keep_the_old_price(self, seed_user):
        """Two live rows due Feb 1 leave the line together, each on the old schedule's prices.

        Until a new line takes one in (task#6406).  March's row is put on Feb 1 by hand here.
        The new schedule's prices open as its line begins, not here (task#6441).
        """
        rent = recurring_item(seed_user, "bill", MONTHLY, _DEC_1, "1200.00")
        row_answering(rent, _MAR_1).occurs_on = _FEB_1
        db.session.commit()

        _taken_over(rent, 3, _FEB_1)
        db.session.commit()

        assert template_amount_service.current_series(rent) == 1
        assert sorted(
            (row.place_in_line is not None, row.series_number)
            for row in every_row_of(rent).values() if row.occurs_on == _FEB_1
        ) == [(False, 1), (False, 1)]


class TestThePriceQuestion:
    """A row changed by hand is asked about the new amount only where it could follow it."""

    def test_an_old_bill_is_not_asked(self, auth_client, seed_user, kind, paydays):
        """Dec 15's, moved by hand into Dec 26's paycheck: nothing is asked, and it is $1,200.00.

        Following could not make it $600.00: that is what a paycheck costs.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_15, "1200.00")
        with signed_in_on(auth_client, _DEC_10):
            _move(auth_client, row_answering(rent, _DEC_15), paydays[2])

            save_edit(auth_client, rent, amount="600.00", **_repeats(_EVERY_PAYCHECK))

            december = row_answering(rent, _DEC_15)
            assert december.pay_period_id == paydays[2].id
            assert price_read_at(december, _DEC_10) == Decimal("1200.00")

    @pytest.mark.parametrize("moved", [False, True], ids=["amount alone", "account too"])
    def test_the_page_names_the_day_the_amount_starts(self, auth_client, seed_user, moved):
        """A day gone by typed beside a new repeat: $600.00 starts today, Dec 10.

        Dec 5 was typed.  The account moves from that day, so a page saying both names both.
        """
        rent = recurring_item(seed_user, "bill", MONTHLY, _DEC_1, "1200.00")
        savings = empty_savings(seed_user)
        with signed_in_on(auth_client, _DEC_10):
            _pay(auth_client, row_answering(rent, _DEC_1))
            _type_over(auth_client, row_answering(rent, _FEB_1), "1250.00")
            account = {"account_id": str(savings.id)} if moved else {}

            page = post_edit(
                auth_client, rent, amount="600.00", effective_from="2025-12-05",
                **_repeats(_EVERY_PAYCHECK), **account,
            ).data.decode()

        said = " ".join(re.sub("<[^>]+>", " ", page).split())
        assert (
            "to $600.00 from Dec 10, 2025 and moved it to Savings , effective Dec 05, 2025."
            if moved else "to $600.00 , effective Dec 10, 2025."
        ) in said
