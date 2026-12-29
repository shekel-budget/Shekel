"""
Shekel Budget App -- a change of the leftover answer goes with its paycheck

Step#6852, its task#7005.  An expense's answer for money left over can change starting with a
paycheck, stored as that paycheck's first day.  Rebuilt so that it is paid the business day
before a holiday, Jun 19's paycheck became Jun 18's and the change stayed on Jun 19: Jun 18's
went on carrying over, and the first to go back was Jul 2's, with nothing said.  Now the change
is on the day its paycheck is paid, for whatever the item repeats by.

Paydays are every second Friday from Jan 2 to Jul 3; today is Jan 20, in Jan 16's paycheck.
Jun 19 is Juneteenth and Jul 3 the day Independence Day is observed, so the rebuild every case
calls the holiday one, from Jan 30, moves those two and no other.  Every item is a $100.00
expense made by the Recurring form, and every date and amount is worked by hand.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import BusinessDayShiftEnum, LeftoverAnswerEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import pay_period_admin
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.services.recurrence import DueOn
from tests import _events
from tests._card_terms import a_visa
from tests._carried_envelopes import assert_closed_carrying_nothing, press_carry_forward
from tests._held_clock import held_at, signed_in_on
from tests._recurring_items import row_answering
from tests._test_helpers import (
    add_txn,
    clear_the_schedule,
    resolved_amount,
    rhythm_of,
    shift_form_value,
)
from tests.test_routes.test_a_line_re_dated import _re_date
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import (
    _asked_about,
    _line,
    _post_rebuild,
    _rebuild,
)
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _edit, _set_up
from tests.test_routes.test_card_repeating_row_moved import _regenerate

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID

_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD
_EVERY_MONTH = RecurrenceUnitEnum.MONTH

_JAN_2 = date(2026, 1, 2)
_JAN_5 = date(2026, 1, 5)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_30 = date(2026, 1, 30)
_FEB_2 = date(2026, 2, 2)
_FEB_4 = date(2026, 2, 4)
_FEB_5 = date(2026, 2, 5)
_FEB_13 = date(2026, 2, 13)
_FEB_16 = date(2026, 2, 16)
_FEB_19 = date(2026, 2, 19)
_FEB_27 = date(2026, 2, 27)
_JUN_5 = date(2026, 6, 5)
_JUN_18 = date(2026, 6, 18)
_JUN_19 = date(2026, 6, 19)
_JUN_22 = date(2026, 6, 22)
_JUL_2 = date(2026, 7, 2)

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="on_jan_20", autouse=True)
def _on_jan_20():
    """Today is Jan 20, inside Jan 16's paycheck."""
    with held_at(_JAN_20):
        yield


@pytest.fixture(name="client")
def _client(auth_client):
    """The owner signed in, with four paychecks added: the last is Jul 3's."""
    assert auth_client.post(
        "/pay-periods/extend", data={"num_periods": "4"},
    ).status_code == 302
    return auth_client


def _id(answer):
    """The ``ref.leftover_answers`` id of *answer*."""
    return ref_cache.leftover_answer_id(answer)


def _item(client, seed_user, *, unit=_EVERY_PAYCHECK, starts_on=_JAN_16, account=None):
    """A $100.00 expense that carries over, on checking unless *account*, from *starts_on*."""
    return _set_up(
        client, seed_user, account or seed_user["account"], unit,
        leftover_answer_id=_id(_OVER), starts_on=starts_on.isoformat(),
    )


def _paycheck(payday):
    """The saved paycheck that opens on *payday*."""
    return db.session.query(PayPeriod).filter_by(start_date=payday).one()


def _changed(client, item, answer, payday, **typed):
    """Save *answer* on *item*'s form, "Starting with" *payday*'s paycheck, *typed* with it."""
    _edit(
        client, item, leftover_answer_id=_id(answer),
        leftover_start_period_id=_paycheck(payday).id, **typed,
    )


