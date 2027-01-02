"""
Shekel Budget App -- an item saved with no due date holds none, and keeps none

Plan step **balance step#6536**.  A one-time item its owner gave no date was saved with
its paycheck's first day, as if they had given it.  It holds none now, and is due on the
first day of the paycheck it is in, or, on a card, the day it was added once that paycheck
has begun (**ruling#2965**).  A day given is stored as given, a payday included.  Both are
walked here through the doors a browser posts to: an add, an edit that leaves the date box
alone, and a move by the card or by Carry Forward.

**The clock and the calendar** are ``test_card_row_with_no_date``'s: paydays on Jan 2, Jan
16, Jan 30 and Feb 13, and a case's clock is its fixture's, asked for ahead of
``auth_client``.  The moves of a dated row, and every money example of the card rule, are
``test_card_row_moved.py``.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from tests._card_payments import checking_and_card, payday_payoff
from tests._card_terms import a_visa
from tests._definition_edits import save_edit
from tests._held_clock import held_at
from tests._seed_owner_fixtures import log_in_seed_user
from tests._test_helpers import create_account_of_type, leftover_answer_for
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_row_moved import (
    _carry,
    _move,
    _save_row,
    _save_transfer,
)
from tests.test_routes.test_card_row_with_no_date import (
    _add_bill,
    _add_extra_payment,
    _THE_ADD_FORM,
    _THE_CELL,
)

_ZERO = Decimal("0.00")
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_JAN_24 = date(2026, 1, 24)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_1 = date(2026, 2, 1)
_FEB_13 = date(2026, 2, 13)


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck."""
    with held_at(_JAN_22):
        yield


@pytest.fixture(name="on_feb_1")
def _on_feb_1():
    """Today is Feb 1, inside Jan 30's paycheck, which is what Carry Forward carries to."""
    with held_at(_FEB_1):
        yield


def _savings(seed_user):
    """The owner's savings account, empty since the first payday."""
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Rainy Day",
        anchor_balance=_ZERO, observed_on=date(2026, 1, 2),
    )
    db.session.commit()
    return savings


def _held(row):
    """The day *row* was given and the day it is due, read back.

    A transfer stores the day given once more, as the one it answers.  A bill stores it
    once, and answers no day, since no schedule wrote it (task#8006).
    """
    db.session.refresh(row)
    is_transfer = hasattr(row, "from_account_id")
    assert row.occurs_on == (row.stated_due_date if is_transfer else None)
    return row.stated_due_date, row.due_date


def _saves_a_note(saving, client, row):
    """Save a note on *row* by its card, the date box posting the day it was drawn with."""
    response = saving(client, row, notes="Ask about the refund")
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(row)
    assert row.notes == "Ask about the refund"


