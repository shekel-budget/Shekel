"""
Shekel Budget App -- a bill is in the paycheck its money leaves from (step#1253)

A bill due on a payday the bank is closed can leave the day before, and then the paycheck that
ended that day pays it.  A bill due the weekend a paycheck ends can leave after it, and then the
next one does.  Each case makes or changes a bill, and a transfer to savings, on its own page and
reads the paycheck its row is in: the pages say which one before the save, and the save agrees.

**Paid each Monday from Dec 29, 2025**, nine paychecks saved, the last from Feb 23 to Mar 1.
Monday, Jan 19 is a payday and a bank holiday.  Due that day or on the Sunday before it, a bill
leaves on Friday, Jan 16 or on Tuesday, Jan 20.  **Today is Wednesday, Jan 7**, in Jan 5's
paycheck, unless a case says otherwise.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.saved_money_day import money_day_of
from tests._cards import add_card
from tests._definition_edits import save_edit
from tests._events import paid_in_part
from tests._form_controls import enabled_form_controls
from tests._held_clock import signed_in_on
from tests._moved_paydays import put_payday_on
from tests._recurring_items import (
    empty_savings,
    every_row_of,
    monthly_item,
    row_answering,
)
from tests._test_helpers import (
    cadence_payload,
    leftover_answer_for,
    rebuild_calendar,
    shift_form_value,
)
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _answered,
    _follow,
    _type_over,
)
from tests.test_routes.test_an_archived_item_brought_back import _press
from tests.test_routes.test_card_repeating_row_moved import _move, _save

_DEC_29 = date(2025, 12, 29)
_JAN_7 = date(2026, 1, 7)
_JAN_12 = date(2026, 1, 12)
_JAN_16 = date(2026, 1, 16)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_26 = date(2026, 1, 26)
_FEB_16 = date(2026, 2, 16)
_FEB_19 = date(2026, 2, 19)

#: ``(the day it is due, the paycheck it leaves going before, and the one going after)``.
_PAID_OUT_OF = [(_JAN_18, _JAN_12, _JAN_19), (_JAN_19, _JAN_12, _JAN_19)]


@pytest.fixture(name="on_jan_7", autouse=True)
def _on_jan_7(auth_client):
    """Today is Jan 7, and the owner is signed in."""
    with signed_in_on(auth_client, _JAN_7):
        yield


@pytest.fixture(name="paychecks", autouse=True)
def _paychecks(seed_user):
    """``{payday: its saved paycheck}`` of the nine."""
    return {one.start_date: one for one in _paid_mondays(seed_user, 9)}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which form, and which engine's rows, the case is over."""
    return request.param


def _paid_mondays(seed_user, count, first=_DEC_29):
    """Give the owner *count* paychecks a week apart from *first*."""
    paychecks = rebuild_calendar(seed_user["user"].id, first, count, 7)
    db.session.commit()
    return paychecks


def _rebuild(client, start, count):
    """Rebuild the paydays on Settings: *count* paychecks from *start*, a week apart."""
    response = client.post("/pay-periods/regenerate", data={
        "new_start_date": start, "num_periods": str(count), "cadence_kind": "fixed_days",
        "cadence_days": "7", "shift": shift_form_value(),
    })
    assert response.status_code == 302, response.data[-3000:]


def _paydays(item):
    """``{the day each row of *item* is due: its payday}``."""
    return {row.due_date: row.payday for row in every_row_of(item).values() if not row.is_deleted}


