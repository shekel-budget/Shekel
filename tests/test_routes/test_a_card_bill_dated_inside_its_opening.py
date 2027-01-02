"""
Shekel Budget App -- a bill on a card can't be dated by its card's opening

Step#4601, its task#7046 and the Decision of 2026-12-25 for it (finding#3037,
finding#5971).  A card counts a bill from its date and opens holding everything dated by
the close of its opening day, so a bill dated by then counted nowhere: the payoff dropped
it, checking read too high, and Paid was refused.  The balance typed already includes such
a bill (**ruling#4879**), so the save is refused and says what to do if it left the bill
out.

* **Refused**: the popover's date box, whatever else the save does to the bill, and a bill
  or a refund added to a card the day the card is opened, by the grid's cell and by the Add
  Transaction form.
* **Saved as before**: the day after the opening; a date before a later balance typed,
  which holds the bill on purpose (**ruling#2926**); an envelope, whose date no card counts
  from; a bill on checking; and an edit that leaves the date alone.

**The money unless a case says otherwise.**  The Visa's books open Jan 1, owing nothing, and
it closes on the 5th; its payoff row repeats on each payday, Jan 2, Jan 16, Jan 30 and Feb 13
the first four.  Checking opens at
$1,000.00.  Today is Jan 22.
"""

import html
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.utils.error_fragments import (
    DESIGNED_FRAGMENT_HEADER,
    RESWAP_HEADER,
    RETARGET_HEADER,
)
from tests._card_payments import checking_and_card, payday_payoff, payment_price
from tests._card_terms import a_visa
from tests._empty import EMPTY_TUPLE
from tests._events import events_of
from tests._held_clock import held_at
from tests._recurring_items import monthly_bill, row_answering
from tests._test_helpers import (
    leftover_answer_for,
    resolved_amount,
    restate_account_opening,
)
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_books_open_inside_a_paycheck import _card_opened
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_routes.test_card_row_with_no_date import (
    _THE_ADD_FORM,
    _THE_CELL,
    _add_bill,
    _ready_to_add,
)

_ZERO = Decimal("0.00")
_DEC_20 = date(2025, 12, 20)
_JAN_1 = date(2026, 1, 1)
_JAN_9 = date(2026, 1, 9)
_JAN_10 = date(2026, 1, 10)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck."""
    with held_at(_JAN_22):
        yield


def _said(response):
    """What *response* shows its reader, its markup's own escapes undone."""
    return html.unescape(response.data.decode())


def _due(row):
    """The day *row* is due, read back from what is stored."""
    db.session.expire_all()
    return db.session.get(Transaction, row.id).due_date


def _form(seed_user, account, period, *, income=False, envelope=False):
    """What Add Transaction posts for a new row of $50.00 on *account* in *period*."""
    kind = TxnTypeEnum.INCOME if income else TxnTypeEnum.EXPENSE
    form = {
        "name": "Added today",
        "estimated_amount": "50.00",
        "account_id": account.id,
        "category_id": seed_user["categories"]["Groceries"].id,
        "pay_period_id": period.id,
        "transaction_type_id": ref_cache.txn_type_id(kind),
        "scenario_id": seed_user["scenario"].id,
    }
    if not income:
        form["leftover_answer_id"] = leftover_answer_for(is_envelope=envelope)
    return form


