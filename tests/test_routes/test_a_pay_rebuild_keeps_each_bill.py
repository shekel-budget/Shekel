"""
Shekel Budget App -- a rebuilt pay schedule keeps each bill

Step#5216, its task#5692.  Changing the paydays changes when a bill that repeats by paycheck
is due and which paycheck every other bill falls in, and it neither creates a bill nor drops
one (**ruling#5682**).  What it replaced deleted the paychecks with the bills in them and
wrote new ones: a bill paid early was owed again, a deleted one came back, and a typed amount
was lost behind a warning that counted bills nothing was lost of (**ruling#6242**).

Paydays are every second Friday from Jan 2 to May 8; today is Jan 20, in Jan 16's paycheck, so
a rebuild replaces Jan 30's and later.  Every case posts the Settings form, without agreeing to
lose anything unless it says so, over a $100.00 bill and over a transfer to savings.
"""

import re
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import BusinessDayShiftEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.services.recurrence import EndsOnDate
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._held_clock import held_at
from tests._recurring_items import every_row_of, monthly_item, recurring_item, row_answering
from tests._test_helpers import (
    add_txn,
    leftover_answer_for,
    months_deleted,
    record_paydays_across_a_hole,
    rhythm_of,
    shift_form_value,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_routes.test_a_line_re_dated import _pay, _re_date
from tests.test_routes.test_an_answer_takes_the_whole_edit import _save, _type_over
from tests.test_routes.test_card_repeating_row_moved import _move

_JAN_2 = date(2026, 1, 2)
_JAN_16 = date(2026, 1, 16)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)
_FEB_1 = date(2026, 2, 1)
_FEB_2 = date(2026, 2, 2)
_FEB_13 = date(2026, 2, 13)
_FEB_16 = date(2026, 2, 16)
_FEB_27 = date(2026, 2, 27)
_MAR_2 = date(2026, 3, 2)
_MAR_13 = date(2026, 3, 13)
_MAR_16 = date(2026, 3, 16)
_MAR_30 = date(2026, 3, 30)
_APR_10 = date(2026, 4, 10)
_APR_13 = date(2026, 4, 13)


pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="on_jan_20", autouse=True)
def _on_jan_20():
    """Today is Jan 20, inside Jan 16's paycheck."""
    with held_at(date(2026, 1, 20)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which engine's rows the case is over."""
    return request.param


def _by_paycheck(seed_user, kind, starts_on, every=1):
    """A $100.00 *kind* every *every* paychecks from *starts_on*, generated and committed."""
    return recurring_item(
        seed_user, kind, replace(EVERY_PERIOD, interval_n=every), starts_on, "100.00",
    )


def _post_rebuild(client, start, **typed):
    """Post the rebuild form: six paychecks from *start*, 14 days apart unless *typed*."""
    return client.post("/pay-periods/regenerate", data={
        "new_start_date": start.isoformat(), "num_periods": "6",
        "cadence_kind": "fixed_days", "cadence_days": "14", "shift": shift_form_value(),
        **typed,
    })


def _rebuild(client, start, **typed):
    """Rebuild from *start*, the page asking nothing first."""
    response = _post_rebuild(client, start, **typed)
    assert response.status_code == 302, re.findall(
        r"permanently discard[^<]*", response.data.decode(),
    )
    with client.session_transaction() as session:
        said = [message for _category, message in session.pop("_flashes", [])]
    assert any(one.startswith("Rebuilt the schedule") for one in said), said


def _asked_about(response):
    """How many items the confirm page says a change would discard."""
    assert response.status_code == 422
    return int(re.search(
        r"permanently discard (\d+) item", response.data.decode(),
    ).group(1))


def _paydays():
    """``{pay period id: its payday}``, read back."""
    db.session.expire_all()
    return {period.id: period.start_date for period in db.session.query(PayPeriod)}


def _line(definition):
    """``[(place, date, its paycheck's payday)]`` of *definition*'s rows, in order."""
    payday = _paydays()
    return sorted(
        (row.place_in_line, row.occurs_on, payday[row.pay_period_id])
        for row in every_row_of(definition).values()
    )


def _on_its_payday(*places):
    """The :func:`_line` of bills each in the paycheck that opens on its date."""
    return [(place, day, day) for place, day in places]


def _answer(client, bill, *, is_envelope):
    """Say what happens to *bill*'s money left over by the words under its name on Recurring."""
    assert client.post(
        f"/templates/{bill.id}/leftover-answer",
        data={"leftover_answer_id": str(leftover_answer_for(is_envelope=is_envelope))},
        headers={"HX-Request": "true"},
    ).status_code == 200


def _starts(definition):
    """``(date, place)`` where *definition*'s line starts, read back."""
    db.session.expire_all()
    newest = definition.recurrence_rule.newest
    return newest.starts_on, newest.from_place


class TestAPaydayMoves:
    """Three days later: Jan 30, Feb 13, Feb 27 become Feb 2, Feb 16, Mar 2, and so on."""

    def test_a_bill_paid_early_is_not_owed_again(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Jan 30's, paid from Jan 16's paycheck, is the one Feb 2 would have asked for."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        early = _move(auth_client, row_answering(bill, _JAN_30), seed_periods[1])
        _pay(auth_client, early)

        _rebuild(auth_client, _FEB_2)

        assert _line(bill) == sorted([
            (1, _JAN_16, _JAN_16), (2, _JAN_30, _JAN_16),
            *_on_its_payday((3, _FEB_16), (4, _MAR_2), (5, _MAR_16), (6, _MAR_30), (7, _APR_13)),
        ])

    def test_so_is_the_first_of_a_line_that_starts_on_the_payday_that_moves(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """The task's case: the start is Jan 30 itself, and is Feb 2 after, still place 1."""
        bill = _by_paycheck(seed_user, kind, _JAN_30)
        early = _move(auth_client, row_answering(bill, _JAN_30), seed_periods[1])
        _pay(auth_client, early)

        _rebuild(auth_client, _FEB_2)

        assert _starts(bill) == (_FEB_2, 1)
        assert _line(bill) == [
            (1, _JAN_30, _JAN_16),
            *_on_its_payday((2, _FEB_16), (3, _MAR_2), (4, _MAR_16), (5, _MAR_30), (6, _APR_13)),
        ]

    def test_each_bill_keeps_what_its_owner_did_to_it(
        self, auth_client, seed_user, kind,
    ):
        """Feb 13's note and Feb 27's $75.00 on their new paydays; Mar 13's stays deleted."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        noted, typed, gone = (
            row_answering(bill, day) for day in (_FEB_13, _FEB_27, _MAR_13)
        )
        noted.notes = "Ask about the rate"
        db.session.commit()
        _type_over(auth_client, typed, "75.00")
        delete_by_its_popover(auth_client, gone)
        ids = noted.id, typed.id

        _rebuild(auth_client, _FEB_2)

        rows = every_row_of(bill)
        noted, typed = (rows[row_id] for row_id in ids)
        assert (noted.occurs_on, noted.due_date, noted.notes) == (
            _FEB_16, _FEB_16, "Ask about the rate",
        )
        figure = typed.amount if kind == "transfer" else typed.estimated_amount
        assert (typed.occurs_on, typed.due_date, figure) == (_MAR_2, _MAR_2, Decimal("75.00"))
        assert months_deleted(bill) == [(5, None)]
        assert [place for place, _day, _payday in _line(bill)] == [1, 2, 3, 4, 6, 7]

    def test_a_bill_put_in_a_paycheck_by_hand_goes_with_it(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Feb 13's, put in Feb 27's paycheck, is in Mar 2's after and keeps its date."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        _move(auth_client, row_answering(bill, _FEB_13), seed_periods[4])

        _rebuild(auth_client, _FEB_2)

        assert (3, _FEB_13, _MAR_2) in _line(bill)
        assert [place for place, _day, _payday in _line(bill)] == [1, 2, 3, 4, 5, 6, 7]

    @pytest.mark.parametrize("drop", ["delete", "cancel"])
    def test_the_same_rebuild_again_changes_nothing(
        self, auth_client, seed_user, kind, drop,
    ):
        """Mar 13's, not wanted: deleted it is still gone, cancelled it is in Mar 16's paycheck.

        After the first rebuild and after the second.
        """
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        gone = row_answering(bill, _MAR_13)
        if drop == "delete":
            delete_by_its_popover(auth_client, gone)
        else:
            door = "transfers/instance" if kind == "transfer" else "transactions"
            assert auth_client.post(f"/{door}/{gone.id}/cancel").status_code == 200

        _rebuild(auth_client, _FEB_2)
        once = _line(bill), months_deleted(bill)
        assert [one for one in once[0] if one[0] == 5] == (
            [] if drop == "delete" else [(5, _MAR_13, _MAR_16)]
        )
        assert once[1] == ([(5, None)] if drop == "delete" else [])
        _rebuild(auth_client, _FEB_2)

        assert (_line(bill), months_deleted(bill)) == once

    @pytest.mark.parametrize("goes", [(_JAN_30, _JAN_16), (_JAN_31, _FEB_2)])
    def test_a_monthly_bill_goes_where_its_money_leaves(
        self, auth_client, seed_user, kind, goes,
    ):
        """Both were in Jan 30's paycheck, and Jan 16's runs through Feb 1 now.

        The 30th's is in it.  The 31st is a Saturday, so that one leaves on Monday, Feb 2, the
        new payday (step#1253).
        """
        due, payday = goes
        bill = monthly_item(seed_user, kind, due)
        first = row_answering(bill, due).id
        assert (1, due, _JAN_30) in _line(bill)

        _rebuild(auth_client, _FEB_2)

        assert (1, due, payday) in _line(bill)
        assert row_answering(bill, due).id == first

    def test_a_gap_filled_takes_its_bills_from_the_paycheck_that_ran_over_it(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """An old gap: Jan 16's paycheck runs to Feb 26, so it holds Feb 5's bill.

        Rebuilt from Jan 30 it ends Jan 29, and Feb 5 is in Jan 30's.
        """
        auth_client.post("/pay-periods/truncate", data={
            "keep_through_period_id": str(seed_periods[1].id),
        })
        record_paydays_across_a_hole(seed_user["user"].id, _FEB_27, 3, rhythm_of(14))
        db.session.commit()
        bill = monthly_item(seed_user, kind, date(2026, 2, 5))
        assert _line(bill)[0] == (1, date(2026, 2, 5), _JAN_16)

        _rebuild(auth_client, _JAN_30)

        assert _line(bill)[0] == (1, date(2026, 2, 5), _JAN_30)

    def test_an_archived_bill_that_starts_there_comes_back_on_the_new_payday(
        self, auth_client, seed_user,
    ):
        """Its rows are away while the paydays move, so only its start can say."""
        bill = _by_paycheck(seed_user, "bill", _JAN_30)
        assert auth_client.post(f"/templates/{bill.id}/archive").status_code == 302

        _rebuild(auth_client, _FEB_2)
        assert _starts(bill) == (_FEB_2, 1)

        assert auth_client.post(f"/templates/{bill.id}/unarchive").status_code == 302
        assert _line(bill)[:2] == _on_its_payday((1, _FEB_2), (2, _FEB_16))


class TestADayItsOwnerTyped:
    """A bill every paycheck with "Feb 4" typed as next due: Jan 30's paycheck pays it."""

    @pytest.mark.parametrize("start, due", [
        # Its paycheck opens Feb 2 and covers Feb 4; opening Feb 5 it does not.
        (_FEB_2, date(2026, 2, 4)), (date(2026, 2, 5), date(2026, 2, 5)),
    ])
    def test_it_stands_while_its_paycheck_covers_it(
        self, auth_client, seed_user, kind, start, due,
    ):
        """The start the rule stores and the bill's own date move together, or neither does."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        save_edit(auth_client, bill, starts_on="2026-02-04")
        assert _starts(bill) == (date(2026, 2, 4), 2)
        assert _line(bill)[:3] == [
            (1, _JAN_16, _JAN_16), (2, date(2026, 2, 4), _JAN_30), (3, _FEB_13, _FEB_13),
        ]

        _rebuild(auth_client, start)

        following = start + timedelta(days=14)
        assert _starts(bill) == (due, 2)
        assert _line(bill)[:3] == [
            (1, _JAN_16, _JAN_16), (2, due, start), (3, following, following),
        ]

    @pytest.fixture(name="envelope")
    def _envelope(self, auth_client, seed_user):
        """The bill, made an envelope since: due Jan 30, its paycheck's payday."""
        bill = _by_paycheck(seed_user, "bill", _JAN_16)
        save_edit(auth_client, bill, starts_on="2026-02-04")
        _answer(auth_client, bill, is_envelope=True)
        assert _line(bill)[:3] == _on_its_payday((1, _JAN_16), (2, _JAN_30), (3, _FEB_13))
        return bill

    @pytest.mark.parametrize("start", [_FEB_2, date(2026, 2, 5)])
    def test_an_envelope_goes_to_its_new_payday(self, auth_client, envelope, start):
        """Whether or not the new paycheck covers Feb 4, which it is due again as a bill."""
        _rebuild(auth_client, start)

        assert _line(envelope)[:2] == _on_its_payday((1, _JAN_16), (2, start))
        _answer(auth_client, envelope, is_envelope=False)
        assert _line(envelope)[1] == (2, max(start, date(2026, 2, 4)), start)

    def test_an_envelope_deleted_stays_deleted(self, auth_client, envelope):
        """Jan 30's was not wanted: Feb 2's paycheck, which replaces its own, has none."""
        delete_by_its_popover(auth_client, row_answering(envelope, _JAN_30))

        _rebuild(auth_client, _FEB_2)

        assert months_deleted(envelope) == [(2, None)]
        assert _line(envelope)[:2] == _on_its_payday((1, _JAN_16), (3, _FEB_16))

    def test_an_envelope_is_written_back(self, auth_client, envelope, seed_periods):
        """Its paychecks removed, nothing of it is lost: the page asks nothing first."""
        assert auth_client.post("/pay-periods/truncate", data={
            "keep_through_period_id": str(seed_periods[1].id),
        }).status_code == 302
        assert _line(envelope) == _on_its_payday((1, _JAN_16))

    def test_paid_early_it_is_not_owed_again(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Paid from Jan 16's paycheck, and its own is Feb 5's now: the next is Feb 19's."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        save_edit(auth_client, bill, starts_on="2026-02-04")
        early = _move(auth_client, row_answering(bill, date(2026, 2, 4)), seed_periods[1])
        _pay(auth_client, early)

        _rebuild(auth_client, date(2026, 2, 5))

        assert _line(bill)[:3] == [
            (1, _JAN_16, _JAN_16), (2, date(2026, 2, 4), _JAN_16),
            (3, date(2026, 2, 19), date(2026, 2, 19)),
        ]


class TestAPaydayMovesEarlier:
    """June 19 is a holiday: paid on the 18th once the schedule pays before a closed day."""

    def test_the_bill_paid_early_is_not_owed_again(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """A line starting June 19, its first paid from Jan 16's paycheck."""
        auth_client.post("/pay-periods/extend", data={"num_periods": "4"})
        bill = _by_paycheck(seed_user, kind, date(2026, 6, 19))
        early = _move(auth_client, row_answering(bill, date(2026, 6, 19)), seed_periods[1])
        _pay(auth_client, early)

        _rebuild(
            auth_client, _JAN_30, num_periods="12",
            shift=shift_form_value(BusinessDayShiftEnum.PRIOR),
        )

        june_18 = date(2026, 6, 18)
        assert june_18 in _paydays().values()
        assert _starts(bill) == (june_18, 1)
        assert _line(bill) == [
            (1, date(2026, 6, 19), _JAN_16), (2, date(2026, 7, 2), date(2026, 7, 2)),
        ]


class TestTheRhythmChanges:
    """Every seven days from Jan 30: Jan 30, Feb 6, Feb 13, Feb 20, Feb 27, Mar 6."""

    def test_the_bills_keep_their_order_and_their_amounts(
        self, auth_client, seed_user, kind,
    ):
        """Places 2 to 7 are the six new paydays; Feb 27's $75.00 was place 4's, now Feb 20."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        typed = row_answering(bill, _FEB_27)
        _type_over(auth_client, typed, "75.00")
        typed_id = typed.id

        _rebuild(auth_client, _JAN_30, cadence_days="7")

        assert _line(bill) == _on_its_payday(
            (1, _JAN_16), (2, _JAN_30), (3, date(2026, 2, 6)), (4, _FEB_13),
            (5, date(2026, 2, 20)), (6, _FEB_27), (7, date(2026, 3, 6)),
        )
        row = every_row_of(bill)[typed_id]
        assert (row.place_in_line, row.occurs_on) == (4, _FEB_13)

    def test_a_bill_put_in_a_paycheck_by_hand_stays_in_the_one_that_covers_it(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Apr 1's, put in Apr 10's paycheck, with pay made monthly on the 1st: Apr 1's pays it.

        May 1's would pay it beside its own.
        """
        bill = monthly_item(seed_user, kind, date(2026, 4, 1))
        april = _move(auth_client, row_answering(bill, date(2026, 4, 1)), seed_periods[7])

        _rebuild(auth_client, _FEB_1, cadence_kind="monthly", day_of_month="1")

        assert _line(bill)[:2] == [
            (1, date(2026, 4, 1), date(2026, 4, 1)), (2, date(2026, 5, 1), date(2026, 5, 1)),
        ]
        assert april.place_in_line == 1

    def test_a_start_still_to_come_is_the_first_payday_on_or_after_it(
        self, auth_client, seed_user, kind,
    ):
        """From Feb 27, paid every 21 days from Jan 30: Feb 20 is before it, Mar 13 is not."""
        bill = _by_paycheck(seed_user, kind, _FEB_27)

        _rebuild(auth_client, _JAN_30, cadence_days="21")

        assert _starts(bill) == (_MAR_13, 1)
        assert _line(bill)[0] == (1, _MAR_13, _MAR_13)


class TestAnEndDate:
    """A bill every paycheck from Jan 16 through a date."""

    @staticmethod
    def _ending(seed_user, kind, end):
        """The bill, its end stated and the rows past it taken out as an edit takes them."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        _re_date(bill, _JAN_16, 1, end_bound=EndsOnDate(on=end))
        for row in every_row_of(bill).values():
            if row.occurs_on > end:
                db.session.delete(row)
        db.session.commit()
        return bill

    def test_it_follows_the_last_bill_to_a_later_payday(
        self, auth_client, seed_user, kind,
    ):
        """Through Feb 13 is three bills; the third is Feb 16's now, so it ends that day."""
        bill = self._ending(seed_user, kind, _FEB_13)

        _rebuild(auth_client, _FEB_2)

        db.session.expire_all()
        assert bill.recurrence_rule.end_date == _FEB_16
        assert _line(bill) == _on_its_payday((1, _JAN_16), (2, _FEB_2), (3, _FEB_16))

    def test_a_payday_moving_inside_it_brings_no_bill_in(
        self, auth_client, seed_user, kind,
    ):
        """Through June 18, the day before the 12th payday; paid early that is June 18 itself.

        The line has its 11 bills, Jan 16 to Jun 5, either side, so it ends June 17.
        """
        auth_client.post("/pay-periods/extend", data={"num_periods": "4"})
        bill = self._ending(seed_user, kind, date(2026, 6, 18))
        assert _line(bill)[-1] == (11, date(2026, 6, 5), date(2026, 6, 5))

        _rebuild(
            auth_client, _JAN_30, num_periods="12",
            shift=shift_form_value(BusinessDayShiftEnum.PRIOR),
        )

        assert date(2026, 6, 18) in _paydays().values()
        db.session.expire_all()
        assert bill.recurrence_rule.end_date == date(2026, 6, 17)
        assert _line(bill)[-1] == (11, date(2026, 6, 5), date(2026, 6, 5))

    def test_it_stands_where_the_rhythm_changes(
        self, auth_client, seed_user, kind,
    ):
        """Through Feb 27, then every 28 days from Jan 30: Jan 30 and Feb 27, no later."""
        bill = self._ending(seed_user, kind, _FEB_27)

        _rebuild(auth_client, _JAN_30, cadence_days="28")

        db.session.expire_all()
        assert bill.recurrence_rule.end_date == _FEB_27
        assert _line(bill) == _on_its_payday((1, _JAN_16), (2, _JAN_30), (3, _FEB_27))


def _write_a_note(client, row, note):
    """Type *note* in *row*'s popover, changing nothing else."""
    response = _save(client, row, notes=note)
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(row)
    assert (row.notes, row.is_override) == (note, False)


def _drop_april(client, paychecks, change, **typed):
    """Post *change*, either of the two that leave no paycheck reaching April."""
    if change == "a rebuild":
        return _post_rebuild(client, _FEB_2, num_periods="3", **typed)
    return client.post("/pay-periods/truncate", data={
        "keep_through_period_id": str(paychecks[4].id), **typed,
    })


class TestWhatIsLost:
    """The page counts only what a change really loses (ruling#6242)."""

    def test_an_item_entered_by_hand_is_counted_and_goes(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """One item, beside a bill typed over and one deleted, neither of them counted."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        _type_over(auth_client, row_answering(bill, _FEB_27), "75.00")
        delete_by_its_popover(auth_client, row_answering(bill, _MAR_13))
        by_hand = add_txn(db.session, seed_user, seed_periods[3], "Cash", "50.00")
        db.session.commit()
        by_hand_id = by_hand.id
        before = _line(bill)

        assert _asked_about(_post_rebuild(auth_client, _FEB_2)) == 1
        assert _line(bill) == before

        _rebuild(auth_client, _FEB_2, confirm_discard="true")
        assert db.session.get(Transaction, by_hand_id) is None
        assert len(_line(bill)) == 6 and months_deleted(bill) == [(5, None)]

    def test_a_payday_rebuilt_on_its_own_day_is_the_same_paycheck(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """The same 14 days from Jan 30 moves nothing, and an item by hand still goes."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        by_hand = add_txn(db.session, seed_user, seed_periods[3], "Cash", "50.00")
        db.session.commit()
        by_hand_id, before = by_hand.id, _line(bill)
        paydays = {period_id: day for period_id, day in _paydays().items() if day <= _APR_13}

        assert _asked_about(_post_rebuild(auth_client, _JAN_30)) == 1
        _rebuild(auth_client, _JAN_30, confirm_discard="true")

        assert _paydays() == paydays
        assert db.session.get(Transaction, by_hand_id) is None
        assert _line(bill) == [one for one in before if one[1] <= _APR_13]

    def test_a_typed_bill_past_the_last_new_paycheck_is_counted(
        self, auth_client, seed_user, kind,
    ):
        """Three paychecks from Feb 2 end Mar 15: of the bills past it one was typed over."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        _type_over(auth_client, row_answering(bill, _APR_10), "75.00")

        assert _asked_about(_post_rebuild(auth_client, _FEB_2, num_periods="3")) == 1

    @pytest.mark.parametrize("change", ["a rebuild", "removing later paychecks"])
    def test_a_bill_with_a_note_is_counted_where_it_goes(
        self, auth_client, seed_user, seed_periods, kind, change,
    ):
        """Three paychecks from Feb 2 end Mar 15, and so does keeping up to Feb 27's.

        Apr 10's goes with its note, once the owner agrees.  Before, nothing was asked.
        """
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        _write_a_note(auth_client, row_answering(bill, _APR_10), "Ask about the refund")
        before = _line(bill)

        assert _asked_about(_drop_april(auth_client, seed_periods, change)) == 1
        assert _line(bill) == before

        agreed = _drop_april(auth_client, seed_periods, change, confirm_discard="true")
        assert agreed.status_code == 302
        assert _APR_10 not in [day for _place, day, _payday in _line(bill)]

    @pytest.mark.parametrize("change", ["a rebuild", "removing later paychecks"])
    def test_a_note_of_spaces_is_no_note(
        self, auth_client, seed_user, seed_periods, kind, change,
    ):
        """Nothing is asked, as an edit of the bill asks nothing over one."""
        bill = _by_paycheck(seed_user, kind, _JAN_16)
        row_answering(bill, _APR_10).notes = "  "
        db.session.commit()

        assert _drop_april(auth_client, seed_periods, change).status_code == 302

    def test_removing_later_paychecks_counts_no_bill_from_the_older_dates(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """On the 25th from Feb 25, then the 20th from April: Feb 25's and Mar 25's come back.

        Nothing is asked over either, since adding the paychecks again plans both on the days
        they had.  Both were counted as lost, and were (step#5218).
        """
        bill = monthly_item(seed_user, kind, date(2026, 2, 25))
        save_edit(auth_client, bill, starts_on="2026-04-20")
        before = _line(bill)
        assert before == [
            (1, date(2026, 2, 25), _FEB_13), (2, date(2026, 3, 25), _MAR_13),
            (3, date(2026, 4, 20), _APR_10), (4, date(2026, 5, 20), date(2026, 5, 8)),
        ]
        first_removed = seed_periods[3].start_date

        assert auth_client.post("/pay-periods/truncate", data={
            "keep_through_period_id": str(seed_periods[2].id),
        }).status_code == 302
        assert not _line(bill)
        assert auth_client.post("/pay-periods/generate", data={
            "start_date": first_removed.isoformat(), "num_periods": "7",
            "cadence_days": "14",
        }).status_code == 302

        assert _line(bill) == before

    def test_a_rebuild_keeps_a_bill_from_the_older_dates(
        self, auth_client, seed_user, kind,
    ):
        """Feb 25's and Mar 25's stay where their dates fall, and nothing is asked.

        April's is still due Saturday the 25th, so it leaves on Monday the 27th, which the
        seventh paycheck pays (step#1253).  Six end on Apr 26, and the page asks about the one
        past them.
        """
        bill = monthly_item(seed_user, kind, date(2026, 2, 25))
        _re_date(bill, date(2026, 4, 20), 3)
        assert _asked_about(_post_rebuild(auth_client, _FEB_2)) == 1

        _rebuild(auth_client, _FEB_2, num_periods="7")
        assert _line(bill)[:2] == [
            (1, date(2026, 2, 25), _FEB_16), (2, date(2026, 3, 25), _MAR_16),
        ]


class TestTheOtherDoors:
    """What changing the first paychecks does to the bills in them and after them."""

    @pytest.mark.parametrize("note, goes", [("Ask about the refund", False), ("  ", True)])
    def test_the_first_paychecks_stay_while_one_holds_a_bill_with_a_note(
        self, auth_client, seed_user, seed_periods, note, goes,
    ):
        """A note is something the owner entered, so the bill holding one is named (ruling#544)."""
        bill = _by_paycheck(seed_user, "bill", _JAN_2)
        noted = row_answering(bill, _JAN_2)
        noted.notes = note
        db.session.commit()
        named = bill.name

        said = auth_client.post("/pay-periods/remove-earlier", data={
            "start_from_period_id": str(seed_periods[1].id),
        }, follow_redirects=True).get_data(as_text=True)

        refusal = f"The 2026-01-02 paycheck holds 1 item you entered or changed ({named})."
        assert (refusal in said) is not goes
        assert (_JAN_2 not in _paydays().values()) is goes

    def test_removing_the_first_paychecks_leaves_the_later_bills_their_places(
        self, auth_client, seed_user, seed_periods,
    ):
        """Every second paycheck from Jan 2: Jan 2, Jan 30, Feb 27.  From Jan 16 on, Jan 30.

        Counted again from the first paycheck left it would be Jan 16, Feb 13, Feb 27.
        """
        bill = _by_paycheck(seed_user, "bill", _JAN_2, every=2)
        db.session.delete(row_answering(bill, _JAN_2))
        db.session.commit()

        response = auth_client.post("/pay-periods/remove-earlier", data={
            "start_from_period_id": str(seed_periods[1].id),
        })
        assert response.status_code == 302
        assert _starts(bill) == (_JAN_30, 2)

        auth_client.post("/pay-periods/extend", data={"num_periods": "2"})
        assert [(place, day) for place, day, _payday in _line(bill)] == [
            (2, _JAN_30), (3, _FEB_27), (4, date(2026, 3, 27)), (5, date(2026, 4, 24)),
            (6, date(2026, 5, 22)),
        ]

    @pytest.mark.parametrize("removed, starts, brought_back", [
        # Jan 2's is gone, and the older dates start at the second bill, Jan 16's.
        (1, [(_JAN_16, 2), (_FEB_13, 4)], [(2, _JAN_16), (3, _JAN_30), (4, _FEB_13)]),
        # Both are gone, so the older dates start at the third, Jan 30's.
        (2, [(_JAN_30, 3), (_FEB_13, 4)], [(3, _JAN_30), (4, _FEB_13)]),
        # Every bill of the older dates is gone, and the dates with them.
        (3, [(_FEB_13, 4)], [(4, _FEB_13)]),
    ])
    def test_older_dates_go_with_the_first_paychecks(
        self, auth_client, seed_user, seed_periods, *, removed, starts, brought_back,
    ):
        """Every paycheck from Jan 2, its fourth stated again as Feb 13's: two sets of dates.

        Left starting at place 1, the older set would name its three places from the first
        paycheck kept, and generating again would plan a bill twice (step#5218).
        """
        bill = _by_paycheck(seed_user, "bill", _JAN_2)
        _re_date(bill, _FEB_13, 4)

        assert auth_client.post("/pay-periods/remove-earlier", data={
            "start_from_period_id": str(seed_periods[removed].id),
        }).status_code == 302

        db.session.expire_all()
        assert sorted(
            (one.starts_on, one.from_place) for one in bill.recurrence_rule.stretches
        ) == starts
        auth_client.post("/pay-periods/extend", data={"num_periods": "1"})
        assert _line(bill)[:len(brought_back)] == _on_its_payday(*brought_back)
