"""
Shekel Budget App -- an opening balance holds what the bank had taken by the end of its day
(step#1253)

A bill due on a day the bank is closed is taken on another, and an account's opening balance
holds it from that day, not from the day it is due.  Each case has $100.00 a month due the 18th,
and January's falls on a Sunday before a holiday: going the business day before, its money moves
on Friday, Jan 16, and going the business day after, on Tuesday, Jan 20.  February's is on an
open day.

**Paid each Monday from Dec 29, 2025**, nine paychecks saved.  **Today is Wednesday, Jan 7**,
unless a case says otherwise.
"""

import html
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_unarchive import rows_held_where_they_sit
from app.services.opening_service import (
    BooksOpening,
    OpeningRestatementOutcome,
    apply_opening_restatement,
)
from app.services.pay_calendar import calendar_for
from app.services.planned_rows_books import reject_revert_below_the_books
from app.services.status_seam import apply_status_change
from app.utils.books_boundary import BooksDay, HeldByBooks
from tests._cards import add_card
from tests._definition_edits import as_flashed, post_edit, save_edit
from tests._held_clock import signed_in_on
from tests._planned_rows import account_opened_early
from tests._recurring_items import (
    every_row_of,
    monthly_bill,
    monthly_transfer,
    row_answering,
)
from tests._test_helpers import (
    LoanSpec,
    create_account_via_service,
    create_loan_account,
    rebuild_calendar,
)
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_revert_below_the_books import _projected
from tests.test_routes.test_an_archived_item_brought_back import _press
from tests.test_routes.test_an_orphan_is_judged_by_its_own_day import _open_books_directly
from tests.test_routes.test_card_repeating_row_moved import _move

_ONE_DAY = timedelta(days=1)
_JAN_7 = date(2026, 1, 7)
_JAN_15, _JAN_16, _JAN_17, _JAN_18, _JAN_19, _JAN_20, _JAN_21 = (
    date(2026, 1, day) for day in range(15, 22)
)
_JAN_26 = date(2026, 1, 26)
_FEB_18 = date(2026, 2, 18)
_FEB_21 = date(2026, 2, 21)

#: ``(whether it goes the business day before, the opening day, the days then planned)``: the day
#: January's money moves, and the day before that.
_BY_THE_MONEYS_DAY = [
    (True, _JAN_16, [_FEB_18]), (True, _JAN_15, [_JAN_18, _FEB_18]),
    (False, _JAN_20, [_FEB_18]), (False, _JAN_19, [_JAN_18, _FEB_18]),
]

#: The same for a loan, by the day it began.  A payment due by that day is none of its
#: installments, whenever the bank takes it, so going after it is January's due day that counts.
_BY_BOTH_ITS_DAYS = [
    (True, _JAN_16, [_FEB_18]), (True, _JAN_15, [_JAN_18, _FEB_18]),
    (False, _JAN_19, [_FEB_18]), (False, _JAN_18, [_FEB_18]),
    (False, _JAN_17, [_JAN_18, _FEB_18]),
]

#: How a refusal says January's day, going before.
_BOTH_DAYS = "due 2026-01-18 (its money moves 2026-01-16)"


@pytest.fixture(name="paychecks", autouse=True)
def _paychecks(auth_client, seed_user):
    """Today is Jan 7 and the owner is signed in: ``{payday: its saved paycheck}`` of the nine."""
    with signed_in_on(auth_client, _JAN_7):
        nine = rebuild_calendar(seed_user["user"].id, date(2025, 12, 29), 9, 7)
        db.session.commit()
        yield {one.start_date: one for one in nine}


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which kind of item, and which engine's rows, the case is over."""
    return request.param


def _item(seed_user, kind, account, before):
    """The $100.00 a month due the 18th: a *kind* on *account*, or into it."""
    make = monthly_bill if kind == "bill" else monthly_transfer
    return make(seed_user, account, _JAN_18, price="100.00", before=before)


def _due(item):
    """The days *item*'s live rows are due, in order."""
    return sorted(row.due_date for row in every_row_of(item).values() if not row.is_deleted)


