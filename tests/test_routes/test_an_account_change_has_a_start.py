"""
Shekel Budget App -- an account change starts at the first unpaid bill, or the date typed

Step#5218, its task#7044 (**ruling#5375**, **ruling#5374**).  A repeating item holds the
account it is on now, and each account it was on before with how far it reached, so a bill
written again comes back on the account it had.  Before, one account was kept: a move from
Mar 1 was forgotten once the later paychecks were removed and added back, and January's and
February's rent came back on the new account; and an overdue bill in a paycheck that had
ended stayed behind when every other unpaid one moved.

Paydays are every second Friday from Nov 28, 2025 (Dec 12, Dec 26, Jan 9, Jan 23, Feb 6,
Feb 20, Mar 6) to May 29, 2026.  Checking and Holiday Fund open on Nov 28 at $1,000.00 and
$500.00.  Every save posts what its page renders, over a bill paid from Checking and over a
transfer from Checking to Savings.  Rent is $1,200.00 on the 1st from Dec 1, and the phone
$80.00 on the 8th from Dec 8.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.account import Account
from app.models.pay_period import PayPeriod
from app.services.balance_at import BalanceContext, balance_at
from tests._card_terms import named_card
from tests._definition_edits import delete_by_its_popover, post_edit, save_edit
from tests._empty import EMPTY_LIST
from tests._held_clock import signed_in_on
from tests._recurring_items import every_row_of, price_read_at, recurring_item, row_answering
from tests._test_helpers import (
    create_account_of_type,
    month_brought_back,
    months_deleted,
    rebuild_calendar,
    restate_account_opening,
    shift_form_value,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._not_in_the_balance import says_it_is_not_in
from tests.test_routes._notices import LEFT_IN_PLACE
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_save_from_a_later_date import _account_of, _moved_to
from tests.test_routes.test_a_transfer_move_asks_about_rows_changed_by_hand import (
    _said,
    _where,
)
from tests.test_routes.test_an_answer_takes_the_whole_edit import _answered, _follow, _type_over
from tests.test_routes.test_an_archived_item_brought_back import _press
from tests.test_routes.test_card_repeating_row_moved import _save
from tests.test_routes.test_definition_edit_strands_no_row import _account_opened_on

_NOV_28 = date(2025, 11, 28)
_DEC_1 = date(2025, 12, 1)
_DEC_8 = date(2025, 12, 8)
_DEC_10 = date(2025, 12, 10)
_DEC_14 = date(2025, 12, 14)
_DEC_31 = date(2025, 12, 31)
_JAN_1 = date(2026, 1, 1)
_JAN_8 = date(2026, 1, 8)
_JAN_10 = date(2026, 1, 10)
_FEB_1 = date(2026, 2, 1)
_FEB_8 = date(2026, 2, 8)
_MAR_1 = date(2026, 3, 1)
_MAR_6 = date(2026, 3, 6)
_MAR_8 = date(2026, 3, 8)
_MAR_10 = date(2026, 3, 10)
_MAR_15 = date(2026, 3, 15)
_MAR_25 = date(2026, 3, 25)
_FEB_15 = date(2026, 2, 15)
_FEB_20 = date(2026, 2, 20)
_FEB_25 = date(2026, 2, 25)
_JAN_9 = date(2026, 1, 9)
_JAN_15 = date(2026, 1, 15)
_JAN_25 = date(2026, 1, 25)
_FROM_MAR_1 = {"effective_from": _MAR_1.isoformat()}


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to May 29, 2026."""
    return rebuild_calendar(seed_user["user"].id, _NOV_28, 14, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="holiday_fund")
def _holiday_fund(seed_user):
    """A savings account opened on Nov 28 with $500.00."""
    account = create_account_of_type(
        seed_user, db.session, "Savings", "Holiday Fund",
        anchor_balance=Decimal("500.00"), observed_on=_NOV_28,
    )
    db.session.commit()
    return account


def _remove_the_later_paychecks(client, keep_through):
    """Remove every paycheck after the one opening on *keep_through*, by the Settings form."""
    kept = db.session.query(PayPeriod).filter_by(start_date=keep_through).one()
    response = client.post("/pay-periods/truncate", data={
        "keep_through_period_id": str(kept.id),
    })
    assert response.status_code == 302, "the page asked before removing"
    db.session.expire_all()


def _add_paychecks(client, count):
    """Add *count* paychecks to the end of the schedule, by the Settings form."""
    response = client.post("/pay-periods/extend", data={"num_periods": str(count)})
    assert response.status_code == 302
    db.session.expire_all()