def _stored(item):
    """*item*'s first answer and its dated changes, read anew."""
    item_id = item.id
    db.session.expire_all()
    fresh = db.session.get(TransactionTemplate, item_id)
    return ref_cache.leftover_answer_member(fresh.leftover_answer_id), [
        (row.effective_date, ref_cache.leftover_answer_member(row.leftover_answer_id))
        for row in fresh.leftover_changes
    ]


def _answers(item):
    """``{payday: what its paycheck does with money left over}`` for *item*'s rows."""
    db.session.expire_all()
    rows = db.session.query(Transaction).filter_by(template_id=item.id, is_deleted=False)
    return {row.payday: ref_cache.leftover_answer_member(row.leftover_outcome_id) for row in rows}


def _before_holidays(client):
    """The holiday rebuild: from Jan 30, paid the business day before one, through Jul 2."""
    _rebuild(
        client, _JAN_30, num_periods="12",
        shift=shift_form_value(BusinessDayShiftEnum.PRIOR),
    )


def _written(seed_user, start, shift=BusinessDayShiftEnum.NONE):
    """Rebuild 12 paychecks from *start* by the write alone, with no pass after it.

    The page runs one, which puts each bill back on its line's day, so a bill the write left
    in the wrong paycheck would read right there.
    """
    pay_period_admin.regenerate_pay_periods(
        seed_user["user"].id, new_start_date=start, num_periods=12,
        rhythm=rhythm_of(14, shift),
    )
    db.session.commit()


def _reset(client, start, days):
    """Build the schedule again from *start*, ten paychecks *days* apart."""
    assert client.post("/pay-periods/reset", data={
        "new_start_date": start.isoformat(), "num_periods": "10", "confirm": "true",
        "cadence_kind": "fixed_days", "cadence_days": str(days), "shift": shift_form_value(),
    }).status_code == 302


def _the_card(seed_user):
    """A card of the owner's, committed."""
    card = a_visa(seed_user)
    db.session.commit()
    return card