class TestANewOnesFirstDate:
    """Its schedule plans no bill the opening balance holds already, and every one it does not."""

    @pytest.mark.parametrize("before, opened_on, planned", _BY_THE_MONEYS_DAY)
    def test_is_planned_where_its_money_moves_after_the_opening(
        self, seed_user, kind, before, opened_on, planned,
    ):
        """Opened the day its money moves it is held.  Opened the day before that, it is owed."""
        account = account_opened_early(seed_user)
        _open_books_directly(account, opened_on)

        assert _due(_item(seed_user, kind, account, before)) == planned

    @pytest.mark.parametrize("before, began, planned", _BY_BOTH_ITS_DAYS)
    def test_a_loans_payment_is_due_and_taken_after_the_loan_began(
        self, seed_user, before, began, planned,
    ):
        """The money is in what the loan began owing, or the payment is due before there is one."""
        loan = create_loan_account(
            seed_user, db.session, LoanSpec(origination_date=began, payment_day=18),
        )

        assert _due(_item(seed_user, "transfer", loan, before)) == planned

    @pytest.mark.parametrize("before, opened_on, planned", _BY_THE_MONEYS_DAY)
    def test_a_loan_not_set_up_goes_by_its_opening_balance(
        self, seed_user, before, opened_on, planned,
    ):
        """It has no installments yet, so it is asked what every other account is."""
        loan = create_account_via_service(
            seed_user, db.session, "Auto Loan", "Not set up",
            anchor_balance=Decimal("0"), observed_on=_JAN_7,
        )
        _open_books_directly(loan, opened_on)

        assert _due(_item(seed_user, "transfer", loan, before)) == planned

    @pytest.mark.parametrize("before", [True, False])
    @pytest.mark.parametrize("opened_on, planned", [
        (_JAN_18, [_FEB_18]), (_JAN_17, [_JAN_18, _FEB_18]),
    ])
    def test_on_a_card_it_goes_by_its_due_day(
        self, seed_user, kind, before, opened_on, planned,
    ):
        """No closed bank moves it, whichever way its item goes."""
        card = add_card(seed_user)
        _open_books_directly(card, opened_on)

        assert _due(_item(seed_user, kind, card, before)) == planned


@pytest.mark.parametrize("before, moves_on", [(True, _JAN_16), (False, _JAN_20)])
def test_an_account_may_open_up_to_the_day_before_its_money_moves(
    auth_client, seed_user, kind, before, moves_on,
):
    """On Jan 21, with January's still unpaid.

    The page offers that day as the last, and the next is refused with both of its days.
    """
    account = account_opened_early(seed_user)
    item = _item(seed_user, kind, account, before)

    def _open_on(day):
        return apply_opening_restatement(
            account=account, opening=BooksOpening(day, Decimal("0.00"), rewards=None),
        )

    with signed_in_on(auth_client, _JAN_21):
        page = auth_client.get(f"/accounts/{account.id}/edit").data.decode()
        assert f'max="{moves_on - _ONE_DAY}"' in page

        with pytest.raises(ValidationError) as refused:
            _open_on(moves_on)
        assert (
            f'"{item.name}" is still projected and due 2026-01-18 (its money moves {moves_on}).'
        ) in str(refused.value)

        assert _open_on(moves_on - _ONE_DAY) is OpeningRestatementOutcome.RESTATED


