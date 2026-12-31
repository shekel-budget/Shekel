"""
Shekel Budget App -- the act that puts one payday on another day (step#7747)

``pay_period_admin.put_payday_on``: what it stores, what it leaves alone and what it refuses.
Where each row and each thing that starts with a paycheck goes is
``test_rows_on_a_moved_payday.py``'s and ``test_what_starts_with_a_moved_payday.py``'s, and
which days are open ``test_payday_bounds.py``'s.  Paydays are every second Friday from Jan 2
to May 8, and today is Feb 2, inside Jan 30's paycheck.
"""

from datetime import date
from decimal import Decimal
from functools import partial
from itertools import takewhile

import pytest

from app.enums import LeftoverAnswerEnum
from app.exceptions import PayPeriodUnresolved, ValidationError
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transfer import Transfer
from app.services import pay_history_write, recurrence_engine
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import calendar_for, paydays_from
from app.services.pay_period_admin import payday_put_on, put_payday_on
from app.services.period_population import bring_active_templates_into_line
from app.services.recurrence import recurrence_spec
from app.utils.log_events import (
    EVT_ACCESS_DENIED_CROSS_USER,
    EVT_PAYDAY_MOVED,
    EVT_RESOURCE_NOT_FOUND,
)
from tests._cadences import EVERY_PERIOD, MONTHLY
from tests._card_payments import generated_on_a_fresh_pass
from tests._carried_envelopes import answer_from
from tests._empty import EMPTY_LIST
from tests._events import bought, paid
from tests._every_balance import every_balance
from tests._recurring_items import monthly_item, recurring_item, row_answering
from tests._salary_profiles import job_and_its_paycheck
from tests._test_helpers import (
    LogCapture,
    add_txn,
    bare_expense_template,
    freeze_today,
    make_cadence_rule,
)
from tests._typed_balances import say_checking_holds

#: A day of 2026, by its month.
_jan, _feb = (partial(date, 2026, month) for month in (1, 2))

_DEC_31 = date(2025, 12, 31)

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="on_feb_2", autouse=True)
def _on_feb_2(monkeypatch):
    """Today is Feb 2, inside Jan 30's paycheck."""
    freeze_today(monkeypatch, _feb(2))


@pytest.fixture(name="owner")
def _owner(seed_user):
    """The owner's id."""
    return seed_user["user"].id


def _paydays(user_id):
    """``{period id: its payday}`` of every paycheck of *user_id*'s, read from the database."""
    return dict(
        db.session.query(PayPeriod.id, PayPeriod.start_date)
        .filter(PayPeriod.user_id == user_id).order_by(PayPeriod.start_date).all()
    )


def _below_the_first(user_id):
    """The paydays of *user_id*'s rhythm that count before the first one saved."""
    calendar = calendar_for(user_id)
    return list(takewhile(
        lambda payday: payday < calendar.opening_bound(),
        paydays_from(calendar, date(2025, 1, 1)),
    ))


