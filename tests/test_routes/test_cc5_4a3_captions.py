"""Plan step ``credit_card:CC-5-4a-3``: the popover says what taking a payment off frees.

Ruling **R-CC56** (developer 2026-09-22), verbatim: *"A caption under the
Actual box ('Recording $0.00 withdraws 1 accepted match, so 1 bank line is
unexplained again: 9/24 HOTEL -$120.00'). A second caption beside
Paid/Received on a reverted row whose purchases would replace its payment.
Both captions come from the one read the door acts on. The grid's one-click
Mark Paid withdraws and logs it without a caption, as the Paid-from change
does today."*  Ruling **R-CC54**'s one act is what the two presses reach
(``status_seam._covering._withdraw`` -> ``money_writer.remove``).

What is graded here is what the template EMITS and what its presses DO: the
caption under a matched payment's boxes and its absence where no line is
matched; a Save carrying ``$0.00`` (the form's controls, read off the render,
not a hand-picked payload); and the delete dialog's sentence.
The second caption, beside Paid, went at step#6229: an unpaid row holds no
payment for its purchases to replace.  The first is one with "Paid from"'s
since ruling#6495, whose panel names the line once under the boxes.  Since
**ruling#7314** the amount and the day are the line's and their boxes are turned
off, so it reads "From the bank's 10/6 $120.00 line. To change these, undo the
match first. Another account unmatches it.", and offers no $0.00.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transfer_service
from app.services.transaction_service import settle_transaction
from tests._cards import add_savings
from tests._events import event_of, matched, matches, payment_of, side_on
from tests._explained import lines_explained_on
from tests._test_helpers import (
    an_entered_day,
    create_account_of_type,
    create_transfer,
)
from tests.test_routes._statement_forms import ReconcileFormReader, with_the_banks_boxes_open
from tests.test_routes._undo_button import said
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are
# the one way a test stages a bank line, a scope and an accepted act as the
# app does; the convention ``test_statement_reconcile`` keeps.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_transaction,
    an_import,
)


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


def _frees(seed_user):
    """The delete dialog's clause, for the one HOTEL line."""
    day = _day(seed_user)
    return (
        "withdraws 1 accepted match, so 1 bank line is unexplained again on "
        f"your statement screen: {day.month}/{day.day} HOTEL -$120.00."
    )


def _claimed(seed_user, line):
    """Whether something recorded explains the bank *line*."""
    return line.id in lines_explained_on(seed_user["account"].id)


def _bank_lines_said(html):
    """Every sentence a paid item's page says of a bank line, one a match, down the page."""
    sentences = re.findall(r'<div[^>]*id="bank-line-\d+"[^>]*>(.*?)</div>', html, re.S)
    return [said(sentence) for sentence in sentences]


