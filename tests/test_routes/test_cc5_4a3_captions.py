"""What a paid item's window says of the bank line it is matched to.

**ruling#7558** (2A): while a bank line is matched to a payment, its window says so, names the
line, says what waits for the match to be undone, and leads there: over the boxes behind Edit,
and where Undo or "Delete it" is pressed (**ruling#7757**).  A bill has one payment on
one account; a transfer has one on each of its accounts, each matched on that account's own
statement or not at all, and either's line gives the one amount.

Which boxes are turned off, and which acts are held back, is
``test_a_matched_items_boxes_are_locked``'s; a line two items share,
``test_a_payment_that_shares_its_bank_line``'s; and what each door answers a press sent
anyway, ``test_a_matched_item_keeps_the_banks_word``'s.

The helpers here make the matched bill and the matched transfer those files read too.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.transaction_service import settle_transaction
from tests._events import event_of, matched, side_on
from tests._explained import lines_explained_on
from tests._ledger_rows import a_transaction
from tests._statement_forms import ReconcileFormReader
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    an_entered_day,
    create_account_of_type,
    create_transfer,
)
from tests.test_routes._undo_button import said, sentence, why_not


def _day(seed_user):
    """The day after the first payday."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=1)


def _settle(seed_user, txn):
    """Pay the bill that day, and commit."""
    settle_transaction(
        txn, settle_day=an_entered_day(_day(seed_user)),
    )
    db.session.commit()


def _matched(seed_user, txn):
    """Checking's -$120.00 HOTEL line on :func:`_day`, matched to *txn*'s payment."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-120.00",
        posted_on=_day(seed_user), description="HOTEL",
    )
    db.session.commit()
    matched(line, txn)
    db.session.commit()
    return line


def _hotel(seed_user):
    """A settled $120.00 Hotel bill on checking, its payment matched."""
    txn = a_transaction(seed_user, name="Hotel", amount="120.00")
    db.session.commit()
    _settle(seed_user, txn)
    return txn, _matched(seed_user, txn)


def _popover(auth_client, txn_id):
    """The bill's popup, as the page reads it."""
    response = auth_client.get(f"/transactions/{txn_id}/full-edit")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _form_fields(html):
    """What a browser submits for the popover's PATCH form, control by control."""
    start = html.index("<form hx-patch")
    reader = ReconcileFormReader()
    reader.feed(html[start:html.index("</form>", start)])
    return dict(reader.fields)


def _claimed(seed_user, line):
    """Whether something recorded explains the bank *line*."""
    return line.id in lines_explained_on(seed_user["account"].id)


def _matched_note(html):
    """What a paid item's Edit says of its bank lines, or ``None`` where it says nothing."""
    notes = re.findall(r'<div[^>]*id="[^"]*-matched"[^>]*>(.*?)</div>', html, re.S)
    assert len(notes) < 2, "a window says it once"
    return sentence(notes[0]) if notes else None


def _bank_day(line):
    """The day of *line* as the reason an act waits prints it: "Dec 22"."""
    return f"{line.posted_on:%b} {line.posted_on.day}"


def _matched_transfer(seed_user, *, legs=("checking",)):
    """A $500 Checking -> Savings transfer marked Paid, the named legs matched.

    *legs* names which legs' payments are matched, each to its own
    account's line: ``"checking"`` to a -$500.00 TRANSFER OUT line,
    ``"savings"`` to a +$500.00 TRANSFER IN line, posted on that side's
    record's day and ticked as the screen offers a paid side, its record.
    Returns the transfer and the lines matched, in *legs*' order.

    It read and ticked each side's SHADOW row until leaf
    ``balance:X-bi-6-4d-2``, which hangs a side's record off the transfer
    (ruling **R-BAL167**'s class 4, a shared helper re-expressed).
    """
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("2000.00"),
        observed_on=seed_user["bootstrap_period"].start_date,
    )
    xfer = create_transfer(
        seed_user, seed_user["account"], savings,
        seed_user["bootstrap_period"], Decimal("500.00"),
    )
    db.session.commit()
    transfer_service.update_transfer(
        xfer.id, seed_user["user"].id,
        status_id=ref_cache.status_id(StatusEnum.DONE),
    )
    db.session.commit()
    sides = {
        "checking": (seed_user["account"], "-500.00", "TRANSFER OUT"),
        "savings": (savings, "500.00", "TRANSFER IN"),
    }
    lines = []
    for leg in legs:
        account, amount, description = sides[leg]
        line = a_bank_line(
            seed_user, an_import(seed_user, account), amount=amount,
            posted_on=side_on(event_of(xfer), account).bank_day.day,
            description=description,
        )
        db.session.commit()
        matched(line, xfer)
        db.session.commit()
        lines.append(line)
    return xfer, lines