def _held(account, day, as_of):
    """*account*'s balance at the end of *day*, read on *as_of*."""
    return balance_at(account, BalanceContext.build(account.user_id, as_of=as_of), day)


def _on(definition, *days):
    """The account each of *definition*'s rows for *days* is on."""
    return [_account_of(row_answering(definition, day)) for day in days]


@pytest.fixture(name="rent")
def _rent(auth_client, seed_user, kind, holiday_fund):
    """Rent, December's paid, moved to Holiday Fund from Mar 1.  Today is Dec 10."""
    rent = recurring_item(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
    with signed_in_on(auth_client, _DEC_10):
        _pay(auth_client, row_answering(rent, _DEC_1))
        save_edit(auth_client, rent, **_moved_to(kind, holiday_fund), **_FROM_MAR_1)
        yield rent


@pytest.fixture(name="before")
def _before(rent):
    """The account rent was on."""
    return _account_of(row_answering(rent, _DEC_1))


@pytest.fixture(name="phone")
def _phone(seed_user, kind):
    """The phone, none of it paid."""
    return recurring_item(seed_user, kind, MONTHLY, _DEC_8, "80.00")


@pytest.fixture(name="card")
def _a_card(seed_user):
    """A card opened on Nov 28."""
    card = named_card(seed_user)
    restate_account_opening(db.session, card, _NOV_28)
    db.session.commit()
    return card


class TestAMoveFromADateTyped:
    """The bills due from the date on move; the ones before it stay, however often rewritten."""

    def test_each_bill_written_again_comes_back_on_its_own(
        self, auth_client, rent, before, holiday_fund,
    ):
        """The card's case A: every paycheck after Dec 12's removed, then added back.

        January's and February's come back on the account they had, March's on Holiday Fund.
        """
        _remove_the_later_paychecks(auth_client, date(2025, 12, 12))
        assert {row.occurs_on for row in every_row_of(rent).values()} == {_DEC_1}

        _add_paychecks(auth_client, 12)

        assert _on(rent, _DEC_1, _JAN_1, _FEB_1, _MAR_1) == [
            before, before, before, holiday_fund.id,
        ]

    def test_each_balance_reads_the_same_written_or_not(
        self, auth_client, seed_user, rent, kind, holiday_fund,
    ):
        """Mar 10 is worked out alike with its bills saved, removed, and saved again.

        Checking pays December, January and February: 1,000 - 3 x 1,200 = -$2,600.00.
        A bill's March leaves Holiday Fund at 500 - 1,200 = -$700.00.  A transfer's leaves
        Checking for it: -$2,600.00 - 1,200 = -$3,800.00, Holiday Fund 500 + 1,200 =
        $1,700.00.
        """
        due = (
            (Decimal("-2600.00"), Decimal("-700.00")) if kind == "bill"
            else (Decimal("-3800.00"), Decimal("1700.00"))
        )

        def held():
            return tuple(
                _held(account, _MAR_10, _DEC_10)
                for account in (seed_user["account"], holiday_fund)
            )

        assert held() == due
        _remove_the_later_paychecks(auth_client, date(2025, 12, 12))
        assert held() == due, "worked out with no bill saved"
        _add_paychecks(auth_client, 12)
        assert held() == due, "saved again"
        assert every_row_of(rent)

    @pytest.mark.parametrize("kind", ["transfer"], indirect=True)
    def test_one_holding_a_note_before_it_is_not_reported(
        self, auth_client, phone, holiday_fund,
    ):
        """Jan 8's holds a note and stays by its own day, so neither save says it was left.

        A note keeps a transfer where a move would take it, and the page then names it
        (:meth:`TestAMoveWithNoDate.test_one_holding_a_note`).  This move starts Mar 1.
        """
        before = _account_of(row_answering(phone, _JAN_8))
        with signed_in_on(auth_client, _DEC_10):
            assert _save(
                auth_client, row_answering(phone, _JAN_8), notes="Call them first",
            ).status_code == 200

            moved = save_edit(
                auth_client, phone, to_account_id=str(holiday_fund.id), **_FROM_MAR_1,
            )
            renamed = save_edit(auth_client, phone, name="Mobile")

        assert _on(phone, _JAN_8, _MAR_8) == [before, holiday_fund.id]
        assert LEFT_IN_PLACE not in moved
        assert LEFT_IN_PLACE not in renamed

    def test_a_save_that_leaves_the_account_alone_leaves_its_start(
        self, auth_client, rent, before, holiday_fund,
    ):
        """Renamed on Dec 10: January's and February's do not move early."""
        save_edit(auth_client, rent, name="Rent and parking")

        assert _on(rent, _JAN_1, _FEB_1, _MAR_1) == [before, before, holiday_fund.id]


class TestAMoveWithNoDate:
    """Every unpaid bill moves, an overdue one in a paycheck that has ended included."""

    def test_an_overdue_one_moves(
        self, auth_client, seed_user, phone, kind, holiday_fund,
    ):
        """The card's case E: moved on Dec 14, Dec 8's unpaid, its paycheck over on Dec 11.

        By Jan 10 two are paid.  A bill's come out of Holiday Fund: 500 - 2 x 80 = $340.00,
        Checking $1,000.00.  A transfer's go into it: $660.00, Checking 1,000 - 160 =
        $840.00.
        """
        with signed_in_on(auth_client, _DEC_14):
            save_edit(auth_client, phone, **_moved_to(kind, holiday_fund))

            assert _on(phone, _DEC_8, _JAN_8) == [holiday_fund.id, holiday_fund.id]
            assert (
                _held(seed_user["account"], _JAN_10, _DEC_14),
                _held(holiday_fund, _JAN_10, _DEC_14),
            ) == (
                (Decimal("1000.00"), Decimal("340.00")) if kind == "bill"
                else (Decimal("840.00"), Decimal("660.00"))
            )

    def test_a_paid_one_stays_where_it_was_paid(
        self, auth_client, phone, kind, holiday_fund,
    ):
        """Dec 8's paid on Dec 10, moved on Dec 14: it stays, and Jan 8's moves."""
        before = _account_of(row_answering(phone, _DEC_8))
        with signed_in_on(auth_client, _DEC_10):
            _pay(auth_client, row_answering(phone, _DEC_8))
        with signed_in_on(auth_client, _DEC_14):
            save_edit(auth_client, phone, **_moved_to(kind, holiday_fund))

            assert _on(phone, _DEC_8, _JAN_8) == [before, holiday_fund.id]

    def test_one_holding_a_note(self, auth_client, phone, kind, holiday_fund):
        """Dec 8's holds a note: a transfer's stays and is named, a bill's moves with its note."""
        before = _account_of(row_answering(phone, _DEC_8))
        assert _save(
            auth_client, row_answering(phone, _DEC_8), notes="Call them first",
        ).status_code == 200
        with signed_in_on(auth_client, _DEC_14):
            page = save_edit(auth_client, phone, **_moved_to(kind, holiday_fund))

            assert _on(phone, _DEC_8, _JAN_8) == [
                before if kind == "transfer" else holiday_fund.id, holiday_fund.id,
            ]
            assert (LEFT_IN_PLACE in page) is (kind == "transfer")

    def test_onto_an_account_that_opened_after_the_overdue_one(
        self, auth_client, seed_user, phone, kind,
    ):
        """Later opens Dec 12, and its opening counts Dec 8 already.

        With no day typed Dec 8's would move there, so the save is refused and names it.
        From Jan 1 it stays where it was and Jan 8's moves.
        """
        before = _account_of(row_answering(phone, _DEC_8))
        with signed_in_on(auth_client, _DEC_14):
            later = _account_opened_on(seed_user, "Later", date(2025, 12, 12))

            page = _said(post_edit(auth_client, phone, **_moved_to(kind, later)))
            assert (
                'This change cannot be saved: "Rent" is still projected and due '
                "2025-12-08, and Later's books open 2025-12-12."
            ) in page
            db.session.expire_all()
            assert _on(phone, _DEC_8, _JAN_8) == [before, before]

            save_edit(auth_client, phone, **_moved_to(kind, later), effective_from="2026-01-01")
            assert _on(phone, _DEC_8, _JAN_8) == [before, later.id]


class TestAChangeStillToCome:
    """Rent moves on Mar 1, and what is saved or rebuilt meanwhile leaves that day alone."""

    def test_made_every_paycheck(self, auth_client, rent, before, holiday_fund):
        """Jan 9's and Feb 20's stay, Mar 6's is the first on Holiday Fund."""
        save_edit(auth_client, rent, **_repeats(RecurrenceUnitEnum.PERIOD))

        assert _on(rent, _JAN_9, _FEB_20, _MAR_6) == [before, before, holiday_fund.id]

    def test_moved_to_another_day(self, auth_client, rent, before, holiday_fund):
        """On the 25th from Dec 25, March's is due Feb 25: before Mar 1, so it goes back."""
        march = row_answering(rent, _MAR_1).id

        save_edit(auth_client, rent, starts_on="2025-12-25")

        assert row_answering(rent, _FEB_25).id == march
        assert _on(rent, _JAN_25, _FEB_25, _MAR_25) == [before, before, holiday_fund.id]

    def test_due_next_on_a_day_typed(self, auth_client, rent, before, holiday_fund):
        """January's is due the 12th and so is each after it: March's is Mar 12's."""
        save_edit(auth_client, rent, starts_on="2026-01-12")

        assert _on(rent, date(2026, 1, 12), date(2026, 2, 12), date(2026, 3, 12)) == [
            before, before, holiday_fund.id,
        ]

    def test_the_paydays_moved(self, auth_client, rent, before, holiday_fund):
        """Every paycheck, then paid ten days later: Dec 12's payday is Dec 22, and so on.

        Jan 9's is Jan 19's now and Feb 6's Feb 16's.  Feb 20's is Mar 2's, after Mar 1.
        """
        save_edit(auth_client, rent, **_repeats(RecurrenceUnitEnum.PERIOD))

        assert auth_client.post("/pay-periods/regenerate", data={
            "new_start_date": "2025-12-22", "num_periods": "12",
            "cadence_kind": "fixed_days", "cadence_days": "14",
            "shift": shift_form_value(),
        }).status_code == 302
        db.session.expire_all()

        assert _on(rent, date(2026, 1, 19), date(2026, 2, 16), date(2026, 3, 2)) == [
            before, before, holiday_fund.id,
        ]

    @pytest.mark.parametrize("kind", ["transfer"], indirect=True)
    def test_its_repeat_taken_off_and_put_back(
        self, auth_client, rent, before, holiday_fund,
    ):
        """Only a transfer's form offers "Does not repeat"."""
        save_edit(auth_client, rent, recurrence_unit="")
        assert {row.occurs_on for row in every_row_of(rent).values()} == {_DEC_1}

        save_edit(auth_client, rent, **_repeats(RecurrenceUnitEnum.MONTH), starts_on="2026-01-01")

        assert _on(rent, _JAN_1, _FEB_1, _MAR_1) == [before, before, holiday_fund.id]

    def test_archived_and_brought_back(self, auth_client, rent, before, holiday_fund):
        """Each comes back on its own."""
        _press(auth_client, rent, "archive")
        _press(auth_client, rent, "unarchive")

        assert _on(rent, _JAN_1, _FEB_1, _MAR_1) == [before, before, holiday_fund.id]

    def test_the_other_way_with_no_day_typed(
        self, auth_client, seed_user, rent, kind, holiday_fund,
    ):
        """Moved again on Dec 10, to Reserve: every unpaid one goes, and no change is waiting."""
        reserve = create_account_of_type(
            seed_user, db.session, "Savings", "Reserve",
            anchor_balance=Decimal("0.00"), observed_on=_NOV_28,
        )
        db.session.commit()

        save_edit(auth_client, rent, **_moved_to(kind, reserve))

        assert _on(rent, _JAN_1, _FEB_1, _MAR_1) == [reserve.id] * 3
        assert rent.ended_accounts == EMPTY_LIST
        assert holiday_fund.id not in {_account_of(row) for row in every_row_of(rent).values()}


class TestMovedWhileArchived:
    """A save cannot see a hidden bill, so each takes its item's account as it comes back."""

    @pytest.fixture(name="on_dec_14", autouse=True)
    def _on_dec_14(self, auth_client, phone):
        """Today is Dec 14: Dec 8's phone is unpaid, in a paycheck that ended Dec 11."""
        assert every_row_of(phone)
        with signed_in_on(auth_client, _DEC_14):
            yield

    def test_an_overdue_one(self, auth_client, seed_user, phone, kind, holiday_fund):
        """Archived, moved to Holiday Fund, brought back: Dec 8's is there with the rest.

        A bill leaves Checking at $1,000.00 on Dec 31 and Holiday Fund at 500 - 80 =
        $420.00.  A transfer leaves Checking for it: 1,000 - 80 = $920.00, and 500 + 80 =
        $580.00.
        """
        _press(auth_client, phone, "archive")
        save_edit(auth_client, phone, **_moved_to(kind, holiday_fund))
        _press(auth_client, phone, "unarchive")

        assert _on(phone, _DEC_8, _JAN_8, _FEB_8) == [holiday_fund.id] * 3
        assert tuple(
            _held(account, date(2025, 12, 31), _DEC_14)
            for account in (seed_user["account"], holiday_fund)
        ) == (
            (Decimal("1000.00"), Decimal("420.00")) if kind == "bill"
            else (Decimal("920.00"), Decimal("580.00"))
        )

    def test_from_a_later_day(self, auth_client, phone, kind, holiday_fund):
        """From Feb 1: Dec 8's and Jan 8's come back where they were, Feb 8's does not."""
        before = _account_of(row_answering(phone, _DEC_8))
        _press(auth_client, phone, "archive")
        save_edit(
            auth_client, phone, **_moved_to(kind, holiday_fund),
            effective_from=_FEB_1.isoformat(),
        )
        _press(auth_client, phone, "unarchive")

        assert _on(phone, _DEC_8, _JAN_8, _FEB_8) == [before, before, holiday_fund.id]

    def test_one_changed_by_hand_stays(self, auth_client, phone, kind, holiday_fund):
        """Dec 8's was typed to $95.00: nothing here asks about it (**ruling#3230**)."""
        row = row_answering(phone, _DEC_8)
        before = _account_of(row)
        _type_over(auth_client, row, "95.00")
        _press(auth_client, phone, "archive")
        save_edit(auth_client, phone, **_moved_to(kind, holiday_fund))
        _press(auth_client, phone, "unarchive")

        assert _on(phone, _DEC_8, _JAN_8) == [before, holiday_fund.id]
        assert price_read_at(row_answering(phone, _DEC_8), _DEC_14) == Decimal("95.00")

    def test_one_deleted_before_the_move(self, auth_client, phone, kind, holiday_fund):
        """It stays deleted; brought back, it is on the account the phone moved to."""
        delete_by_its_popover(auth_client, row_answering(phone, _DEC_8))
        save_edit(auth_client, phone, **_moved_to(kind, holiday_fund))
        _press(auth_client, phone, "archive")
        _press(auth_client, phone, "unarchive")
        assert months_deleted(phone) == [(1, None)]

        month_brought_back(phone, _DEC_8)

        assert _on(phone, _DEC_8, _JAN_8) == [holiday_fund.id] * 2


class TestMovedToACardAfterItsDay:
    """A card counts one from the day it came there (**ruling#2965**), at its own day's price.

    The phone is $80.00 on Dec 8 and $95.00 from Dec 12.  Today is Dec 14 and Dec 8's is
    unpaid (a Decision on step#5218).
    """

    @pytest.fixture(name="risen", autouse=True)
    def _risen(self, auth_client, phone):
        """$95.00 from Dec 12, typed on Dec 10; then today is Dec 14."""
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, amount="95.00", effective_from="2025-12-12")
        with signed_in_on(auth_client, _DEC_14):
            yield

    @staticmethod
    def _reads_as_it_did(phone, card):
        """Dec 8's is on *card* from Dec 14 at $80.00, and Jan 8's is $95.00."""
        late, january = row_answering(phone, _DEC_8), row_answering(phone, _JAN_8)
        assert _on(phone, _DEC_8, _JAN_8) == [card.id] * 2
        assert (late.due_date, january.due_date) == (_DEC_14, _JAN_8)
        assert (price_read_at(late, _DEC_14), price_read_at(january, _DEC_14)) == (
            Decimal("80.00"), Decimal("95.00"),
        )

    def test_it_keeps_its_price(self, auth_client, phone, kind, card):
        """Moved, and saved again; then paid, the card moves by $80.00.

        A bill is $80.00 more owed on it, and a transfer pays it down by $80.00.
        """
        before = _held(card, _DEC_31, _DEC_14)
        save_edit(auth_client, phone, **_moved_to(kind, card))
        self._reads_as_it_did(phone, card)
        save_edit(auth_client, phone, name="Mobile")
        self._reads_as_it_did(phone, card)

        if kind == "transfer":
            says_it_is_not_in(auth_client, row_answering(phone, _DEC_8))
        _pay(auth_client, row_answering(phone, _DEC_8))

        assert _held(card, _DEC_31, _DEC_14) - before == (
            Decimal("-80.00") if kind == "bill" else Decimal("80.00")
        )

    def test_archived_and_brought_back(self, auth_client, phone, kind, card):
        """Moved while it was archived: the same, and the Recurring page opens."""
        _press(auth_client, phone, "archive")
        save_edit(auth_client, phone, **_moved_to(kind, card))
        _press(auth_client, phone, "unarchive")

        self._reads_as_it_did(phone, card)