class TestABillSaysWhereItsAmountAndDayComeFrom:
    """The caption under a settled, matched row's boxes."""

    def test_a_matched_payment_names_its_line_under_the_box(
        self, app, auth_client, seed_user,
    ):
        """HOTEL's -$120.00, as ruling#7314 prints it; no account named, checking being the one."""
        with app.app_context():
            txn, _line = _hotel(seed_user)

            html = _popover(auth_client, txn.id)

            assert f'id="settled-amount-{txn.id}"' in html, "the box is drawn"
            day = _day(seed_user)
            assert _bank_lines_said(html) == [
                f"From the bank's {day.month}/{day.day} $120.00 line. "
                "To change these, undo the match first."
            ]

    def test_an_unmatched_payment_renders_no_caption(
        self, app, auth_client, seed_user,
    ):
        """The boxes alone: what they hold is the owner's."""
        with app.app_context():
            txn = a_transaction(seed_user, name="Hotel", amount="120.00")
            db.session.commit()
            _settle(seed_user, txn)

            html = _popover(auth_client, txn.id)

            assert f'id="settled-amount-{txn.id}"' in html, "the box is drawn"
            assert not _bank_lines_said(html)

    @pytest.mark.parametrize("box, matched_after", [
        ("settled_amount", True), ("settled_on", True), ("tender_account_id", False),
    ])
    def test_it_says_what_unmatches_the_line_and_what_does_not(
        self, app, auth_client, seed_user, box, matched_after,
    ):
        """Another account does; another amount or another day is refused.

        Both are the bank's while the match stands (ruling#563, step#7250), and the page
        draws them turned off; each was saved until then, and the match kept.  They are
        turned on here, for what the save says to one that is sent.
        A second bank account stands beside checking, so the caption names that.
        Each case changes one box and saves the form.
        """
        with app.app_context():
            txn, line = _hotel(seed_user)
            savings = add_savings(
                seed_user, observed_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.commit()
            html = _popover(auth_client, txn.id)
            (caption,) = _bank_lines_said(html)
            assert caption.endswith("undo the match first. Another account unmatches it.")
            assert not {"settled_amount", "settled_on"} & _form_fields(html).keys()
            fields = _form_fields(with_the_banks_boxes_open(html))
            before = fields[box]
            fields[box] = {
                "settled_amount": "121.00",
                "settled_on": (_day(seed_user) + timedelta(days=1)).isoformat(),
                "tender_account_id": str(savings.id),
            }[box]

            assert auth_client.patch(
                f"/transactions/{txn.id}", data=fields,
            ).status_code == (400 if matched_after else 200)

            db.session.expire_all()
            payment = payment_of(db.session.get(Transaction, txn.id))
            assert str({
                "settled_amount": lambda: payment.amount,
                "settled_on": lambda: payment.side.bank_day.day,
                "tender_account_id": lambda: payment.side.account_id,
            }[box]()) == (before if matched_after else fields[box])
            assert _claimed(seed_user, line) is matched_after

    def test_another_account_alone_moves_what_the_bank_said(
        self, app, auth_client, seed_user,
    ):
        """The page's own Save, "Paid from" changed: Savings, for $120.00 on the line's day.

        It posts no amount and no day, those being the line's: both stay the payment's.
        """
        with app.app_context():
            txn, line = _hotel(seed_user)
            savings = add_savings(
                seed_user, observed_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.commit()
            fields = _form_fields(_popover(auth_client, txn.id))
            assert fields["tender_account_id"] == str(seed_user["account"].id)
            fields["tender_account_id"] = str(savings.id)

            assert auth_client.patch(
                f"/transactions/{txn.id}", data=fields,
            ).status_code == 200

            db.session.expire_all()
            payment = payment_of(db.session.get(Transaction, txn.id))
            assert (payment.side.account_id, payment.amount, payment.side.bank_day.day) == (
                savings.id, Decimal("120.00"), _day(seed_user),
            )
            assert not _claimed(seed_user, line)

    def test_saving_zero_from_the_popover_withdraws_the_match(
        self, app, auth_client, seed_user,
    ):
        """A Save sending 0.00 for its amount, which the page has turned off: it is withdrawn."""
        with app.app_context():
            txn, line = _hotel(seed_user)
            payload = _form_fields(with_the_banks_boxes_open(_popover(auth_client, txn.id)))
            assert payload["settled_amount"] == "120.00"
            payload["settled_amount"] = "0.00"

            response = auth_client.patch(f"/transactions/{txn.id}", data=payload)

            assert response.status_code == 200
            db.session.expire_all()
            assert not matches()
            assert not _claimed(seed_user, line)


class TestTheDeleteDialogKeepsItsSentence:
    """The clause moved into the shared macro; the dialog reads the same."""

    def test_the_dialog_names_the_line_a_delete_frees(
        self, app, auth_client, seed_user,
    ):
        """A LINK-LESS row, so the delete is hard and withdraws.

        A row of a recurring definition deletes soft -- it stays as the
        tombstone the engine reads, keeping its payment and its match -- and
        its dialog rightly names no line.  Only the withdrawal CLAUSE is
        pinned here.  The dialog's first sentence counts purchases only, the
        row's own payment not among them (``test_cc5_4a4_hidden_row_doors``
        ``.test_a_deleted_row_holds_no_money.TestTheDialogCountsPurchasesOnly``),
        read off the delete's own preview since ruling R-CC131
        (``test_cc5_4a5_delete_dialog``); ledger row BAL-504, which this
        docstring quoted as open, closed at the tick of plan step
        ``credit_card:CC-5-4a-5``'s first leaf.
        """
        with app.app_context():
            txn = a_transaction(
                seed_user, name="Hotel", amount="120.00", template=False,
            )
            db.session.commit()
            _settle(seed_user, txn)
            _matched(seed_user, txn)

            html = _popover(auth_client, txn.id)

            assert f"It also {_frees(seed_user)}" in html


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


class TestATransferSaysWhereItsAmountAndDaysComeFrom:
    """Each side is matched on its own account's statement, or not at all (ruling#7314).

    It reads BOTH legs' payments, because either's line gives the one amount: a
    case per leg and one with both matched, so a read over either leg alone
    fails one of them.
    """

    def test_a_matched_checking_leg_names_its_line_under_the_box(
        self, app, auth_client, seed_user,
    ):
        """Checking's -$500.00 line."""
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user, legs=("checking",))
            day = line.posted_on

            html = _transfer_popover(auth_client, xfer.id)

            assert f'id="settled-amount-{xfer.id}"' in html, "the box is drawn"
            assert _bank_lines_said(html) == [
                f"From the bank's {day.month}/{day.day} $500.00 line. "
                "To change these, undo the match first."
            ]

    def test_a_matched_savings_leg_names_its_line_under_the_box(
        self, app, auth_client, seed_user,
    ):
        """Savings' +$500.00 line."""
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user, legs=("savings",))
            day = line.posted_on

            html = _transfer_popover(auth_client, xfer.id)

            assert _bank_lines_said(html) == [
                f"From the bank's {day.month}/{day.day} $500.00 line. "
                "To change these, undo the match first."
            ]

    def test_both_legs_matched_names_both_lines(
        self, app, auth_client, seed_user,
    ):
        """Each under its own day, and the amount says one undo is not enough."""
        with app.app_context():
            xfer, lines = _matched_transfer(
                seed_user, legs=("checking", "savings"),
            )
            out, into = (f"{line.posted_on.month}/{line.posted_on.day}" for line in lines)

            html = _transfer_popover(auth_client, xfer.id)

            assert _bank_lines_said(html) == [
                f"From the bank's {day} $500.00 line. To change this day, undo the match first."
                for day in (out, into)
            ]
            assert "To change the amount, undo both matches first." in said(html)

    def test_an_unmatched_transfer_renders_no_caption(
        self, app, auth_client, seed_user,
    ):
        """The box alone."""
        with app.app_context():
            xfer, _lines = _matched_transfer(seed_user, legs=())

            html = _transfer_popover(auth_client, xfer.id)

            assert f'id="settled-amount-{xfer.id}"' in html, "the box is drawn"
            assert not _bank_lines_said(html)

    def test_saving_zero_from_the_popover_withdraws_both_legs_matches(
        self, app, auth_client, seed_user,
    ):
        """A Save sending 0.00 for the amount, which the page has turned off."""
        with app.app_context():
            xfer, lines = _matched_transfer(
                seed_user, legs=("checking", "savings"),
            )
            payload = _form_fields(
                with_the_banks_boxes_open(_transfer_popover(auth_client, xfer.id)),
            )
            assert payload["settled_amount"] == "500.00"
            payload["settled_amount"] = "0.00"

            response = auth_client.patch(
                f"/transfers/instance/{xfer.id}", data=payload,
            )

            assert response.status_code == 200
            db.session.expire_all()
            assert not matches()
            assert not _claimed(seed_user, lines[0])
