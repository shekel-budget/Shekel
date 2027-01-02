"""
Shekel Budget App -- a schedule added asks about a row changed by hand it has nothing for

Step#5216, its task#6441.  A transfer whose schedule was stopped is given
a schedule.  The save asked nothing about a row its owner had changed by hand that the new
schedule had nothing for, and one only moved to another paycheck went from $100.00 to the new
schedule's $250.00 without a word.  Now it is asked about as at a change of schedule
(task#6204), and one that stays costs what it did (the card's Decisions on this task).

**The transfer** (:func:`_paid_four`): $100.00 every paycheck from Jan 9, four paid, today
Feb 21.  Paydays are every second Friday from Nov 28, 2025 (Feb 20, Mar 6, Mar 20, Apr 3,
Apr 17) to Jul 24, 2026, whose paycheck ends Aug 6, so a schedule on the 25th from Mar 25 has
five dates in the saved paychecks.  A bill's page has no way to stop its schedule, and a
one-time bill's rows are purchases of their own, which no schedule takes away (task#8006), so
none of them is asked about.
"""

import html
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.services import one_off
from app.services.balance_at import BalanceContext
from app.services.off_schedule import by_hand_off_schedule
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from tests._companions import text_of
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
    derived_span,
    one_off_row_of,
    rebuild_calendar,
    row_to_place,
    state_template_price,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_routes._notices import LEFT_IN_PLACE
from tests.test_routes._repeats_on_page import unmodelled_unit_id
from tests.test_routes._row_cards import submit_row_card
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _answered, _type_over
from tests.test_routes.test_card_repeating_row_moved import _move

_JAN_9 = date(2026, 1, 9)
_FEB_6 = date(2026, 2, 6)
_FEB_20 = date(2026, 2, 20)
_FEB_21 = date(2026, 2, 21)
_MAR_6 = date(2026, 3, 6)
_MAR_20 = date(2026, 3, 20)
_APR_3 = date(2026, 4, 3)
_APR_6 = date(2026, 4, 6)
_APR_17 = date(2026, 4, 17)
_JUN_1 = date(2026, 6, 1)
#: The dates a monthly schedule from Mar 25 has in the saved paychecks.
_MONTHLY_DATES = tuple(date(2026, month, 25) for month in range(3, 8))


def _monthly(starts_on="2026-03-25", **typed):
    """What the form posts to repeat every month from *starts_on*, *typed* beside it."""
    return {"starts_on": starts_on, **_repeats(RecurrenceUnitEnum.MONTH), **typed}


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """``{payday: its paycheck}``: every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    periods = rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)
    return {period.start_date: period for period in periods}


@pytest.fixture(name="on_feb_21", autouse=True)
def _on_feb_21(auth_client):
    """Today is Feb 21, inside Feb 20's paycheck."""
    with signed_in_on(auth_client, _FEB_21):
        yield


@pytest.fixture(name="paying")
def _paid_four(auth_client, seed_user):
    """$100.00 every paycheck from Jan 9, its first four paid."""
    paying = recurring_item(seed_user, "transfer", EVERY_PERIOD, _JAN_9, "100.00")
    for day in (_JAN_9, date(2026, 1, 23), _FEB_6, _FEB_20):
        _pay(auth_client, row_answering(paying, day))
    return paying


def _one_time_transfer(seed_user, period, price, *, made_on):
    """A one-time transfer due on *period*'s payday, its price typed on *made_on*."""
    template = place_one_time_transfer(
        OneTimeTransferToPlace(
            user_id=seed_user["user"].id, from_account_id=seed_user["account"].id,
            to_account_id=empty_savings(seed_user).id, name="New tires",
            amount=Decimal(price), category_id=None,
        ),
        derived_span(period), scenario_id=seed_user["scenario"].id,
    ).template
    first, = template.amount_versions
    first.created_at = datetime(
        made_on.year, made_on.month, made_on.day, 17, tzinfo=timezone.utc,
    )
    db.session.commit()
    return template


def _stopped(client, paying, **typed):
    """Choose "Does not repeat" on the edit page and save it."""
    save_edit(client, paying, recurrence_unit="", **typed)
    assert paying.recurrence_rule is None