def test_a_deleted_one_brought_back_after_a_move_to_a_card(auth_client, seed_user, kind, card):
    """$40.00 due Dec 13 was deleted; the item moves to a card Dec 14, and then it comes back.

    It is $42.00 from Dec 14, the day of the move, so Dec 13's is still $40.00.
    """
    dec_13 = date(2025, 12, 13)
    water = recurring_item(seed_user, kind, MONTHLY, dec_13, "40.00")
    with signed_in_on(auth_client, _DEC_14):
        late = row_answering(water, dec_13)
        delete_by_its_popover(auth_client, late)
        save_edit(auth_client, water, **_moved_to(kind, card), amount="42.00")

        month_brought_back(water, dec_13)

        late = row_answering(water, dec_13)
        assert (_account_of(late), late.due_date) == (card.id, _DEC_14)
        assert price_read_at(late, _DEC_14) == Decimal("40.00")


class TestClosingTheAccountItLeft:
    """An unpaid one still there in a paycheck not ended holds the account, as one to come does."""

    @staticmethod
    def _closes(client, account_id, kind):
        """Whether the page closes the account: a transfer's by Archive, a bill's by Delete.

        Archive asks nothing about bills, and Delete archives an account with a history and
        removes one with none.
        """
        act = "archive" if kind == "transfer" else "hard-delete"
        response = client.post(f"/accounts/{account_id}/{act}")
        assert response.status_code == 302
        db.session.expire_all()
        account = db.session.get(Account, account_id)
        return account is None or not account.is_active

    def test_one_carried_forward(self, auth_client, phone, kind, holiday_fund):
        """Dec 8's, carried into Dec 12's paycheck, stays when the item moves from Dec 10.

        Its paycheck of Nov 28 has ended and the one it is in now has not.  Paid, it is that
        account's history.
        """
        before = _account_of(row_answering(phone, _DEC_8))
        ended = db.session.query(PayPeriod).filter_by(start_date=_NOV_28).one()
        with signed_in_on(auth_client, _DEC_14):
            response = auth_client.post(f"/pay-periods/{ended.id}/carry-forward", data={})
            assert response.status_code == 200
            save_edit(
                auth_client, phone, **_moved_to(kind, holiday_fund),
                effective_from=_DEC_10.isoformat(),
            )
            assert _on(phone, _DEC_8, _JAN_8) == [before, holiday_fund.id]

            assert not self._closes(auth_client, before, kind)

            _pay(auth_client, row_answering(phone, _DEC_8))
            assert self._closes(auth_client, before, kind)

    def test_one_overdue_holds_nothing(self, auth_client, phone, kind, holiday_fund):
        """Dec 8's is unpaid in Nov 28's paycheck, which has ended: it is the account's history."""
        before = _account_of(row_answering(phone, _DEC_8))
        with signed_in_on(auth_client, _DEC_14):
            save_edit(
                auth_client, phone, **_moved_to(kind, holiday_fund),
                effective_from=_DEC_10.isoformat(),
            )
            assert _on(phone, _DEC_8, _JAN_8) == [before, holiday_fund.id]

            assert self._closes(auth_client, before, kind)

    def test_one_kept_there_by_hand(self, auth_client, phone, kind, holiday_fund):
        """Jan 8's was typed to $95.00 and kept off Holiday Fund; deleted, it holds nothing."""
        row = row_answering(phone, _JAN_8)
        before = _account_of(row)
        with signed_in_on(auth_client, _DEC_10):
            _type_over(auth_client, row, "95.00")
            _answered(
                auth_client, phone, _where(row, "keep"), **_moved_to(kind, holiday_fund),
            )
            assert _on(phone, _DEC_8, _JAN_8) == [holiday_fund.id, before]

            assert not self._closes(auth_client, before, kind)

            delete_by_its_popover(auth_client, row_answering(phone, _JAN_8))
            assert self._closes(auth_client, before, kind)


