"""No press takes a payment from the bank line it is matched to: its match is undone first.

**ruling#563**: a match says these records ARE this bank line, so a matched payment is not
undone, recorded at $0.00, moved to another account or deleted while it stands, and since
**ruling#7558** its page draws none of those (``test_a_matched_items_boxes_are_locked``) and
leads to the match instead.  Every door keeps the rule for itself, so a press sent anyway is
refused and nothing is saved: here the buttons and boxes of a page drawn before the match, as
another tab holds it.  Once the match is undone each goes through.

Until step#7253 each of them took the payment and freed its line in one press, its question
naming the line (rulings R-CC80 and R-CC127).

**The figures**: Hotel, $120.00 on Checking, alone on its -$120.00 line or with Parking,
$30.00, on one of -$150.00; and $500.00 from Checking to Savings.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._cards import add_savings
from tests._events import all_events, events_of, matched, matches, unmatched
from tests._explained import lines_explained_on
from tests._ledger_rows import a_transaction
from tests._popup_presses import committed, delete_values, refused
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_of_type, create_settled_transfer
from tests.test_routes._undo_button import undo_button
from tests.test_routes.test_cc5_4a3_captions import (
    _day,
    _form_fields,
    _popover,
    _settle,
    _transfer_popover,
)

#: What every one of these doors answers.
_UNDO_IT_FIRST = (
    "Nothing was saved: this is matched to a line on the bank statement, so it cannot be "
    "removed or moved to another account. To do that, undo the match first."
)
#: What each press takes away, by the box it types in where it is a Save.
_PRESSES = ("undo", "zero", "account", "delete")


def _projected():
    """The status an undone item goes back to."""
    return ref_cache.status_id(StatusEnum.PROJECTED)


def _the_line_of(seed_user, amount, *items, account=None):
    """One bank line of *amount*, on the day after the payday, that is all of *items*."""
    line = a_bank_line(
        seed_user, an_import(seed_user, *([account] if account else [])), amount=amount,
        posted_on=_day(seed_user), description="HOTEL",
    )
    db.session.commit()
    matched(line, *items)
    db.session.commit()
    return line


class TestABill:
    """Hotel, its page open in one tab while another matches it."""

    @staticmethod
    def _bills(seed_user, *what):
        """One-off bills paid from Checking the day after the payday, savings beside it."""
        savings = add_savings(seed_user, observed_on=seed_user["bootstrap_period"].start_date)
        bills = [
            a_transaction(seed_user, name=name, amount=amount, template=False)
            for name, amount in what
        ]
        db.session.commit()
        for bill in bills:
            _settle(seed_user, bill)
        return savings, bills

    @staticmethod
    def _press(client, hotel_id, page, press, savings):
        """Send *press* of *page*: its Undo, its Save of $0.00 or of Savings, or its Delete."""
        if press == "undo":
            return undo_button(page).press(client)
        if press == "delete":
            return client.delete(
                f"/transactions/{hotel_id}", query_string=delete_values(page, hotel_id),
            )
        typed = {
            "zero": {"settled_amount": "0.00"},
            "account": {"tender_account_id": str(savings.id)},
        }[press]
        drawn = _form_fields(page)
        assert typed.keys() <= drawn.keys(), "precondition: the page draws the box"
        return client.patch(f"/transactions/{hotel_id}", data={**drawn, **typed})

    @pytest.mark.parametrize("press", _PRESSES)
    @pytest.mark.parametrize("shared", [False, True], ids=["alone", "with parking"])
    def test_each_press_that_takes_it_away_is_refused(
        self, app, auth_client, seed_user, press, shared,
    ):
        """Hotel is still paid on Checking, and its line is still what it was matched to."""
        with app.app_context():
            savings, bills = self._bills(
                seed_user, ("Hotel", "120.00"), *([("Parking", "30.00")] if shared else []),
            )
            hotel_id = bills[0].id
            page = _popover(auth_client, hotel_id)
            line = _the_line_of(seed_user, "-150.00" if shared else "-120.00", *bills)
            before = all_events(), matches()

            refused(self._press(auth_client, hotel_id, page, press, savings), _UNDO_IT_FIRST)

            assert (all_events(), matches()) == before
            assert db.session.get(Transaction, hotel_id).status.is_settled
            assert lines_explained_on(seed_user["account"].id) == {line.id}

    @pytest.mark.parametrize("press", _PRESSES)
    def test_each_goes_through_once_the_match_is_undone(
        self, app, auth_client, seed_user, press,
    ):
        """What the refusal says to do works, from the page as it is drawn then."""
        with app.app_context():
            savings, (hotel,) = self._bills(seed_user, ("Hotel", "120.00"))
            hotel_id = hotel.id
            _the_line_of(seed_user, "-120.00", hotel)
            (match,) = matches()
            unmatched(match)
            committed()

            response = self._press(
                auth_client, hotel_id, _popover(auth_client, hotel_id), press, savings,
            )

            assert response.status_code == 200
            committed()
            row = db.session.get(Transaction, hotel_id)
            moved = [(one.side.account_id, str(one.amount)) for one in all_events()]
            assert moved == ([(savings.id, "120.00")] if press == "account" else [])
            assert (row is None) == (press == "delete")
            assert (row is not None and row.status_id == _projected()) == (press == "undo")


class TestATransfer:
    """$500.00, its page open in one tab while another matches one side of it."""

    @staticmethod
    def _transfer(seed_user):
        """The transfer, paid on both sides the day after the payday."""
        savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        xfer = create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
            amount=Decimal("500.00"), settled_on=_day(seed_user),
        )
        db.session.commit()
        return savings, xfer

    @pytest.mark.parametrize("press", ["undo", "zero", "delete"])
    @pytest.mark.parametrize("side", ["Checking", "Savings"])
    def test_each_press_that_takes_it_away_is_refused(
        self, app, auth_client, seed_user, side, press,
    ):
        """Either side's match holds both: neither account's record goes without the other.

        No page draws a transfer's Delete; the door is there, and answered an error of its
        own until ``credit_card:CC-5-4a-5``.
        """
        with app.app_context():
            savings, xfer = self._transfer(seed_user)
            page = _transfer_popover(auth_client, xfer.id)
            _the_line_of(
                seed_user, *(("-500.00", xfer) if side == "Checking" else ("500.00", xfer)),
                account=None if side == "Checking" else savings,
            )
            before = all_events(), matches()

            if press == "undo":
                answer = undo_button(page).press(auth_client)
            elif press == "delete":
                answer = auth_client.delete(f"/transfers/instance/{xfer.id}")
            else:
                answer = auth_client.patch(
                    f"/transfers/instance/{xfer.id}",
                    data={**_form_fields(page), "settled_amount": "0.00"},
                )
            refused(answer, _UNDO_IT_FIRST)

            assert (all_events(), matches()) == before
            assert db.session.get(Transfer, xfer.id).status.is_settled

    def test_it_is_undone_once_every_match_of_it_is(self, app, auth_client, seed_user):
        """Matched on both sides, one undo is not enough; after the second its button works."""
        with app.app_context():
            savings, xfer = self._transfer(seed_user)
            stale = undo_button(_transfer_popover(auth_client, xfer.id))
            _the_line_of(seed_user, "-500.00", xfer)
            _the_line_of(seed_user, "500.00", xfer, account=savings)
            unmatched(matches()[0])
            committed()
            refused(stale.press(auth_client), _UNDO_IT_FIRST)
            (last,) = matches()
            unmatched(last)
            committed()

            response = undo_button(_transfer_popover(auth_client, xfer.id)).press(auth_client)

            assert response.status_code == 200
            committed()
            undone = db.session.get(Transfer, xfer.id)
            assert undone.status_id == _projected()
            assert not events_of(undone)