class TestWhatItStores:
    """One row, on one new day; and all that is filed in it stays in it."""

    @pytest.mark.parametrize("now", [_jan(23), _jan(29), _feb(5)])
    def test_every_other_payday_and_the_rhythm_stand(self, owner, seed_periods, now):
        """The row keeps its id, and the paydays planned after the last are the same days."""
        was = _paydays(owner)
        planned = [span.start_date for span in calendar_for(owner).projection_axis(
            date(2026, 5, 22), date(2026, 8, 1),
        )]
        eras = calendar_for(owner).eras

        put_payday_on(owner, seed_periods[2].id, now)
        db.session.commit()

        assert _paydays(owner) == {**was, seed_periods[2].id: now}
        assert calendar_for(owner).eras == eras
        assert planned == [span.start_date for span in calendar_for(owner).projection_axis(
            date(2026, 5, 22), date(2026, 8, 1),
        )]

    def test_pay_already_received_is_in_it_still_and_so_is_its_money(
        self, seed_user, owner, seed_periods,
    ):
        """$3,018.04 received on Jan 29, whose paycheck was saved for Jan 30.

        The money moved on Jan 29 before and after.  The day it was due is Jan 29 now.
        """
        _profile, pay = job_and_its_paycheck(seed_user)
        generated_on_a_fresh_pass(seed_user, recurrence_engine.generate_for_template, pay)
        row = row_answering(pay, _jan(30))
        paid(row, on=_jan(29))
        db.session.commit()
        held = every_balance(seed_user, seed_periods)

        put_payday_on(owner, seed_periods[2].id, _jan(29))
        db.session.commit()

        assert (row.pay_period_id, row.due_date) == (seed_periods[2].id, _jan(29))
        now = every_balance(seed_user, seed_periods)
        assert {day: now[day] for day in now if day in held} == {
            day: held[day] for day in now if day in held
        }

    def test_a_row_read_before_it_answers_with_the_new_day(self, seed_user, owner, seed_periods):
        """No page reads the payday a row was loaded with once its paycheck has moved."""
        row = add_txn(db.session, seed_user, seed_periods[2], "Shoes", "60.00")
        db.session.commit()
        assert (row.payday, row.due_date) == (_jan(30), _jan(30))

        put_payday_on(owner, seed_periods[2].id, _jan(29))

        assert (row.payday, row.due_date) == (_jan(29), _jan(29))

    def test_an_item_that_starts_with_it_starts_on_the_new_day(
        self, seed_user, owner, seed_periods,
    ):
        """$50.00 every paycheck from Jan 30's on: its first is due on Jan 29."""
        item = recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(30), "50.00")

        put_payday_on(owner, seed_periods[2].id, _jan(29))
        db.session.commit()

        assert recurrence_spec(item.recurrence_rule).starts_on.day == _jan(29)
        assert min(row.due_date for row in item.transactions) == _jan(29)

    def test_the_schedules_own_pass_then_changes_nothing(self, seed_user, owner, seed_periods):
        """What the act left is what every item's schedule gives, so a second save moves none."""
        items = [
            recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00"),
            monthly_item(seed_user, "transfer", _jan(29)),
        ]
        put_payday_on(owner, seed_periods[2].id, _jan(29))
        db.session.commit()

        def _rows():
            """Each row's day, paycheck and version."""
            db.session.expire_all()
            return [
                (row.id, row.occurs_on, row.due_date, row.pay_period_id, row.version_id)
                for row in (*items[0].transactions, *db.session.query(Transfer))
            ]

        was = _rows()
        assert bring_active_templates_into_line(
            BalanceContext.build(owner), _feb(2),
        ) == EMPTY_LIST
        db.session.commit()

        assert _rows() == was

    def test_it_is_logged_by_its_two_days(self, owner, seed_periods):
        """What an operator reads of it."""
        with LogCapture("app.services.pay_period_admin") as captured:
            put_payday_on(owner, seed_periods[2].id, _jan(29))

        record = captured.find(EVT_PAYDAY_MOVED)
        assert (record.user_id, record.pay_period_id, record.was, record.now) == (
            owner, seed_periods[2].id, "2026-01-30", "2026-01-29",
        )


class TestTheFirstPaycheck:
    """The schedule starts on its payday."""

    @pytest.mark.parametrize("stated, now, paydays_before", [
        (None, _DEC_31, 0), (_jan(2), _jan(5), 0), (_DEC_31, _DEC_31, 0),
        # Every second Friday from Jun 6, 2025, 210 days before Jan 2, to Dec 19: 15 of them.
        (date(2025, 6, 1), _DEC_31, 15), (date(2025, 6, 1), _jan(5), 15),
    ])
    def test_the_day_their_paychecks_started_stands(
        self, owner, seed_periods, stated, now, paydays_before,
    ):
        """It is theirs to say, and the paydays counted before the first are the same days."""
        pay_history_write.set_history_opening(owner, stated)
        db.session.commit()
        below = _below_the_first(owner)
        assert len(below) == paydays_before

        put_payday_on(owner, seed_periods[0].id, now)
        db.session.commit()

        assert calendar_for(owner).opening_bound() == now
        assert calendar_for(owner).history_opens_on == stated
        assert _below_the_first(owner) == below

    def test_none_comes_before_that_day(self, owner, seed_periods):
        """Saved as Jan 1, so the first paycheck can be put on Jan 1 and no earlier."""
        pay_history_write.set_history_opening(owner, _jan(1))
        db.session.commit()

        with pytest.raises(ValidationError) as refused:
            put_payday_on(owner, seed_periods[0].id, _DEC_31)

        assert str(refused.value) == (
            "Dec 31, 2025 is before Jan 1, the day you saved as when your paychecks started. "
            "Change that date first."
        )
        assert _paydays(owner)[seed_periods[0].id] == _jan(2)

        put_payday_on(owner, seed_periods[0].id, _jan(1))
        assert _paydays(owner)[seed_periods[0].id] == _jan(1)

    def test_a_later_one_leaves_no_money_before_it(self, seed_user, owner, seed_periods):
        """A bill of Jan 3 is paid, so the schedule can start on Jan 3 and no later.

        A balance typed for Jan 4 is money too, and the first of the two is the one named.
        """
        paid(add_txn(db.session, seed_user, seed_periods[0], "Fuel", "40.00"), on=_jan(3))
        say_checking_holds(seed_user, "900.00", on=_jan(4))

        with pytest.raises(ValidationError) as refused:
            put_payday_on(owner, seed_periods[0].id, _jan(5))

        assert str(refused.value) == (
            "Fuel is marked paid on Jan 3, and money can't be dated before your schedule "
            "starts. Your first paycheck can be paid on that day or earlier."
        )
        assert _paydays(owner)[seed_periods[0].id] == _jan(2)

        put_payday_on(owner, seed_periods[0].id, _jan(3))
        assert _paydays(owner)[seed_periods[0].id] == _jan(3)

    def test_a_balance_typed_before_it_is_money_too(self, seed_user, owner, seed_periods):
        """Checking's, typed for Jan 3."""
        say_checking_holds(seed_user, "900.00", on=_jan(3))

        with pytest.raises(ValidationError, match="Checking's balance is recorded for Jan 3, and"):
            put_payday_on(owner, seed_periods[0].id, _jan(5))

    def test_a_later_paycheck_is_not_asked(self, seed_user, owner, seed_periods):
        """Money of Jan 30 is in Jan 16's paycheck once Jan 30's is Jan 31's."""
        paid(add_txn(db.session, seed_user, seed_periods[2], "Fuel", "40.00"), on=_jan(30))
        db.session.commit()

        put_payday_on(owner, seed_periods[2].id, _jan(31))

        assert _paydays(owner)[seed_periods[2].id] == _jan(31)