class TestOneChangedByHand:
    """The save asks before it moves one, wherever it sits, and never one it leaves alone."""

    @pytest.mark.parametrize("answer", ["use", "keep"])
    def test_an_overdue_one(self, auth_client, phone, kind, holiday_fund, answer):
        """Dec 8's typed to $95.00, moved on Dec 14: asked, and its amount stands either way.

        Kept, the next save asks nothing and leaves it.
        """
        row = row_answering(phone, _DEC_8)
        before = _account_of(row)
        with signed_in_on(auth_client, _DEC_10):
            _type_over(auth_client, row, "95.00")
        with signed_in_on(auth_client, _DEC_14):
            _answered(
                auth_client, phone, _where(row, answer), **_moved_to(kind, holiday_fund),
            )
            save_edit(auth_client, phone, name="Mobile")

            assert _on(phone, _DEC_8, _JAN_8) == [
                holiday_fund.id if answer == "use" else before, holiday_fund.id,
            ]
            assert price_read_at(row_answering(phone, _DEC_8), _DEC_14) == Decimal("95.00")

    def test_one_kept_is_not_asked_by_a_later_change_that_starts_after_it(
        self, auth_client, seed_user, phone, kind, holiday_fund,
    ):
        """Jan 8's was kept off Holiday Fund.  Moved to Reserve from Mar 1, it is not asked.

        The second change gives January no other account, so its answer stands.
        """
        reserve = create_account_of_type(
            seed_user, db.session, "Savings", "Reserve",
            anchor_balance=Decimal("0.00"), observed_on=_NOV_28,
        )
        db.session.commit()
        row = row_answering(phone, _JAN_8)
        before = _account_of(row)
        with signed_in_on(auth_client, _DEC_10):
            _type_over(auth_client, row, "95.00")
            _answered(
                auth_client, phone, _where(row, "keep"), **_moved_to(kind, holiday_fund),
            )

            save_edit(auth_client, phone, **_moved_to(kind, reserve), **_FROM_MAR_1)

        assert _on(phone, _DEC_8, _JAN_8, _FEB_8, _MAR_8) == [
            holiday_fund.id, before, holiday_fund.id, reserve.id,
        ]

    def test_from_a_day_typed_only_one_due_from_it_is_asked(
        self, auth_client, phone, kind, holiday_fund,
    ):
        """From Jan 1: Jan 8's is asked and Dec 8's is not, and the page says which others go."""
        dec, jan = row_answering(phone, _DEC_8), row_answering(phone, _JAN_8)
        with signed_in_on(auth_client, _DEC_10):
            _type_over(auth_client, dec, "95.00")
            _type_over(auth_client, jan, "95.00")

            page = _said(post_edit(
                auth_client, phone, **_moved_to(kind, holiday_fund),
                effective_from="2026-01-01",
            ))

        to = "Checking → Holiday Fund" if kind == "transfer" else "Holiday Fund"
        assert f"<strong>{to}</strong>, effective Jan 01, 2026." in page
        assert f"Those due from Jan 01, 2026 on move to {to} with it." in page
        assert f"conflict_account_{jan.id}" in page
        assert f"conflict_account_{dec.id}" not in page

    @pytest.mark.parametrize("answer", ["use", "keep"])
    def test_one_the_same_save_puts_on_a_later_day(
        self, auth_client, seed_user, kind, holiday_fund, answer,
    ):
        """Rent moves to the 15th and, from Feb 10, to Holiday Fund.

        February's, typed to $1,250.00, is due Feb 15 then: asked, by the day it goes to.
        "Follow the template" beside it takes $1,300.00, and "Keep" holds it where it was,
        through a later save too.
        """
        rent = recurring_item(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
        before = _account_of(row_answering(rent, _DEC_1))
        row = row_answering(rent, _FEB_1)
        with signed_in_on(auth_client, _DEC_10):
            _pay(auth_client, row_answering(rent, _DEC_1))
            _type_over(auth_client, row, "1250.00")

            _answered(
                auth_client, rent, {**_where(row, answer), **_follow(row)},
                amount="1300.00", starts_on="2026-01-15", effective_from="2026-02-10",
                **_moved_to(kind, holiday_fund),
            )
            save_edit(auth_client, rent, name="Rent and parking")

            assert row_answering(rent, _FEB_15).id == row.id
            assert _on(rent, _JAN_15, _FEB_15, _MAR_15) == [
                before, holiday_fund.id if answer == "use" else before, holiday_fund.id,
            ]
            assert price_read_at(row_answering(rent, _FEB_15), _DEC_10) == Decimal("1300.00")


class TestTheTwoSidesOfATransfer:
    """A save changes the side its owner changed, for each day it reaches."""

    @pytest.fixture(name="kind")
    def _kind(self):
        """Only a transfer has two."""
        return "transfer"

    @staticmethod
    def _pairs(definition, *days):
        """The two accounts each of *definition*'s transfers for *days* is between."""
        return [
            (row.from_account_id, row.to_account_id)
            for row in (row_answering(definition, day) for day in days)
        ]

    @pytest.fixture(name="reserve")
    def _reserve(self, seed_user):
        """A second savings account, opened empty on Nov 28."""
        account = create_account_of_type(
            seed_user, db.session, "Savings", "Reserve",
            anchor_balance=Decimal("0.00"), observed_on=_NOV_28,
        )
        db.session.commit()
        return account.id

    def test_each_day_keeps_the_side_not_changed(
        self, auth_client, seed_user, phone, holiday_fund, reserve,
    ):
        """From Holiday Fund since Mar 1, then sent to Reserve with no day typed."""
        checking = seed_user["account"].id
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, from_account_id=str(holiday_fund.id), **_FROM_MAR_1)

            save_edit(auth_client, phone, to_account_id=str(reserve))

        assert self._pairs(phone, _JAN_8, _MAR_8) == [
            (checking, reserve), (holiday_fund.id, reserve),
        ]

    def test_the_question_names_the_two_of_its_own_day(
        self, auth_client, seed_user, phone, holiday_fund, reserve,
    ):
        """Jan 8's was typed to $95.00: it would go Checking to Reserve, and March's is not it.

        From Holiday Fund since Mar 1, then sent to Reserve with no day typed.
        """
        checking = seed_user["account"].id
        row = row_answering(phone, _JAN_8)
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, from_account_id=str(holiday_fund.id), **_FROM_MAR_1)
            _type_over(auth_client, row, "95.00")

            page = _said(post_edit(auth_client, phone, to_account_id=str(reserve)))
            _answered(auth_client, phone, _where(row, "use"), to_account_id=str(reserve))

        assert "Move to Checking → Reserve" in page
        assert "Move to Holiday Fund → Reserve" not in page
        assert self._pairs(phone, _JAN_8, _MAR_8) == [
            (checking, reserve), (holiday_fund.id, reserve),
        ]

    def test_one_account_on_both_sides_until_a_day_is_refused(
        self, auth_client, seed_user, phone, holiday_fund,
    ):
        """From Holiday Fund since Mar 1, sent to Checking: until Feb 28 it leaves Checking.

        From Mar 1 it goes through.
        """
        checking, savings = seed_user["account"].id, phone.newest_to_account_id
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, from_account_id=str(holiday_fund.id), **_FROM_MAR_1)

            page = _said(post_edit(auth_client, phone, to_account_id=str(checking)))
            assert (
                "From and To accounts must be different. This would make them both "
                "Checking for the transfers due until Feb 28, 2026."
            ) in page
            db.session.expire_all()
            assert phone.newest_to_account_id == savings

            save_edit(auth_client, phone, to_account_id=str(checking), **_FROM_MAR_1)

        assert self._pairs(phone, _JAN_8, _MAR_8) == [
            (checking, savings), (holiday_fund.id, checking),
        ]

    def test_the_refusal_says_from_when(self, auth_client, seed_user, phone, holiday_fund):
        """From Holiday Fund in February alone, sent to it: February's would leave it too."""
        checking = seed_user["account"].id
        with signed_in_on(auth_client, _DEC_10):
            save_edit(
                auth_client, phone, from_account_id=str(holiday_fund.id),
                effective_from="2026-02-01",
            )
            save_edit(auth_client, phone, from_account_id=str(checking), **_FROM_MAR_1)

            page = _said(post_edit(auth_client, phone, to_account_id=str(holiday_fund.id)))

        assert (
            "This would make them both Holiday Fund for the transfers due from "
            "Feb 1, 2026 until Feb 28, 2026."
        ) in page