class TestItGoesWithItsPaycheck:
    """The change starts with the paycheck its owner picked, on the day that one is paid."""

    def test_jun_18s_goes_back_and_not_the_one_after(self, client, seed_user):
        """The card's case: back to checking from Jun 19's, which is Jun 18's now."""
        gas = _item(client, seed_user)
        _changed(client, gas, _BACK, _JUN_19)

        _before_holidays(client)

        assert _stored(gas) == (_OVER, [(_JUN_18, _BACK)])
        answers = _answers(gas)
        assert (answers[_JUN_5], answers[_JUN_18], answers[_JUL_2]) == (_OVER, _BACK, _BACK)

    def test_what_is_left_of_jun_18s_stays_in_checking(self, client, seed_user):
        """$100.00 planned and $60.00 spent: $40.00 goes back, and Jul 2's is $100.00.

        Before, it carried over, and Jul 2's was $140.00.
        """
        gas = _item(client, seed_user)
        _changed(client, gas, _BACK, _JUN_19)
        _before_holidays(client)
        spent_from, after = row_answering(gas, _JUN_18), row_answering(gas, _JUL_2)

        with held_at(_JUL_2):
            _events.bought(spent_from, Decimal("60.00"), date(2026, 6, 20))
            db.session.commit()
            press_carry_forward(seed_user, _paycheck(_JUN_18), _paycheck(_JUL_2))

        assert_closed_carrying_nothing(spent_from, "60.00")
        assert resolved_amount(after) == Decimal("100.00")

    def test_to_a_later_day_too_and_it_can_still_be_taken_back(self, client, seed_user):
        """From Jan 30's, paid Feb 2 now: "Carries over" starting with that one ends it.

        Left on Jan 30, taking it back would have added a second change instead.
        """
        gas = _item(client, seed_user)
        _changed(client, gas, _BACK, _JAN_30)

        _rebuild(client, _FEB_2)

        assert _stored(gas) == (_OVER, [(_FEB_2, _BACK)])
        assert _answers(gas)[_JAN_16] is _OVER
        _changed(client, gas, _OVER, _FEB_2)
        assert _stored(gas) == (_OVER, [])

    @pytest.mark.parametrize("which", ["archived", "one-time"])
    def test_so_does_that_of_an_item_with_no_line_to_move(self, client, seed_user, which):
        """One archived, and one that repeats no more: each has rows that read it."""
        gas = _item(client, seed_user)
        _changed(client, gas, _BACK, _JUN_19)
        if which == "archived":
            assert client.post(f"/templates/{gas.id}/archive").status_code == 302
            assert gas.is_active is False
        else:
            clear_the_schedule(gas)
            db.session.commit()

        _rebuild(
            client, _JAN_30, num_periods="12", confirm_discard="true",
            shift=shift_form_value(BusinessDayShiftEnum.PRIOR),
        )

        assert _stored(gas) == (_OVER, [(_JUN_18, _BACK)])

    def test_the_first_payday_corrected_takes_it_along(self, client, seed_user):
        """Reset from Jan 5, not Jan 2, before the first paycheck starts: Jan 30's is Feb 2's."""
        with signed_in_on(client, date(2025, 12, 28)):
            gas = _item(client, seed_user, starts_on=_JAN_2)
            save_answer(gas, AnswerSave(
                answer_id=_id(_BACK), type_id=gas.transaction_type_id, payday=_JAN_30,
            ))
            db.session.commit()

            _reset(client, _JAN_5, 14)

            assert _stored(gas) == (_OVER, [(_FEB_2, _BACK)])

    def test_one_that_would_pass_the_next_goes(self, client, seed_user):
        """The Decision's case: back from Jan 30's, over again from Feb 13's.

        Every four weeks from Jan 16, no paycheck starts Jan 30, and both stand.  Then from
        Jan 30: Jan 16's paycheck is Jan 30's and Feb 13's is Feb 27's, so the first would
        start with Feb 27's too.  Left on Jan 30, Jan 16's paycheck would go back.
        """
        with signed_in_on(client, date(2025, 12, 28)):
            gas = _item(client, seed_user, starts_on=_JAN_2)
            for answer, payday in ((_BACK, _JAN_30), (_OVER, _FEB_13)):
                save_answer(gas, AnswerSave(
                    answer_id=_id(answer), type_id=gas.transaction_type_id, payday=payday,
                ))
                db.session.commit()

            _reset(client, _JAN_16, 28)
            assert _stored(gas) == (_OVER, [(_JAN_30, _BACK), (_FEB_13, _OVER)])

            _reset(client, _JAN_30, 28)
            assert _stored(gas) == (_OVER, [(_FEB_27, _OVER)])
            answers = _answers(gas)
            assert (answers[_JAN_30], answers[_FEB_27]) == (_OVER, _OVER)