@pytest.mark.usefixtures("on_jan_22")
class TestTheDateBox:
    """The popover's Save, on a bill the card counts from its date."""

    @pytest.mark.parametrize("typed", [_DEC_20, _JAN_1])
    def test_a_moved_repeating_bill_keeps_its_date(
        self, auth_client, seed_user, seed_periods, typed,
    ):
        """finding#3037: $100.00 a month from Jan 30, moved into Jan 16's paycheck.

        Moved, it is dated today, Jan 22, so Jan 30 pays $100.00 and on Feb 13 checking
        holds 1,000 - 100 = $900.00.  Dated by the opening it was in no payoff: Jan 30
        asked $0.00 and Feb 13 read $1,000.00.
        """
        card = a_visa(seed_user)
        payoff = payday_payoff(seed_user, card)
        row = _move(
            auth_client, row_answering(monthly_bill(seed_user, card, _JAN_30), _JAN_30),
            seed_periods[1],
        )
        assert row.due_date == _JAN_22

        response = _save(auth_client, row, due_date=typed.isoformat())

        assert response.status_code == 400
        assert (
            "Nothing was saved. The balance you typed for Visa for Jan 1, 2026 already "
            "includes anything dated by then. If it left Streaming out, date it "
            "Jan 2, 2026 or later."
        ) in _said(response)
        assert _due(row) == _JAN_22
        assert payment_price(payoff, _JAN_30, _JAN_22) == Decimal("100.00")
        assert checking_and_card(seed_user, card, _JAN_22, _FEB_13)[0] == Decimal("900.00")

    def test_nothing_else_typed_beside_it_is_saved(
        self, auth_client, seed_user, seed_periods,
    ):
        """The words say so: the note and the amount in the same save are not kept."""
        row = _add_bill(auth_client, seed_user, a_visa(seed_user), seed_periods[1])

        response = _save(
            auth_client, row, due_date=_JAN_1.isoformat(), notes="ask them",
            estimated_amount="75.00",
        )

        assert response.status_code == 400
        db.session.expire_all()
        stored = db.session.get(Transaction, row.id)
        assert (stored.due_date, stored.notes) == (_JAN_22, None)
        assert resolved_amount(stored) == Decimal("100.00")

    def test_the_day_after_the_opening_is_saved_and_counts(
        self, auth_client, seed_user, seed_periods,
    ):
        """Opened Jan 9, Jan 10 is the first day it counts: $100.00 owed from then."""
        card = _card_opened(seed_user, _JAN_9)
        row = _add_bill(auth_client, seed_user, card, seed_periods[1])

        response = _save(auth_client, row, due_date=_JAN_10.isoformat())

        assert response.status_code == 200, response.data[:400]
        assert _due(row) == _JAN_10
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_9)[1] == _ZERO
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_10)[1] == Decimal("-100.00")

    def test_a_date_before_a_later_balance_is_saved(
        self, auth_client, seed_user, seed_periods,
    ):
        """ruling#2926: $300.00 typed for Jan 20 holds a bill dated Jan 10 on purpose.

        The card owes $300.00 on Jan 22, and not $400.00.
        """
        card = a_visa(seed_user)
        row = _add_bill(auth_client, seed_user, card, seed_periods[1])
        true_up_card(card, "300.00", _JAN_20)

        response = _save(auth_client, row, due_date=_JAN_10.isoformat())

        assert response.status_code == 200, response.data[:400]
        assert _due(row) == _JAN_10
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_22)[1] == Decimal("-300.00")

    @pytest.mark.parametrize("beside", [
        {"status": StatusEnum.CANCELLED},
        {"status": StatusEnum.DONE, "settled_on": _JAN_22.isoformat()},
    ], ids=["cancelled", "paid"])
    def test_a_save_that_also_finishes_it_is_refused(
        self, auth_client, seed_user, seed_periods, beside,
    ):
        """Finished beside the date, one more press left it unpaid on Dec 20.

        Set back to unpaid, or its payment undone, the $100.00 was counted nowhere: Jan
        30's payoff asked $0.00 for it and checking read $1,000.00.  Refused, it stays the
        bill due Jan 22 that Jan 30 pays, so on Feb 13 checking holds 1,000 - 100 = $900.00.
        """
        card = a_visa(seed_user)
        payoff = payday_payoff(seed_user, card)
        row = _add_bill(auth_client, seed_user, card, seed_periods[1])
        typed = {**beside, "status_id": str(ref_cache.status_id(beside["status"]))}
        del typed["status"]

        response = _save(auth_client, row, due_date=_DEC_20.isoformat(), **typed)

        assert response.status_code == 400
        assert "date it Jan 2, 2026 or later" in _said(response)
        assert _due(row) == _JAN_22
        assert db.session.get(Transaction, row.id).status_id == (
            ref_cache.status_id(StatusEnum.PROJECTED)
        )
        assert events_of(row) == EMPTY_TUPLE
        assert payment_price(payoff, _JAN_30, _JAN_22) == Decimal("100.00")
        assert checking_and_card(seed_user, card, _JAN_22, _FEB_13)[0] == Decimal("900.00")

    def test_an_envelope_takes_any_date(self, auth_client, seed_user, seed_periods):
        """No card counts an envelope's budget from its date, so none is refused."""
        row = _add_bill(
            auth_client, seed_user, a_visa(seed_user), seed_periods[1], envelope=True,
        )

        response = _save(auth_client, row, due_date=_DEC_20.isoformat())

        assert response.status_code == 200, response.data[:400]
        assert _due(row) == _DEC_20

    def test_an_envelope_made_a_bill_the_day_the_card_is_opened_is_refused(
        self, auth_client, seed_user, seed_periods,
    ):
        """Made a bill it comes on the card today, which the opening already includes.

        No date was typed: the save's own is refused all the same, and it stays the
        envelope it was.
        """
        card = _card_opened(seed_user, _JAN_22)
        row = _add_bill(auth_client, seed_user, card, seed_periods[1], envelope=True)

        response = _save(
            auth_client, row, leftover_answer_id=str(leftover_answer_for()),
        )

        assert response.status_code == 400
        assert "date it Jan 23, 2026 or later" in _said(response)
        db.session.expire_all()
        assert db.session.get(Transaction, row.id).tracks_purchases is True

    def test_a_bill_on_checking_takes_any_date(
        self, auth_client, seed_user, seed_periods,
    ):
        """Unpaid and dated before checking's opening it is overdue: still to be paid."""
        row = _add_bill(auth_client, seed_user, seed_user["account"], seed_periods[1])

        response = _save(auth_client, row, due_date=_DEC_20.isoformat())

        assert response.status_code == 200, response.data[:400]
        assert _due(row) == _DEC_20