class TestItsItemIsEdited:
    """The save is asked of the day the money moves once it is made."""

    @pytest.mark.parametrize("today", [_JAN_7, _JAN_26])
    def test_it_cannot_be_said_to_leave_on_a_day_the_opening_holds(
        self, auth_client, seed_user, kind, today,
    ):
        """Opened Jan 19, it leaves on the 20th.  Leaving on the 16th it would count twice.

        Before that day, and once the paycheck it was in has ended, when no save rewrites it.
        """
        account = account_opened_early(seed_user)
        _open_books_directly(account, _JAN_19)
        item = _item(seed_user, kind, account, before=False)

        with signed_in_on(auth_client, today):
            page = post_edit(auth_client, item, business_day_before="true").data

        assert as_flashed(
            f'This change cannot be saved: "{item.name}" is still projected and {_BOTH_DAYS}, '
            "and Planned-rows account's books open 2026-01-19.  An opening is the balance at "
            "the END of its day, so that unpaid item would sit inside it"
        ).replace(b'"', b"&#34;") in page
        db.session.expire_all()
        assert (item.business_day_before, _due(item)) == (False, [_JAN_18, _FEB_18])

    def test_it_can_be_said_to_leave_on_a_day_after_it(self, auth_client, seed_user, kind):
        """Opened Jan 15, it can leave on either day."""
        account = account_opened_early(seed_user)
        _open_books_directly(account, _JAN_15)
        item = _item(seed_user, kind, account, before=False)

        for says in ("true", "false"):
            save_edit(auth_client, item, business_day_before=says)
            assert _due(item) == [_JAN_18, _FEB_18]

    def test_another_change_of_one_due_by_the_opening_and_taken_after_it_is_saved(
        self, auth_client, seed_user, kind,
    ):
        """Opened Jan 19, and leaving on the 20th: a new name is no reason to refuse it."""
        account = account_opened_early(seed_user)
        _open_books_directly(account, _JAN_19)
        item = _item(seed_user, kind, account, before=False)

        save_edit(auth_client, item, name="Renamed")

        assert (item.name, _due(item)) == ("Renamed", [_JAN_18, _FEB_18])

    def test_it_goes_by_the_account_the_save_puts_it_on(self, auth_client, seed_user):
        """A bill going before, between checking and a card, whose opening is Jan 17.

        On the card it is charged on Jan 18, after that opening.  Back on an account that
        opened the same day, the bank took it on the 16th.
        """
        bill = _item(seed_user, "bill", account_opened_early(seed_user), before=True)
        card, checking = add_card(seed_user), account_opened_early(seed_user, name="Other")
        for account in (card, checking):
            _open_books_directly(account, _JAN_17)
        db.session.commit()

        save_edit(auth_client, bill, account_id=str(card.id))
        assert row_answering(bill, _JAN_18).account_id == card.id

        page = post_edit(auth_client, bill, account_id=str(checking.id)).data.decode()
        assert (
            f"is still projected and {_BOTH_DAYS}, and Other&#39;s books open 2026-01-17.  "
            "Its schedule would stop producing that unpaid item"
        ) in page
        db.session.expire_all()
        assert row_answering(bill, _JAN_18).account_id == card.id

    def test_a_date_typed_for_it_is_refused_for_the_day_its_money_moves(
        self, auth_client, seed_user, kind,
    ):
        """On Friday, Jan 16, the day it opens: "Jan 18" typed for one going before.

        The list and the save say so alike, and nothing moves.
        """
        item = self._due_on_jan_21(auth_client, seed_user, kind, before=True)
        refusal = (
            "This can't be due Jan 18, 2026. Its money moves Jan 16, 2026, a day already "
            "counted in an opening balance: Planned-rows account's books open Jan 16, 2026. "
            "Choose a later date."
        )

        with signed_in_on(auth_client, _JAN_16):
            assert listed_by(auth_client, item, starts_on="2026-01-18").refusal == refusal
            page = post_edit(auth_client, item, starts_on="2026-01-18").data.decode()

        assert refusal in html.unescape(page)
        db.session.expire_all()
        assert _due(item) == [_JAN_21, _FEB_21]

    def test_the_same_date_is_taken_where_its_money_moves_later(
        self, auth_client, seed_user, kind,
    ):
        """Going after, the bank takes it on Jan 20, and the opening does not hold it."""
        item = self._due_on_jan_21(auth_client, seed_user, kind, before=False)

        with signed_in_on(auth_client, _JAN_16):
            save_edit(auth_client, item, starts_on="2026-01-18")

        assert _due(item) == [_JAN_18, _FEB_18]

    @staticmethod
    def _due_on_jan_21(auth_client, seed_user, kind, *, before):
        """The $100.00 a month due the 21st, on an account opened Jan 16."""
        account = account_opened_early(seed_user)
        _open_books_directly(account, _JAN_16)
        item = _item(seed_user, kind, account, before)
        save_edit(auth_client, item, starts_on="2026-01-21")
        assert _due(item) == [_JAN_21, _FEB_21]
        return item