class TestTheBillsThatReadIt:
    """An envelope is due on its payday and a bill on its own day, either side of the change."""

    def test_a_monthly_one_is_a_bill_in_the_paycheck_it_goes_to(self, client, seed_user):
        """Due the 18th, on the card, unpaid until paid from Jun 19's paycheck.

        Jun 18's was an envelope in Jun 5's paycheck.  It is a bill in Jun 18's now, which
        the card counts from the day of the rebuild.
        """
        item = _item(
            client, seed_user, unit=_EVERY_MONTH, starts_on=date(2026, 5, 18),
            account=_the_card(seed_user),
        )
        _changed(client, item, _UNPAID, _JUN_19)
        assert _line(item)[1] == (2, _JUN_18, _JUN_5)
        assert row_answering(item, _JUN_18).on_card_from is None

        _before_holidays(client)

        assert _stored(item) == (_OVER, [(_JUN_18, _UNPAID)])
        assert _line(item)[1] == (2, _JUN_18, _JUN_18)
        row = row_answering(item, _JUN_18)
        assert (row.due_date, row.on_card_from) == (_JUN_18, _JAN_20)

    def test_a_typed_day_stands_in_a_paycheck_paid_earlier(self, client, seed_user):
        """Due Jun 22, in Jun 19's paycheck, a bill from it: Jun 22 in Jun 18's.

        Read with the change still on Jun 19, Jun 18's would be an envelope's, due that day.
        """
        item = _item(client, seed_user, starts_on=_JUN_5)
        _changed(client, item, _UNPAID, _JUN_19)
        _re_date(item, DueOn(_JUN_22), 2)
        assert _regenerate(item, seed_user["scenario"].id) is None
        assert _stored(item) == (_OVER, [(_JUN_19, _UNPAID)])
        assert _line(item)[:2] == [(1, _JUN_5, _JUN_5), (2, _JUN_22, _JUN_19)]

        _written(seed_user, _JAN_30, BusinessDayShiftEnum.PRIOR)

        assert _stored(item) == (_OVER, [(_JUN_18, _UNPAID)])
        assert _line(item) == [
            (1, _JUN_5, _JUN_5), (2, _JUN_22, _JUN_18), (3, _JUL_2, _JUL_2),
        ]

    @pytest.mark.parametrize("start, line", [
        # Feb 2's paycheck covers the day typed, and Feb 5's does not.
        (_FEB_2, [(2, _FEB_4, _FEB_2), (3, _FEB_16, _FEB_16)]),
        (_FEB_5, [(2, _FEB_5, _FEB_5), (3, _FEB_19, _FEB_19)]),
    ])
    def test_a_typed_day_goes_with_a_paycheck_paid_later(self, client, seed_user, start, line):
        """Next due Feb 4, in Jan 30's paycheck, a bill from it.

        Its old day read with the change already moved, it would be an envelope of Jan 30, so
        the bill would be on no day of its line and stay in Jan 16's paycheck.
        """
        item = _item(client, seed_user)
        _changed(client, item, _UNPAID, _JAN_30, starts_on=_FEB_4.isoformat())
        assert _stored(item) == (_OVER, [(_JAN_30, _UNPAID)])
        assert _line(item)[1] == (2, _FEB_4, _JAN_30)

        _written(seed_user, start)

        assert _stored(item) == (_OVER, [(start, _UNPAID)])
        assert _line(item)[:3] == [(1, _JAN_16, _JAN_16), *line]

    @pytest.mark.parametrize("start, shift, was, now, renamed_on", [
        # Paid later, and asked in the paycheck it leaves, it would be an envelope: the
        # change has gone on ahead of it.
        (_FEB_2, BusinessDayShiftEnum.NONE, _JAN_30, _FEB_2, _FEB_5),
        # Paid earlier, and put there before the change is stored, it would be one too.
        (_JAN_30, BusinessDayShiftEnum.PRIOR, _JUN_19, _JUN_18, _JUN_22),
    ])
    def test_a_card_keeps_the_day_a_bill_came_onto_it(  # pylint: disable=too-many-arguments
        self, client, seed_user, *, start, shift, was, now, renamed_on,
    ):
        """A bill on the card since Jan 20, its paycheck rebuilt on Jan 25.

        Dated as an envelope it would lose that day, and be due the day it is next edited.

        Pylint: ``too-many-arguments`` (8/5) -- the fixtures the case needs and the values
        its table gives each arm.
        """
        item = _item(client, seed_user, account=_the_card(seed_user))
        _changed(client, item, _UNPAID, was)
        assert _stored(item) == (_OVER, [(was, _UNPAID)])
        assert row_answering(item, was).on_card_from == _JAN_20

        with held_at(date(2026, 1, 25)):
            _written(seed_user, start, shift)

        row = row_answering(item, now)
        assert (row.due_date, row.on_card_from) == (now, _JAN_20)
        with signed_in_on(client, renamed_on):
            _edit(client, item, name="Music")
        assert row_answering(item, now).due_date == now