@pytest.mark.usefixtures("on_jan_22")
class TestABillTheOpeningPassedOver:
    """A row an opening typed later left behind can still be put right."""

    @pytest.fixture(name="left_behind")
    def _left_behind(self, auth_client, seed_user, seed_periods):
        """A bill dated Jan 10 on a card whose opening then moved to Jan 20."""
        card = a_visa(seed_user)
        row = _add_bill(auth_client, seed_user, card, seed_periods[1])
        assert _save(auth_client, row, due_date=_JAN_10.isoformat()).status_code == 200
        restate_account_opening(db.session, card, _JAN_20)
        db.session.commit()
        return row

    def test_its_notes_are_saved(self, auth_client, left_behind):
        """The save changes no date, so it is not asked about one."""
        response = _save(auth_client, left_behind, notes="paid by phone")

        assert response.status_code == 200, response.data[:400]
        db.session.refresh(left_behind)
        assert left_behind.notes == "paid by phone"

    def test_it_is_cancelled(self, auth_client, left_behind):
        """A cancelled bill counts nowhere, on any day."""
        cancelled = ref_cache.status_id(StatusEnum.CANCELLED)

        response = _save(auth_client, left_behind, status_id=str(cancelled))

        assert response.status_code == 200, response.data[:400]
        db.session.refresh(left_behind)
        assert left_behind.status_id == cancelled

    def test_cancelled_it_is_set_back(self, auth_client, left_behind):
        """Its date is the one it had, so setting it back asks nothing of it."""
        for status in (StatusEnum.CANCELLED, StatusEnum.PROJECTED):
            response = _save(
                auth_client, left_behind, status_id=str(ref_cache.status_id(status)),
            )
            assert response.status_code == 200, response.data[:400]

        assert _due(left_behind) == _JAN_10

    def test_another_day_inside_the_opening_is_refused(self, auth_client, left_behind):
        """Jan 12 is no better than Jan 10, and the first day that is, is Jan 21."""
        response = _save(auth_client, left_behind, due_date="2026-01-12")

        assert response.status_code == 400
        assert "date it Jan 21, 2026 or later" in _said(response)
        assert _due(left_behind) == _JAN_10

    def test_the_day_after_the_opening_is_saved(self, auth_client, left_behind):
        """Dated Jan 21 it counts on the card again."""
        response = _save(auth_client, left_behind, due_date=_JAN_21.isoformat())

        assert response.status_code == 200, response.data[:400]
        assert _due(left_behind) == _JAN_21