class TestTheWayItGoesIsChanged:
    """On its edit page: the row keeps its due day and goes to the paycheck that pays it."""

    @pytest.mark.parametrize("paid_out_of", _PAID_OUT_OF)
    def test_its_row_goes_to_the_other_paycheck_and_back(
        self, auth_client, seed_user, kind, paid_out_of,
    ):
        """Said before and then after again, February's, on an open day, staying where it is."""
        due, before, after = paid_out_of
        item = monthly_item(seed_user, kind, due)
        february = due + timedelta(days=31)
        assert _paydays(item) == {due: after, february: _FEB_16}
        row = row_answering(item, due)

        for says, payday, leaves_on in (
            ("true", before, _JAN_16), ("false", after, _JAN_20),
        ):
            listed = listed_by(auth_client, item, business_day_before=says)
            assert [
                (one.due_now, one.due_after, one.paycheck, one.moves_on)
                for one in listed.dates[:2]
            ] == [(due, due, payday, leaves_on), (february, february, _FEB_16, None)]

            save_edit(auth_client, item, business_day_before=says)
            assert _paydays(item) == {due: payday, february: _FEB_16}
            assert row_answering(item, due).id == row.id
            assert (row.is_override, money_day_of(row)) == (False, leaves_on)

    def test_one_its_owner_put_in_a_paycheck_stays_in_it(
        self, auth_client, seed_user, paychecks, kind,
    ):
        """Moved to Jan 26's by its popover, where the page and the save both leave it."""
        item = monthly_item(seed_user, kind, _JAN_19)
        _move(auth_client, row_answering(item, _JAN_19), paychecks[_JAN_26])

        listed = listed_by(auth_client, item, business_day_before="true")
        assert (listed.dates[0].due_after, listed.dates[0].paycheck) == (_JAN_19, _JAN_26)

        save_edit(auth_client, item, business_day_before="true")
        assert _paydays(item)[_JAN_19] == _JAN_26

    def test_one_handed_back_to_its_schedule_stays_where_its_owner_put_it(
        self, auth_client, seed_user, paychecks, kind,
    ):
        """Moved to Jan 26's, typed as $75.00, and followed when the item is made $90.00.

        What was asked is its price, so nothing after that moves it (ruling#5682): not the way
        it goes, nor the item archived and brought back.
        """
        item = monthly_item(seed_user, kind, _JAN_19)
        january = _move(auth_client, row_answering(item, _JAN_19), paychecks[_JAN_26])
        _type_over(auth_client, january, "75.00")
        _answered(auth_client, item, _follow(january), amount="90.00")
        assert (january.is_override, _paydays(item)[_JAN_19]) == (False, _JAN_26)

        listed = listed_by(auth_client, item, business_day_before="true")
        save_edit(auth_client, item, business_day_before="true")
        assert (listed.dates[0].paycheck, _paydays(item)[_JAN_19]) == (_JAN_26, _JAN_26)

        _press(auth_client, item, "archive")
        _press(auth_client, item, "unarchive")
        assert _paydays(item)[_JAN_19] == _JAN_26

    @pytest.mark.parametrize("due", [_JAN_18, _JAN_19])
    @pytest.mark.parametrize("turned", [
        (False, _JAN_19, "true", _JAN_12), (True, _JAN_12, "false", _JAN_19),
    ])
    def test_changed_while_it_is_archived_it_comes_back_where_its_money_leaves(
        self, auth_client, seed_user, due, turned,
    ):
        """Its page says so before that save and after it, and the item brought back agrees."""
        before, sits_in, says, comes_back_in = turned
        items = [
            monthly_item(seed_user, kind, due, before=before) for kind in ("bill", "transfer")
        ]
        for item in items:
            assert _paydays(item)[due] == sits_in
            _press(auth_client, item, "archive")

            said = [listed_by(auth_client, item, business_day_before=says).dates[0].paycheck]
            save_edit(auth_client, item, business_day_before=says)
            said.append(listed_by(auth_client, item).dates[0].paycheck)
            _press(auth_client, item, "unarchive")

            assert (said, _paydays(item)[due]) == ([comes_back_in] * 2, comes_back_in)

    def test_one_typed_over_comes_back_where_it_was(self, auth_client, seed_user, kind):
        """Its page and the item brought back leave January's $75.00 in Jan 19's paycheck.

        Whether its owner put it there is not known once the item was changed while archived.
        """
        item = monthly_item(seed_user, kind, _JAN_19)
        _type_over(auth_client, row_answering(item, _JAN_19), "75.00")
        _press(auth_client, item, "archive")

        said = listed_by(auth_client, item, business_day_before="true").dates[0].paycheck
        save_edit(auth_client, item, business_day_before="true")
        _press(auth_client, item, "unarchive")

        assert (said, _paydays(item)[_JAN_19]) == (_JAN_19, _JAN_19)

    def test_one_already_paid_stays_in_the_paycheck_it_was_paid_in(
        self, auth_client, seed_user, kind,
    ):
        """What has happened is the record's, whatever the item says now."""
        item = monthly_item(seed_user, kind, _JAN_19)
        _pay(auth_client, row_answering(item, _JAN_19))

        save_edit(auth_client, item, business_day_before="true")

        assert _paydays(item)[_JAN_19] == _JAN_19

    def test_one_no_paycheck_on_record_would_pay_stays_where_it_is(
        self, auth_client, seed_user, kind,
    ):
        """Paid from Jan 19 and read that day: the paycheck Jan 16 is in was never saved.

        Due today and said to leave the Friday before, it is still owed, so its row stays.
        """
        item = monthly_item(seed_user, kind, _JAN_19)
        _paid_mondays(seed_user, 5, first=_JAN_19)
        with signed_in_on(auth_client, _JAN_19):
            save_edit(auth_client, item)
            assert _paydays(item) == {_JAN_19: _JAN_19, _FEB_19: _FEB_16}

            listed = listed_by(auth_client, item, business_day_before="true")
            assert (listed.dates[0].due_after, listed.dates[0].paycheck) == (_JAN_19, _JAN_19)

            save_edit(auth_client, item, business_day_before="true")
        assert _paydays(item) == {_JAN_19: _JAN_19, _FEB_19: _FEB_16}

    def test_one_typed_onto_a_day_no_paycheck_on_record_would_pay_is_not_lost(
        self, auth_client, seed_user, kind,
    ):
        """Paid from Jan 19 and due Jan 22, then typed as due Jan 19 and leaving the day before.

        No paycheck on record can hold it there, now or later, so January's stays due Jan 22,
        as the page says, and February's takes the new day.
        """
        item = monthly_item(seed_user, kind, _JAN_22)
        _paid_mondays(seed_user, 5, first=_JAN_19)
        with signed_in_on(auth_client, _JAN_19):
            save_edit(auth_client, item)
            typed = {"starts_on": f"{_JAN_19}", "business_day_before": "true"}

            listed = listed_by(auth_client, item, **typed)
            assert [(one.due_after, one.paycheck) for one in listed.dates[:2]] == [
                (_JAN_22, _JAN_19), (_FEB_19, _FEB_16),
            ]

            save_edit(auth_client, item, **typed)
        assert _paydays(item) == {_JAN_22: _JAN_19, _FEB_19: _FEB_16}