def _owed(definition):
    """``(day, amount)`` of each live unpaid row, by day and then by amount.

    The date of a schedule it answers, or the day one that answers none is due.
    """
    return sorted(
        (row.occurs_on or row.due_date, price_read_at(row, _FEB_21))
        for row in every_row_of(definition).values()
        if not row.is_deleted and not row.status.is_settled
    )


def _at(amount, *days):
    """``(day, amount)`` of *days*, each at *amount*."""
    return [(day, Decimal(amount)) for day in days]


def _asked_about(client, definition, **typed):
    """The rows the save's page asks about, and its text; nothing is saved."""
    response = post_edit(client, definition, **typed)
    db.session.expire_all()
    asked = {
        int(name.removeprefix("conflict_decision_"))
        for name, _ in form_fields(response.data.decode(), edit_door(definition))
        if name.startswith("conflict_decision_")
    }
    return asked, html.unescape(text_of(response.data.decode()))


def _keep(row):
    """The "keep" answer for *row*."""
    return {f"conflict_decision_{row.id}": "keep"}


def _asks_nothing_more(client, definition):
    """Save a new name, then a new amount: neither asks, and what was kept stays as it was."""
    kept = [row for row in every_row_of(definition).values()
            if row.is_override and row.place_in_line is None and not row.is_deleted]
    before = {row.id: (row.occurs_on, price_read_at(row, _FEB_21)) for row in kept}
    assert before
    save_edit(client, definition, name=f"{definition.name} again")
    save_edit(client, definition, amount="275.00")
    assert before == {
        row.id: (row.occurs_on, price_read_at(row, _FEB_21)) for row in every_row_of(
            definition,
        ).values()
        if row.id in before
    }


class TestARowChangedByHand:
    """Apr 3's, changed by hand and left when the transfer stopped, then the 25th from Mar 25."""

    @pytest.mark.parametrize("amount, monthly", [
        ({}, "100.00"), ({"amount": "250.00"}, "250.00"),
    ], ids=["the amount left alone", "$250.00"])
    def test_one_typed_over_is_asked_about_and_kept_at_its_amount(
        self, auth_client, paying, amount, monthly,
    ):
        """Typed as $80.00: April is $80.00 and the 25th's, once its owner says keep."""
        april = row_answering(paying, _APR_3)
        _type_over(auth_client, april, "80.00")
        _stopped(auth_client, paying)

        asked, page = _asked_about(auth_client, paying, **_monthly(**amount))
        assert asked == {april.id}
        assert "Keep $80.00" in page and "Remove it" in page
        assert paying.recurrence_rule is None, "the page saved the edit it asks about"

        _answered(auth_client, paying, _keep(april), **_monthly(**amount))
        assert _owed(paying) == sorted(
            [*_at("80.00", _APR_3), *_at(monthly, *_MONTHLY_DATES)]
        )
        _asks_nothing_more(auth_client, paying)

    def test_one_only_moved_is_kept_at_what_it_cost(self, auth_client, paying, paydays):
        """Moved to Apr 17's paycheck: $100.00 beside $250.00 a month, never $250.00."""
        april = _move(auth_client, row_answering(paying, _APR_3), paydays[_APR_17])
        _stopped(auth_client, paying)

        asked, page = _asked_about(auth_client, paying, **_monthly(amount="250.00"))
        assert asked == {april.id}
        assert "$100.00 once saved" in page
        assert "Keep $250.00" not in page

        _answered(auth_client, paying, _keep(april), **_monthly(amount="250.00"))
        assert _owed(paying) == sorted(
            [*_at("100.00", _APR_3), *_at("250.00", *_MONTHLY_DATES)]
        )
        assert row_answering(paying, _APR_3).pay_period_id == paydays[_APR_17].id
        _asks_nothing_more(auth_client, paying)

    def test_removed_it_goes(self, auth_client, paying, paydays):
        """Answered "Remove it": the schedule's dates alone, and a rename brings nothing back."""
        april = _move(auth_client, row_answering(paying, _APR_3), paydays[_APR_17])
        _stopped(auth_client, paying)

        _answered(
            auth_client, paying, {f"conflict_decision_{april.id}": "use"},
            **_monthly(amount="250.00"),
        )

        assert _owed(paying) == _at("250.00", *_MONTHLY_DATES)
        save_edit(auth_client, paying, name="Rent again")
        assert _owed(paying) == _at("250.00", *_MONTHLY_DATES)

    def test_one_kept_is_asked_about_once_more_after_a_stop(self, auth_client, paying):
        """Kept beside one schedule, which is then stopped: the next one asks again.

        "Keep" was beside what that schedule had due, and it is gone (the card's Decision).
        """
        april = row_answering(paying, _APR_3)
        _type_over(auth_client, april, "80.00")
        _stopped(auth_client, paying)
        _answered(auth_client, paying, _keep(april), **_monthly())
        _stopped(auth_client, paying)

        asked, _ = _asked_about(auth_client, paying, **_monthly())

        assert asked == {april.id}