@pytest.mark.usefixtures("on_jan_22")
@pytest.mark.parametrize("door", [_THE_CELL, _THE_ADD_FORM])
class TestAddedTheDayTheCardIsOpened:
    """finding#5971: neither form offers a date, and today is the opening's own day."""

    @pytest.mark.parametrize("income", [False, True])
    def test_it_is_refused_in_words_the_page_shows(
        self, auth_client, seed_user, seed_periods, door, income,
    ):
        """A bill and a refund alike: nothing is made, and the message says when to add it.

        It lands among the page's own messages and swaps nothing else, so the form keeps
        what was typed.  A bare 400 reached the browser and was never drawn.
        """
        card = _card_opened(seed_user, _JAN_22)
        add = _ready_to_add(
            auth_client, door, _form(seed_user, card, seed_periods[1], income=income),
        )
        definitions = db.session.query(TransactionTemplate).count()

        response = add()

        assert response.status_code == 400
        assert (
            "Nothing was saved. The balance you typed for Visa for Jan 22, 2026 already "
            "includes anything dated by then. If it left Added today out, add it "
            "tomorrow."
        ) in _said(response)
        assert "data-toast-auto-show" in _said(response)
        assert response.headers[DESIGNED_FRAGMENT_HEADER] == "1"
        assert response.headers[RETARGET_HEADER] == "#anchor-ack-mount"
        assert response.headers[RESWAP_HEADER] == "beforeend"
        assert 'id="anchor-ack-mount"' in auth_client.get("/grid").data.decode()
        assert db.session.query(Transaction).filter_by(name="Added today").count() == 0
        assert db.session.query(TransactionTemplate).count() == definitions

    def test_the_message_is_shown_once(self, auth_client, seed_user, seed_periods, door):
        """The next page he opens does not say it again."""
        card = _card_opened(seed_user, _JAN_22)
        assert _ready_to_add(
            auth_client, door, _form(seed_user, card, seed_periods[1]),
        )().status_code == 400

        assert "Nothing was saved" not in _said(auth_client.get("/grid"))

    def test_the_day_after_it_is_saved_and_counts(
        self, auth_client, seed_user, seed_periods, door,
    ):
        """Opened Jan 21 and added Jan 22: due Jan 22, and the card owes $50.00."""
        card = _card_opened(seed_user, _JAN_21)

        response = _ready_to_add(
            auth_client, door, _form(seed_user, card, seed_periods[1]),
        )()

        assert response.status_code == 201, response.data[:400]
        row = db.session.query(Transaction).filter_by(name="Added today").one()
        assert row.due_date == _JAN_22
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_22)[1] == Decimal("-50.00")

    def test_for_a_paycheck_to_come_it_is_saved(
        self, auth_client, seed_user, seed_periods, door,
    ):
        """Added to Jan 30's paycheck it is due that payday, which no opening holds."""
        card = _card_opened(seed_user, _JAN_22)

        response = _ready_to_add(
            auth_client, door, _form(seed_user, card, seed_periods[2]),
        )()

        assert response.status_code == 201, response.data[:400]
        row = db.session.query(Transaction).filter_by(name="Added today").one()
        assert row.due_date == _JAN_30

    def test_an_envelope_is_saved(
        self, auth_client, seed_user, seed_periods, door,
    ):
        """A budget still to spend counts from tomorrow, whatever its row's date."""
        card = _card_opened(seed_user, _JAN_22)

        response = _ready_to_add(
            auth_client, door, _form(seed_user, card, seed_periods[1], envelope=True),
        )()

        assert response.status_code == 201, response.data[:400]
