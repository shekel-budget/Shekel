"""step#6229: a payment that shares its bank line with other items says so.

One bank line can be several payments, and no press takes one of them out (ruling#563,
step#7250): the line would be left claimed by less than it is.  A paid item's page names the
line and how many other items share it, and leads to the match (**ruling#7314**,
**ruling#7558**), whose undo gives each of them back.

What the page says of a line that is one payment alone is ``test_cc5_4a3_captions``'s, and
that every press on one is refused ``test_an_undo_waits_for_its_match``'s.

**The figures**: Checking's -$150.00 line is Hotel, $120.00, and Parking,
$30.00, or Parking, $20.00, and Coffee, $10.00.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._events import events_of, match_on, matched, paid, payment_of, unmatched
from tests._ledger_rows import a_transaction
from tests._popup_presses import committed
from tests._statement_rows import a_bank_line, an_import
from tests.test_routes._undo_button import undo_button, why_not
from tests.test_routes.test_cc5_4a3_captions import (
    _bank_day,
    _day,
    _matched_note,
    _matched_transfer,
    _on,
    _popover,
    _transfer_popover,
)

_TWO = (("Hotel", "120.00"), ("Parking", "30.00"))
_THREE = (("Hotel", "120.00"), ("Parking", "20.00"), ("Coffee", "10.00"))


def _paid(seed_user, bills):
    """*bills*, each paid from Checking."""
    rows = [a_transaction(seed_user, name=name, amount=amount) for name, amount in bills]
    for row in rows:
        paid(row, on=_day(seed_user))
    db.session.commit()
    return rows


def _one_line_for(seed_user, rows):
    """Match *rows* together to Checking's one -$150.00 line; return the line."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-150.00", posted_on=_day(seed_user),
        description="HOTEL AND PARKING",
    )
    db.session.commit()
    matched(line, *(payment_of(row) for row in rows))
    db.session.commit()
    return line


@pytest.mark.parametrize("bills, others", [
    (_TWO, "1 other item"), (_THREE, "2 other items"),
])
def test_a_bills_page_names_the_line_and_how_many_share_it(
    app, auth_client, seed_user, bills, others,
):
    """Over its boxes, and where Undo or Delete is pressed: neither goes ahead."""
    with app.app_context():
        hotel, *_rest = rows = _paid(seed_user, bills)
        line = _one_line_for(seed_user, rows)

        page = _popover(auth_client, hotel.id)

        assert _matched_note(page) == (
            f"Matched to the bank's {_on(line)} $150.00 line, which it shares with {others}. "
            "To change what is locked here, undo the match first."
        )
        assert why_not(page, "Undo") == why_not(page, "Delete it") == (
            f"Your bank's {_bank_day(line)} line is matched to this and {others}. "
            "Undo the match first."
        )
        assert undo_button(page) is None


def test_once_the_match_is_undone_one_is_undone_and_the_other_stays(
    app, auth_client, seed_user,
):
    """Hotel's payment goes, and Parking's stays."""
    with app.app_context():
        hotel, parking = _paid(seed_user, _TWO)
        line = _one_line_for(seed_user, (hotel, parking))
        unmatched(match_on(line.id))
        db.session.commit()

        response = undo_button(_popover(auth_client, hotel.id)).press(auth_client)

        assert response.status_code == 200
        committed()
        assert not events_of(db.session.get(Transaction, hotel.id))
        assert payment_of(db.session.get(Transaction, parking.id)) is not None


@pytest.mark.parametrize("shared_side", ["checking", "savings"])
def test_a_transfers_page_says_it_of_the_side_that_shares(
    app, auth_client, seed_user, shared_side,
):
    """$500.00, one side's line its own and the other's $530.00, a $30.00 item's too."""
    with app.app_context():
        alone = "savings" if shared_side == "checking" else "checking"
        xfer, (own,) = _matched_transfer(seed_user, legs=(alone,))
        xfer = db.session.get(Transfer, xfer.id)
        income = shared_side == "savings"
        account = xfer.to_account if income else xfer.from_account
        other = a_transaction(
            seed_user, name="Gift", amount="30.00", account=account, income=income,
        )
        shared = a_bank_line(
            seed_user, an_import(seed_user, account), amount="530.00" if income else "-530.00",
            posted_on=own.posted_on, description="TRANSFER AND GIFT",
        )
        db.session.commit()
        matched(shared, xfer, paid(other, on=own.posted_on))
        db.session.commit()

        page = _transfer_popover(auth_client, xfer.id)

        checking, savings = xfer.from_account.name, xfer.to_account.name
        named = {
            alone: f"{_on(own)} $500.00 line on {checking if income else savings}",
            shared_side: (
                f"{_on(shared)} $530.00 line on {account.name}, which it shares with 1 other item"
            ),
        }
        assert _matched_note(page) == (
            f"Matched to the bank's {named['checking']}{'' if income else ','} and its "
            f"{named['savings']}. To change the amount, undo both matches first: the one on "
            f"{checking}, the one on {savings}. To change one account's day, undo that "
            "account's match alone."
        )
        assert why_not(page, "Undo") == (
            f"Your bank's two {_bank_day(own)} lines are matched to this. Undo both matches "
            f"first: the one on {checking}, the one on {savings}."
        )
        assert undo_button(page) is None