@pytest.mark.parametrize("becomes", ["on a card", "an envelope"])
@pytest.mark.parametrize("archived", [False, True])
def test_one_no_bank_takes_any_more_is_in_the_paycheck_it_is_due_in(
    auth_client, seed_user, becomes, archived,
):
    """Due Sunday, Jan 18, it left on Jan 20.  On a card, or for purchases, it is the 18th's."""
    bill = monthly_item(seed_user, "bill", _JAN_18)
    assert _paydays(bill)[_JAN_18] == _JAN_19
    typed = {
        "on a card": {"account_id": str(add_card(seed_user).id)},
        "an envelope": {"leftover_answer_id": str(leftover_answer_for(is_envelope=True))},
    }[becomes]
    db.session.commit()
    if archived:
        _press(auth_client, bill, "archive")

    listed = listed_by(auth_client, bill, **typed)
    save_edit(auth_client, bill, **typed)
    if archived:
        _press(auth_client, bill, "unarchive")

    assert (listed.dates[0].paycheck, _paydays(bill)[_JAN_18]) == (_JAN_12, _JAN_12)


@pytest.mark.parametrize("before, says, payday", [
    (False, "true", _JAN_12), (True, "false", _JAN_19),
])
def test_what_is_left_of_a_bill_paid_in_part_goes_with_its_item(
    auth_client, seed_user, before, says, payday,
):
    """$40.00 of January's bill is paid, so the archive leaves it showing (step#6239).

    Due Monday, Jan 19 and turned round while archived: brought back, the other $60.00 is in the
    paycheck it leaves from now, as the page says before the save and after it.
    """
    bill = monthly_item(seed_user, "bill", _JAN_19, before=before)
    paid_in_part(row_answering(bill, _JAN_19), Decimal("40.00"), on=_JAN_7)
    db.session.commit()
    _press(auth_client, bill, "archive")

    said = [listed_by(auth_client, bill, business_day_before=says).dates[0].paycheck]
    save_edit(auth_client, bill, business_day_before=says)
    said.append(listed_by(auth_client, bill).dates[0].paycheck)
    _press(auth_client, bill, "unarchive")

    assert (said, _paydays(bill)[_JAN_19]) == ([payday] * 2, payday)