class TestWhatItRefuses:
    """Each by a sentence, before anything is written."""

    def test_a_day_nearer_another_paycheck(self, owner, seed_periods):
        """Jan 30's can go to Jan 23 and no earlier."""
        with pytest.raises(ValidationError, match="can be paid from Jan 23 to Feb 5"):
            put_payday_on(owner, seed_periods[2].id, _jan(22))

        assert _paydays(owner)[seed_periods[2].id] == _jan(30)

    def test_another_owners_paycheck_as_one_that_is_not_there(
        self, owner, seed_second_periods,
    ):
        """One sentence for both, so it says nothing of whose it is; the log does."""
        theirs = seed_second_periods[2]
        was = theirs.start_date
        said = []
        with LogCapture("app.services.pay_period_gates") as captured:
            for period_id in (theirs.id, 10 ** 8):
                with pytest.raises(PayPeriodUnresolved) as refused:
                    put_payday_on(owner, period_id, _jan(29))
                said.append(str(refused.value))

        assert said[0] == said[1]
        assert captured.find(EVT_ACCESS_DENIED_CROSS_USER).pk == theirs.id
        assert captured.find(EVT_RESOURCE_NOT_FOUND).pk == 10 ** 8
        db.session.expire_all()
        assert theirs.start_date == was

    def test_an_envelope_holding_a_purchase_is_made_no_bill(
        self, seed_user, owner, seed_periods,
    ):
        """Gas of Jan 29 holds $20.00, and is "Unpaid until paid" from Jan 30's paycheck on."""
        gas = bare_expense_template(db.session, seed_user, name="Gas", is_envelope=True)
        make_cadence_rule(gas, MONTHLY, starts_on=_jan(29))
        db.session.commit()
        row = row_answering(generated_on_a_fresh_pass(
            seed_user, recurrence_engine.generate_for_template, gas,
        ), _jan(29))
        bought(row, Decimal("20.00"), _jan(28))
        answer_from(gas, LeftoverAnswerEnum.UNPAID_UNTIL_PAID, seed_periods[2])
        db.session.commit()

        with pytest.raises(ValidationError) as refused:
            put_payday_on(owner, seed_periods[2].id, _jan(29))

        assert str(refused.value) == (
            '"Gas" holds purchases, and the new day puts it in the Jan 29 paycheck, where it '
            'is "Unpaid until paid", so nothing was changed. To change the day, first change '
            "what happens to its money left over from that paycheck on."
        )
        assert _paydays(owner)[seed_periods[2].id] == _jan(30)

    def test_what_it_would_do_is_read_and_nothing_is_stored(
        self, seed_user, owner, seed_periods,
    ):
        """What the window lists before its owner presses Save."""
        item = recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00")
        row = row_answering(item, _jan(30))

        change = payday_put_on(owner, seed_periods[2].id, _jan(29))

        assert [(moved.row, moved.payday) for moved in change.lines.rows] == [(row, _jan(29))]
        db.session.commit()
        db.session.expire_all()
        assert _paydays(owner)[seed_periods[2].id] == row.due_date == _jan(30)