def _transfer_popover(auth_client, xfer_id):
    """The transfer's popup, as the page reads it."""
    response = auth_client.get(f"/transfers/{xfer_id}/full-edit")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _on(line):
    """The day of *line* as a page prints it."""
    return f"{line.posted_on.month}/{line.posted_on.day}"


class TestABill:
    """Hotel, $120.00 paid from Checking."""

    @pytest.mark.parametrize("income", [False, True], ids=["a bill", "a deposit"])
    def test_a_matched_one_names_its_line_and_what_waits(
        self, app, auth_client, seed_user, income,
    ):
        """The line by day and figure, unsigned as the amount box is, and by day for each act."""
        with app.app_context():
            row = a_transaction(seed_user, name="Hotel", amount="120.00", income=income)
            db.session.commit()
            _settle(seed_user, row)
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="120.00" if income else "-120.00",
                posted_on=_day(seed_user), description="HOTEL",
            )
            db.session.commit()
            matched(line, row)
            db.session.commit()

            html = _popover(auth_client, row.id)

            assert _matched_note(html) == (
                f"Matched to the bank's {_on(line)} $120.00 line. To change what is locked here, "
                "undo the match first."
            )
            assert why_not(html, "Undo") == why_not(html, "Delete it") == (
                f"Your bank's {_bank_day(line)} line is matched to this. Undo the match first."
            )

    def test_an_unmatched_one_says_nothing_of_the_bank(self, app, auth_client, seed_user):
        """The control: the boxes hold what was put down."""
        with app.app_context():
            row = a_transaction(seed_user, name="Hotel", amount="120.00")
            db.session.commit()
            _settle(seed_user, row)

            html = _popover(auth_client, row.id)

            assert f'id="settled-amount-{row.id}"' in html, "the box is drawn"
            assert _matched_note(html) is None
            assert "match" not in said(html)


class TestATransfer:
    """$500.00 from Checking to Savings, marked Paid.

    Either side's line gives the one amount, so each case reads both sides'.
    """

    @pytest.mark.parametrize("leg", ["checking", "savings"])
    def test_one_side_matched_names_its_line(self, app, auth_client, seed_user, leg):
        """No account is named, there being one line; its window has no Delete to speak of."""
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user, legs=(leg,))

            html = _transfer_popover(auth_client, xfer.id)

            assert _matched_note(html) == (
                f"Matched to the bank's {_on(line)} $500.00 line. To change what is locked here, "
                "undo the match first."
            )
            assert why_not(html, "Undo") == (
                f"Your bank's {_bank_day(line)} line is matched to this. Undo the match first."
            )
            assert why_not(html, "Delete it") is None

    def test_both_sides_matched_names_each_line_and_its_account(
        self, app, auth_client, seed_user,
    ):
        """One undo is not enough for the amount or the payment, and is for that side's day."""
        with app.app_context():
            xfer, (out, into) = _matched_transfer(seed_user, legs=("checking", "savings"))
            checking = seed_user["account"].name

            html = _transfer_popover(auth_client, xfer.id)

            assert _matched_note(html) == (
                f"Matched to the bank's {_on(out)} $500.00 line on {checking} and its "
                f"{_on(into)} $500.00 line on Savings. To change the amount, undo both matches "
                f"first: the one on {checking}, the one on Savings. "
                "To change one account's day, undo that account's match alone."
            )
            assert why_not(html, "Undo") == (
                f"Your bank's two {_bank_day(out)} lines are matched to this. Undo both matches "
                f"first: the one on {checking}, the one on Savings."
            )

    def test_neither_matched_says_nothing_of_the_bank(self, app, auth_client, seed_user):
        """The control."""
        with app.app_context():
            xfer, _lines = _matched_transfer(seed_user, legs=())

            html = _transfer_popover(auth_client, xfer.id)

            assert f'id="settled-amount-{xfer.id}"' in html, "the box is drawn"
            assert _matched_note(html) is None