class TestWhatIsNotAsked:
    """A row its owner did not change, or one that is owed whatever the schedule says."""

    def test_a_one_time_bills_purchases(self, auth_client, seed_user, paydays):
        """$120.00 due Mar 9 and a second typed down to $80.00, given $250.00 a month.

        Neither is on a date of the schedule's, so both stay owed beside it, at what each cost.
        """
        user_id = seed_user["user"].id
        bill = one_off_row_of(
            paydays[_MAR_6], name="Party", amount=Decimal("120.00"), user_id=user_id,
            account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=seed_user["categories"]["Rent"].id, due_date=date(2026, 3, 9),
        ).template
        second = one_off.place_row_of(
            bill, calendar_for(user_id).period_by_id(paydays[_APR_3].id),
            row_to_place("120.00", due_date=_APR_6),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()
        typed = submit_row_card(auth_client, second, estimated_amount="80.00")
        assert typed.status_code == 200, typed.data[:400]

        save_edit(auth_client, bill, **_monthly(amount="250.00"))

        assert _owed(bill) == sorted([
            *_at("120.00", date(2026, 3, 9)), *_at("80.00", _APR_6),
            *_at("250.00", *_MONTHLY_DATES),
        ])

        save_edit(auth_client, bill, name="Party again")
        save_edit(auth_client, bill, amount="275.00")
        assert _owed(bill) == sorted([
            *_at("120.00", date(2026, 3, 9)), *_at("80.00", _APR_6),
            *_at("275.00", *_MONTHLY_DATES),
        ])

    def test_one_holding_a_note_is_named_and_keeps_its_price(self, auth_client, paying):
        """Apr 3's note keeps it, at the $100.00 it cost, and the notice says why."""
        row_answering(paying, _APR_3).notes = "ask about the fee"
        db.session.commit()
        # A date typed later than Apr 3 leaves it when the schedule stops.
        _stopped(auth_client, paying, effective_from="2026-04-20")

        landed = save_edit(auth_client, paying, **_monthly(amount="250.00"))

        assert LEFT_IN_PLACE in landed
        assert "or it keeps the price it had before this schedule began." in landed
        assert _owed(paying) == sorted(
            [*_at("100.00", _APR_3), *_at("250.00", *_MONTHLY_DATES)]
        )
        save_edit(auth_client, paying, name="Rent again")
        assert price_read_at(row_answering(paying, _APR_3), _FEB_21) == Decimal("100.00")

    def test_one_kept_off_a_repeat_the_app_cannot_read(
        self, app, auth_client, seed_user, paying,
    ):
        """No place is off the schedule already; one with a place is for the new one to ask."""
        off, on = row_answering(paying, _APR_3), row_answering(paying, _MAR_20)
        _type_over(auth_client, off, "80.00")
        _type_over(auth_client, on, "90.00")
        off.place_in_line = None
        paying.recurrence_rule.newest.unit_id = unmodelled_unit_id()
        db.session.flush()

        with app.test_request_context():
            found = by_hand_off_schedule(
                paying, BalanceContext.build(seed_user["user"].id, as_of=_FEB_21),
            )

        assert found == {off.id}


class TestTheAmountBesideIt:
    """The amount is the new schedule's, and reaches no older row but by a day typed for it."""

    @pytest.fixture(name="overdue")
    def _overdue(self, auth_client, seed_user):
        """$500.00 every paycheck, Feb 6's never paid and Feb 20's paid, then stopped."""
        paying = recurring_item(seed_user, "transfer", EVERY_PERIOD, _JAN_9, "500.00")
        for day in (_JAN_9, date(2026, 1, 23), _FEB_20):
            _pay(auth_client, row_answering(paying, day))
        _stopped(auth_client, paying)
        assert _owed(paying) == _at("500.00", _FEB_6)
        return paying

    @pytest.mark.parametrize("effective_from, costs", [
        ("", "500.00"), ("2026-02-01", "300.00"),
    ], ids=["no day typed", "a day typed before it"])
    def test_one_already_due_that_starts_it(
        self, auth_client, overdue, effective_from, costs,
    ):
        """Monthly from Feb 6 at $300.00: Feb 6's stays $500.00 unless a day typed reaches it."""
        save_edit(auth_client, overdue, **_monthly(
            "2026-02-06", amount="300.00", effective_from=effective_from,
        ))

        assert _owed(overdue)[:2] == [*_at(costs, _FEB_6), *_at("300.00", _MAR_6)]
        assert row_answering(overdue, _FEB_6).place_in_line == 1
        save_edit(auth_client, overdue, name="Rent again")
        assert _owed(overdue)[:2] == [*_at(costs, _FEB_6), *_at("300.00", _MAR_6)]

    def test_a_first_date_just_gone_costs_the_new_amount(
        self, auth_client, seed_user, paydays,
    ):
        """One $500.00 transfer due Mar 6, made $300.00 every paycheck from yesterday, Feb 20.

        The save writes Feb 20's, which no older row was for, so it is the new schedule's.
        """
        once = _one_time_transfer(seed_user, paydays[_MAR_6], "500.00", made_on=_FEB_6)

        save_edit(
            auth_client, once, starts_on="2026-02-20", amount="300.00",
            **_repeats(RecurrenceUnitEnum.PERIOD),
        )

        assert _owed(once)[:3] == _at("300.00", _FEB_20, _MAR_6, _MAR_20)

    @pytest.mark.parametrize("made_on, kept_at", [
        (_FEB_21, "250.00"), (_FEB_20, "500.00"),
    ], ids=["typed today", "typed yesterday"])
    def test_a_first_price_put_right_the_same_day(
        self, auth_client, seed_user, paydays, made_on, kept_at,
    ):
        """A one-time $500.00 due Apr 3 whose note keeps it beside $250.00 a month.

        Typed today, it was typed wrong, so it is $250.00 too (step#5313's rule).  Typed
        yesterday, $500.00 is what the transfer cost.
        """
        once = _one_time_transfer(seed_user, paydays[_APR_3], "500.00", made_on=made_on)
        transfer, = every_row_of(once).values()
        transfer.notes = "ask about the alignment"
        db.session.commit()

        landed = save_edit(auth_client, once, **_monthly(amount="250.00"))

        assert LEFT_IN_PLACE in landed
        assert _owed(once) == sorted([*_at(kept_at, _APR_3), *_at("250.00", *_MONTHLY_DATES)])

    @pytest.mark.parametrize("amount, june, said", [
        ({}, "120.00", False), ({"amount": "250.00"}, "250.00", True),
    ], ids=["the amount left alone", "$250.00"])
    def test_an_amount_stated_for_later(
        self, auth_client, paying, amount, june, said,
    ):
        """$120.00 from Jun 1 goes only where the amount is changed, and the page names it."""
        state_template_price(paying, Decimal("120.00"), effective_on=_JUN_1)
        db.session.commit()
        _stopped(auth_client, paying)

        page = html.unescape(save_edit(auth_client, paying, **_monthly(**amount)))

        assert dict(_owed(paying))[date(2026, 6, 25)] == Decimal(june)
        went = (
            "no longer lists $120.00 from Jun 1, 2026, because you set that amount before "
            "you added this schedule."
        )
        assert (went in page) is said
        assert "how often it repeated before" not in page