class TestItIsBroughtBackFromTheArchive:
    """Its hidden rows are judged as its planned ones are."""

    @pytest.mark.parametrize("opened_on, words", [
        (_JAN_16, f"1 item {_BOTH_DAYS} stays deleted: it falls inside"),
        (_FEB_18, (
            "2 items due 2026-01-18 to 2026-02-18 (their money moves 2026-01-16 to 2026-02-18) "
            "stay deleted: they fall inside"
        )),
    ])
    def test_one_the_opening_holds_stays_deleted_and_the_page_says_both_days(
        self, auth_client, seed_user, kind, opened_on, words,
    ):
        """January's left on Jan 16, and with an opening on Feb 18 February's is held too."""
        account = account_opened_early(seed_user)
        item = _item(seed_user, kind, account, before=True)
        _press(auth_client, item, "archive")
        _open_books_directly(account, opened_on)
        db.session.commit()

        page = _press(auth_client, item, "unarchive")

        assert (
            f"{words} Planned-rows account&#39;s books, which open {opened_on}."
        ) in page
        assert _due(item) == [day for day in (_JAN_18, _FEB_18) if day > opened_on + _ONE_DAY * 2]

    def test_one_the_bank_takes_after_the_opening_comes_back(self, auth_client, seed_user, kind):
        """Opened Jan 19, with January's to leave on the 20th."""
        account = account_opened_early(seed_user)
        item = _item(seed_user, kind, account, before=False)
        _press(auth_client, item, "archive")
        _open_books_directly(account, _JAN_19)
        db.session.commit()

        assert "deleted:" not in _press(auth_client, item, "unarchive")
        assert _due(item) == [_JAN_18, _FEB_18]

    @pytest.mark.parametrize("before", [True, False])
    def test_what_came_due_meanwhile_goes_by_its_due_day(
        self, auth_client, seed_user, kind, before,
    ):
        """Archived Saturday, Jan 17 and back on Monday: what was due on the 18th is not owed.

        Ruling#5206's words and the page's, whichever day the bank would take it.
        """
        item = _item(seed_user, kind, account_opened_early(seed_user), before=before)
        with signed_in_on(auth_client, _JAN_17):
            _press(auth_client, item, "archive")
        with signed_in_on(auth_client, _JAN_19):
            _press(auth_client, item, "unarchive")

        assert _due(item) == [_FEB_18]


def test_one_cancelled_is_not_planned_again_once_the_opening_holds_it(seed_user, kind):
    """Going before, its money moved on Jan 16, the day the account opens."""
    account = account_opened_early(seed_user)
    item = _item(seed_user, kind, account, before=True)
    january = row_answering(item, _JAN_18)
    apply_status_change(january, ref_cache.status_id(StatusEnum.CANCELLED))
    _open_books_directly(account, _JAN_16)

    with pytest.raises(ValidationError) as refused:
        reject_revert_below_the_books(january, _projected())

    assert str(refused.value) == (
        f'"{item.name}" is {_BOTH_DAYS}, on or before Planned-rows account\'s books, which open '
        "2026-01-16, so it cannot be planned as unpaid."
    )


def test_one_carried_to_a_later_paycheck_is_still_found(auth_client, seed_user, paychecks, kind):
    """In Jan 26's by hand, due after the opening and in a paycheck after it: it left on the 16th.

    Nothing the row stores is on or before that day, so a search by those alone would miss it.
    """
    account = account_opened_early(seed_user)
    item = _item(seed_user, kind, account, before=True)
    january = _move(auth_client, row_answering(item, _JAN_18), paychecks[_JAN_26])
    _open_books_directly(account, _JAN_16)

    criterion = (
        Transfer.transfer_template_id if isinstance(item, TransferTemplate)
        else type(january).template_id
    ) == item.id

    held = rows_held_where_they_sit(item, (criterion,), calendar_for(item.user_id), {})

    assert held == {january.id: (
        HeldByBooks(
            BooksDay(_JAN_16, ends_a_paycheck=False, due_on=_JAN_18), opened_on=_JAN_16,
        ),
        january,
    )}