class TestAnItemOnChecking:
    """A bill on checking, added in Jan 16's paycheck on Jan 22."""

    @pytest.mark.usefixtures("on_jan_22")
    @pytest.mark.parametrize("door", [_THE_CELL, _THE_ADD_FORM])
    def test_given_no_date_it_holds_none_through_an_edit_and_a_move(
        self, auth_client, seed_user, seed_periods, door,
    ):
        """Due Jan 16, the same after a note is saved, and Jan 30 once moved there."""
        row = _add_bill(
            auth_client, seed_user, seed_user["account"], seed_periods[1], door=door,
        )
        assert _held(row) == (None, _JAN_16)

        _saves_a_note(_save_row, auth_client, row)
        assert _held(row) == (None, _JAN_16)

        _move(auth_client, row, seed_periods[2])
        assert _held(row) == (None, _JAN_30)

    @pytest.mark.usefixtures("on_jan_22")
    def test_given_its_payday_it_holds_it_through_an_edit_and_a_move(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 16 typed as it was added, and still Jan 16 in Jan 30's paycheck."""
        row = _add_bill(
            auth_client, seed_user, seed_user["account"], seed_periods[1],
            door=_THE_ADD_FORM, typed=_JAN_16,
        )
        assert _held(row) == (_JAN_16, _JAN_16)

        _saves_a_note(_save_row, auth_client, row)
        assert _held(row) == (_JAN_16, _JAN_16)

        _move(auth_client, row, seed_periods[2])
        assert _held(row) == (_JAN_16, _JAN_16)

    @pytest.mark.usefixtures("on_feb_1")
    def test_carried_forward_each_reads_as_it_did(
        self, auth_client, seed_user, seed_periods,
    ):
        """Carry Forward writes in SQL what the card writes in Python."""
        account = seed_user["account"]
        given = _add_bill(
            auth_client, seed_user, account, seed_periods[1],
            door=_THE_ADD_FORM, typed=_JAN_16,
        )
        given.name = given.template.name = "Given its payday"
        db.session.commit()
        none = _add_bill(auth_client, seed_user, account, seed_periods[1])

        response = _carry(auth_client, seed_periods[1])

        assert response.status_code == 200, response.data[:400]
        assert _held(given) == (_JAN_16, _JAN_16)
        assert _held(none) == (None, _JAN_30)
        assert given.pay_period_id == none.pay_period_id == seed_periods[2].id

    @pytest.mark.usefixtures("on_jan_22")
    def test_paid_from_its_card_it_still_holds_none(
        self, auth_client, seed_user, seed_periods,
    ):
        """Paid posts the date box too, and says nothing about when it was due."""
        row = _add_bill(auth_client, seed_user, seed_user["account"], seed_periods[1])

        response = _save_row(
            auth_client, row, status_id=str(ref_cache.status_id(StatusEnum.DONE)),
        )

        assert response.status_code == 200, response.data[:400]
        db.session.refresh(row)
        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert _held(row) == (None, _JAN_16)


class TestABillOnTheCard:
    """A card counts a bill from the day it is due, so that day has to stay with it."""

    @pytest.mark.usefixtures("on_feb_1")
    @pytest.mark.parametrize("carried", [True, False])
    def test_one_whose_day_has_passed_counts_once_after_a_move(
        self, auth_client, seed_user, seed_periods, carried,
    ):
        """$100 added on Jan 10 to Jan 16's paycheck, $100 trued up Jan 20, moved Feb 1.

        Due Jan 16, which has passed, so the true-up holds it.  Moved with its paycheck
        alone it would be due Jan 30, on top of the true-up: the card $200.00 and checking
        1,000 - 200 = $800.00.  The move writes Jan 16 as its day, so it counts once: Jan
        30 pays the $100.00 owed and checking holds 1,000 - 100 = $900.00 on Feb 13.
        """
        card = a_visa(seed_user)
        payday_payoff(seed_user, card)
        row = _add_bill(auth_client, seed_user, card, seed_periods[1])
        row.on_card_from = _JAN_10
        db.session.commit()
        assert _held(row) == (None, _JAN_16)
        true_up_card(card, "100.00", _JAN_20)

        if carried:
            response = _carry(auth_client, seed_periods[1])
            assert response.status_code == 200, response.data[:400]
        else:
            _move(auth_client, row, seed_periods[2])

        assert _held(row) == (_JAN_16, _JAN_16)
        assert row.pay_period_id == seed_periods[2].id
        assert checking_and_card(seed_user, card, _FEB_1, _FEB_13) == (Decimal("900.00"), _ZERO)

    @pytest.mark.usefixtures("on_jan_22")
    def test_made_an_envelope_and_a_bill_again_it_is_due_the_day_it_became_one(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Added on Jan 22, an envelope on Jan 24, a bill again on Jan 27: never a day given.

        The envelope goes on showing Jan 22, the day it was added.  No card counts an
        envelope from its date, so the bill comes onto the card on Jan 27, and is due then
        (**ruling#2965**).
        """
        row = _add_bill(auth_client, seed_user, a_visa(seed_user), seed_periods[1])
        assert _held(row) == (None, _JAN_22)

        for day, is_envelope, due in (
            (_JAN_24, True, _JAN_22), (_JAN_27, False, _JAN_27),
        ):
            with held_at(day):
                response = _save_row(
                    log_in_seed_user(app.test_client()), row,
                    leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
                )
            assert response.status_code == 200, response.data[:400]
            db.session.refresh(row)
            assert row.tracks_purchases is is_envelope
            assert _held(row) == (None, due)


class TestATransfer:
    """A one-time transfer, to savings or to the card, follows the same rule."""

    @pytest.mark.usefixtures("on_jan_22")
    def test_given_no_date_it_holds_none_through_an_edit_and_a_move(
        self, auth_client, seed_user, seed_periods,
    ):
        """To savings: due Jan 16, the same after a note, and Jan 30 once moved there."""
        xfer = _add_extra_payment(
            auth_client, seed_user, _savings(seed_user), seed_periods[1],
        )
        assert _held(xfer) == (None, _JAN_16)

        _saves_a_note(_save_transfer, auth_client, xfer)
        assert _held(xfer) == (None, _JAN_16)

        _move(auth_client, xfer, seed_periods[2])
        assert _held(xfer) == (None, _JAN_30)

    @pytest.mark.usefixtures("on_jan_22")
    def test_renamed_on_its_items_form_it_still_holds_none(
        self, auth_client, seed_user, seed_periods,
    ):
        """That form's save dates each row of the item again, and gives this one no day.

        To savings: due Jan 16, the same once renamed, and Jan 30 once moved there.
        """
        xfer = _add_extra_payment(
            auth_client, seed_user, _savings(seed_user), seed_periods[1],
        )

        save_edit(auth_client, xfer.template, name="For the roof")
        assert xfer.template.name == "For the roof"
        assert _held(xfer) == (None, _JAN_16)

        _move(auth_client, xfer, seed_periods[2])
        assert _held(xfer) == (None, _JAN_30)

    @pytest.mark.usefixtures("on_jan_22")
    def test_to_the_card_it_is_due_the_day_it_was_added_and_holds_none(
        self, auth_client, seed_user, seed_periods,
    ):
        """Due Jan 22 in the paycheck that has begun, a note saved or not."""
        xfer = _add_extra_payment(
            auth_client, seed_user, a_visa(seed_user), seed_periods[1],
        )
        assert _held(xfer) == (None, _JAN_22)

        _saves_a_note(_save_transfer, auth_client, xfer)

        assert _held(xfer) == (None, _JAN_22)