def test_a_transfer_with_a_note_comes_back_where_its_money_leaves(auth_client, seed_user):
    """A note keeps January's transfer on its accounts, and not in Jan 19's paycheck."""
    item = monthly_item(seed_user, "transfer", _JAN_19)
    assert _save(
        auth_client, row_answering(item, _JAN_19), notes="ask the bank",
    ).status_code == 200
    _press(auth_client, item, "archive")
    save_edit(auth_client, item, business_day_before="true")

    said = listed_by(auth_client, item).dates[0].paycheck
    _press(auth_client, item, "unarchive")

    assert (said, _paydays(item)[_JAN_19]) == (_JAN_12, _JAN_12)


@pytest.mark.parametrize("kind", ["bill", "transfer"])
def test_one_overdue_when_its_item_comes_back_stays_in_its_paycheck(
    auth_client, seed_user, kind,
):
    """Due Jan 19, archived that day and back on the 22nd: owed where it was (ruling#5204)."""
    item = monthly_item(seed_user, kind, _JAN_19)
    with signed_in_on(auth_client, _JAN_19):
        _press(auth_client, item, "archive")
    with signed_in_on(auth_client, _JAN_22):
        save_edit(auth_client, item, business_day_before="true")
        said = listed_by(auth_client, item).dates[0].paycheck
        _press(auth_client, item, "unarchive")

    assert (said, _paydays(item)[_JAN_19]) == (_JAN_19, _JAN_19)


@pytest.mark.parametrize("answer, payday", [("keep", _JAN_19), ("use", _JAN_12)])
def test_one_typed_over_goes_by_the_account_its_owner_says(
    auth_client, seed_user, answer, payday,
):
    """January's $75.00, due the 18th, when its bill goes to a card, and the page asks of it.

    Kept on checking it leaves on Jan 20 still.  Moved to the card it is charged on the 18th.
    """
    bill = monthly_item(seed_user, "bill", _JAN_18)
    january = row_answering(bill, _JAN_18)
    _type_over(auth_client, january, "75.00")
    card = add_card(seed_user)
    db.session.commit()
    typed = {"account_id": str(card.id)}
    assert listed_by(auth_client, bill, **typed).dates[0].paycheck == _JAN_19

    _answered(auth_client, bill, {f"conflict_account_{january.id}": answer}, **typed)

    assert january.account_id == (card.id if answer == "use" else seed_user["account"].id)
    assert _paydays(bill)[_JAN_18] == payday


@pytest.mark.parametrize("paid_out_of", _PAID_OUT_OF)
@pytest.mark.parametrize("says", ["true", "false"])
def test_a_new_ones_rows_are_in_the_paychecks_its_page_lists(
    auth_client, seed_user, kind, paid_out_of, says,
):
    """January's in the one it leaves, and February's on an open day in its own."""
    due, before, after = paid_out_of
    door = "/templates" if kind == "bill" else "/transfers"
    typed = {
        **cadence_payload(unit=RecurrenceUnitEnum.MONTH, starts_on=due),
        "business_day_before": says,
    }
    payday = before if says == "true" else after

    page = auth_client.get("/templates/preview-recurrence", query_string=typed)
    assert (
        f"<li>{payday:%b %d, %Y} - {payday + timedelta(days=6):%b %d, %Y}</li>"
        "<li>Feb 16, 2026 - Feb 22, 2026</li>"
    ) in page.data.decode()

    form = enabled_form_controls(auth_client.get(f"{door}/new").data.decode(), door)
    accounts = (
        {"leftover_answer_id": leftover_answer_for()} if kind == "bill"
        else {"to_account_id": empty_savings(seed_user).id}
    )
    assert auth_client.post(door, data={
        **form, "name": "Rent", "amount": "100.00",
        "category_id": seed_user["categories"]["Rent"].id, **accounts, **typed,
    }).status_code == 302
    item = db.session.query(
        TransactionTemplate if kind == "bill" else TransferTemplate,
    ).one()
    assert _paydays(item) == {due: payday, due + timedelta(days=31): _FEB_16}