def test_an_overdue_one_a_card_dates_by_the_day_it_came_on_stays(auth_client, seed_user):
    """Dec 13's bill came onto the Visa on Dec 17, and goes to the Amex from Mar 1.

    The Visa opened Dec 15, so a charge of Dec 13 would be in its opening; this one is a charge
    of Dec 17, the day it came on.  The Amex opened Dec 2 and holds no row of December's, so
    asked for that day it would answer Dec 13, and the next save would drop the bill.
    """
    bill_day, opened, came_on = date(2025, 12, 13), date(2025, 12, 15), date(2025, 12, 17)
    phone = recurring_item(seed_user, "bill", MONTHLY, bill_day, "80.00")
    cards = {}
    for name, opened_on in (("Amex", date(2025, 12, 2)), ("Visa", opened)):
        with signed_in_on(auth_client, opened_on):
            card = named_card(seed_user, name)
            # The helper opens every account's books before the calendar.
            restate_account_opening(db.session, card, opened_on)
            db.session.commit()
            cards[name] = card.id
    with signed_in_on(auth_client, came_on):
        save_edit(auth_client, phone, account_id=str(cards["Visa"]))
        save_edit(auth_client, phone, account_id=str(cards["Amex"]), **_FROM_MAR_1)
        save_edit(auth_client, phone, name="Mobile")

        assert _on(phone, bill_day, date(2026, 2, 13), date(2026, 3, 13)) == [
            cards["Visa"], cards["Visa"], cards["Amex"],
        ]
        assert row_answering(phone, bill_day).due_date == came_on