class TestMoneyCarriedIntoABillsPaycheck:
    """A row only an envelope can be may not go to a paycheck in which its item is a bill."""

    def test_the_rebuild_is_refused_until_the_answer_is_changed(self, client, seed_user):
        """$47.90 carried into the one due Jun 18, in Jun 5's paycheck, a bill from Jun 19's.

        Apr 28's: $100.00 planned, $52.10 spent, $47.90 left.  May 28's, the second, takes
        it in and is put off to Jun 18, $147.90.  Paid before the holiday it would be in Jun 18's
        paycheck, a bill of $100.00 that Paid records as $147.90.  An item entered by hand
        in Jun 19's would be lost, and is not asked about first.
        """
        item = _item(client, seed_user, unit=_EVERY_MONTH, starts_on=date(2026, 4, 28))
        rebuilt = {"num_periods": "4", "shift": shift_form_value(BusinessDayShiftEnum.PRIOR)}

        with signed_in_on(client, date(2026, 5, 26)):
            _events.bought(
                row_answering(item, date(2026, 4, 28)), Decimal("52.10"), date(2026, 4, 30),
            )
            db.session.commit()
            press_carry_forward(
                seed_user, _paycheck(date(2026, 4, 24)), _paycheck(date(2026, 5, 22)),
            )
            _edit(client, item, starts_on=_JUN_18.isoformat(), next_due_taken_by="2")
            _changed(client, item, _UNPAID, _JUN_19)
            add_txn(db.session, seed_user, _paycheck(_JUN_19), "Cash", "50.00")
            db.session.commit()
            row = row_answering(item, _JUN_18)
            assert (row.payday, resolved_amount(row)) == (_JUN_5, Decimal("147.90"))
            was = item.version_id

            assert _post_rebuild(client, _JUN_5, **rebuilt).status_code == 302

            assert _flashes(client)[-1] == (
                '"Streaming" holds money carried into it, and the new schedule puts it in the '
                'Jun 18 paycheck, where it is "Unpaid until paid", so nothing was changed. To '
                "rebuild, first change what happens to its money left over from that paycheck "
                "on."
            )
            assert _stored(item) == (_OVER, [(_JUN_19, _UNPAID)])
            assert item.version_id == was
            assert row_answering(item, _JUN_18).payday == _JUN_5
            assert _paycheck(_JUN_19).start_date == _JUN_19

            _changed(client, item, _OVER, _JUN_19)
            assert _stored(item) == (_OVER, [])
            assert _post_rebuild(
                client, _JUN_5, confirm_discard="true", **rebuilt,
            ).status_code == 302

            row = row_answering(item, _JUN_18)
            assert (row.payday, resolved_amount(row)) == (_JUN_18, Decimal("147.90"))
            assert _answers(item)[_JUN_18] is _OVER


class TestWhenItIsStored:
    """Only by a change that is made, and only where it moves something."""

    def test_the_item_is_marked_edited_where_it_moves_and_only_there(self, client, seed_user):
        """A form left open on the old days is refused; an added paycheck closes no form."""
        gas = _item(client, seed_user)
        _changed(client, gas, _BACK, _JUN_19)
        was = gas.version_id

        assert client.post(
            "/pay-periods/extend", data={"num_periods": "2"},
        ).status_code == 302
        assert _stored(gas) == (_OVER, [(_JUN_19, _BACK)])
        assert gas.version_id == was

        _before_holidays(client)
        assert _stored(gas) == (_OVER, [(_JUN_18, _BACK)])
        assert gas.version_id == was + 1

    @pytest.mark.usefixtures("seed_second_periods")
    def test_another_owners_stays_where_it_is(
        self, client, seed_second_user, second_auth_client,
    ):
        """Paid on the same days, theirs starts with Jan 30's before this one's rebuild."""
        gas = _item(second_auth_client, seed_second_user, starts_on=_JAN_2)
        save_answer(gas, AnswerSave(
            answer_id=_id(_BACK), type_id=gas.transaction_type_id, payday=_JAN_30,
        ))
        db.session.commit()
        was = gas.version_id

        _rebuild(client, _FEB_2)

        assert _stored(gas) == (_OVER, [(_JAN_30, _BACK)])
        assert gas.version_id == was

    def test_a_rebuild_that_stops_to_ask_moves_nothing(self, client, seed_user):
        """An item entered by hand in Feb 13's paycheck would be lost, so the page asks."""
        gas = _item(client, seed_user)
        _changed(client, gas, _BACK, _JAN_30)
        add_txn(db.session, seed_user, _paycheck(_FEB_13), "Cash", "50.00")
        db.session.commit()
        was = gas.version_id

        assert _asked_about(_post_rebuild(client, _FEB_2, num_periods="12")) == 1

        assert _stored(gas) == (_OVER, [(_JAN_30, _BACK)])
        assert gas.version_id == was