@pytest.mark.parametrize("due, before", [
    (due, before) for due in (_JAN_18, _JAN_19) for before in (True, False)
])
def test_adding_paychecks_writes_it_once(auth_client, seed_user, kind, due, before):
    """Three saved, the last ending Sunday, Jan 18, the day before a holiday payday.

    Before, the last saved one pays it and it has its row.  After, the next one does.
    Its page says which until then, and the paychecks added leave one row either way.
    """
    _paid_mondays(seed_user, 3)
    item = monthly_item(seed_user, kind, due, before=before)
    assert _paydays(item) == ({due: _JAN_12} if before else {})

    listed = listed_by(auth_client, item).dates[0]
    assert (listed.due_after, listed.paycheck, listed.moves_on) == (
        (due, _JAN_12, _JAN_16) if before else (due, None, _JAN_20)
    )

    assert auth_client.post(
        "/pay-periods/extend", data={"num_periods": "2"},
    ).status_code == 302
    assert _paydays(item) == {due: _JAN_12 if before else _JAN_19}


class TestThePaydaysAreRebuilt:
    """Each row goes to the new paycheck that pays it."""

    @pytest.mark.parametrize("bill", [
        (due, *going) for due in (_JAN_18, _JAN_19)
        for going in ((True, date(2026, 1, 13)), (False, _JAN_20))
    ])
    def test_a_day_later_from_jan_13(self, auth_client, seed_user, kind, bill):
        """Paid each Tuesday: both due days are in Jan 13's, and going after leaves Jan 20's."""
        due, before, payday = bill
        item = monthly_item(seed_user, kind, due, before=before)
        row = row_answering(item, due)

        _rebuild(auth_client, "2026-01-13", 6)

        assert _paydays(item)[due] == payday
        assert row_answering(item, due).id == row.id

    def test_one_the_new_last_paycheck_pays_the_day_after_it_ends(
        self, auth_client, seed_user, kind,
    ):
        """One paycheck from Jan 12, and a bill of Monday, Jan 19 that leaves on Jan 16.

        Its item repeats every paycheck from Feb 16 now, and this one was planned before that.
        """
        item = monthly_item(seed_user, kind, _JAN_19, before=True)
        save_edit(
            auth_client, item, starts_on="2026-02-16", next_due_taken_by="2",
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)),
        )
        row = row_answering(item, _JAN_19)
        assert _paydays(item) == {
            _JAN_19: _JAN_12, _FEB_16: _FEB_16, date(2026, 2, 23): date(2026, 2, 23),
        }

        _rebuild(auth_client, "2026-01-12", 1)

        assert _paydays(item) == {_JAN_19: _JAN_12}
        assert row_answering(item, _JAN_19).id == row.id


@pytest.mark.parametrize("is_paid", [False, True])
@pytest.mark.parametrize("going", [
    (_JAN_16, _JAN_19, True, _JAN_16),
    (_JAN_20, _JAN_19, False, _JAN_20),
    (_JAN_20, _JAN_19, True, _JAN_12),
    (_JAN_21, _JAN_18, False, _JAN_12),
])
def test_one_payday_put_on_another_day_takes_what_leaves_from_it(
    auth_client, seed_user, kind, going, is_paid,
):
    """Jan 19's paycheck came on another day (step#7747), and is then put back on Jan 19.

    Paid Friday the 16th, it pays what leaves that day.  Paid on the 20th it pays what leaves
    then, though that was due the day before, and one that left on the 16th is Jan 12's still.
    Paid on the 21st, the 20th is Jan 12's.  A save of the item agrees, and put back the row is
    where it was.
    """
    now, due, before, payday = going
    item = monthly_item(seed_user, kind, due, before=before)
    if is_paid:
        _pay(auth_client, row_answering(item, due))
    stood = _paydays(item)
    assert stood == {due: _JAN_12 if before else _JAN_19, due + timedelta(days=31): _FEB_16}

    put_payday_on(seed_user["user"].id, _JAN_19, now)
    moved = [_paydays(item)]
    save_edit(auth_client, item)
    moved.append(_paydays(item))
    put_payday_on(seed_user["user"].id, now, _JAN_19)

    assert moved == [{**stood, due: payday}] * 2
    assert _paydays(item) == stood
