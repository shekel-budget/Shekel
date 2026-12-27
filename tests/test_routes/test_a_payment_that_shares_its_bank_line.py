"""step#6229: a payment that shares its bank line with other items says so before it is undone.

One bank line can be several payments.  The paid item's page names that line under
the payment's boxes, and its Undo question too; both said nothing until this card's
review.  **No press takes one of them out** (ruling#563, step#7250): the line would be
left claimed by less than it is, which it was until then.

The line is not one the undo frees, so the page posts nothing for it.  A payment
matched alone is ``test_an_undo_names_the_line_it_frees``'s.

**The figures**: Checking's -$150.00 line is Hotel, $120.00, and Parking,
$30.00, or Parking, $20.00, and Coffee, $10.00.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._cards import add_savings
from tests._events import (
    all_events,
    events_of,
    match_on,
    matched,
    matches,
    paid,
    payment_of,
    reopened,
    unmatched,
)
from tests.test_routes._undo_button import undo_button
from tests.test_routes.test_cc5_4a3_captions import (
    _day,
    _form_fields,
    _matched_transfer,
    _popover,
    _transfer_popover,
    _under_the_boxes,
)
from tests.test_routes.test_cc5_4a5_popover_presses import _committed, _redrawn
# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bill
# and a bank line as the statement-match suites do.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_transaction,
    an_import,
)

_TWO = (("Hotel", "120.00"), ("Parking", "30.00"))
_THREE = (("Hotel", "120.00"), ("Parking", "20.00"), ("Coffee", "10.00"))


def _one_line_for(seed_user, bills):
    """*bills*, each paid from Checking and all matched to its one -$150.00 line."""
    rows = [a_transaction(seed_user, name=name, amount=amount) for name, amount in bills]
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-150.00", posted_on=_day(seed_user),
        description="HOTEL AND PARKING",
    )
    db.session.commit()
    matched(line, *(paid(row, on=_day(seed_user)) for row in rows))
    db.session.commit()
    return rows, line


def _on(line):
    """The day of *line* as a page prints it."""
    return f"{line.posted_on.month}/{line.posted_on.day}"


def _refused(response):
    """Assert *response* says the line is shared, then forget every loaded row.

    The whole answer is read, tags too: a grid cell says why in its title.
    """
    assert response.status_code == 400
    assert (
        "Nothing was saved: this shares a line on the bank statement with 1 other item. "
        "To take it out, undo the match first."
    ) in " ".join(response.get_data(as_text=True).split())
    _committed()


class TestABill:
    """Hotel, $120.00, one of the things a -$150.00 line paid."""

    @pytest.mark.parametrize("bills, others", [
        (_TWO, "1 other item"), (_THREE, "2 other items"),
    ])
    def test_its_page_names_the_line_and_how_many_share_it(
        self, app, auth_client, seed_user, bills, others,
    ):
        """Under the boxes and in the question; no line posted, for none is freed."""
        with app.app_context():
            (hotel, *_rest), line = _one_line_for(seed_user, bills)

            page = _popover(auth_client, hotel.id)

            assert _under_the_boxes(page, hotel.id) == (
                f"Matched to the bank's {_on(line)} $150.00 line, with {others}. "
                "$0.00 takes this one out of that match."
            )
            button = undo_button(page)
            assert button.question.endswith(
                "waiting to be paid again at its planned $120.00. The bank's "
                f"{_on(line)} $150.00 line stays matched to {others} without this one: "
                "check it on your statement screen."
            )
            assert "unexplained" not in button.question
            assert button.values["shown_lines"] == ""

    def test_the_undo_is_refused(self, app, auth_client, seed_user):
        """Hotel is still paid, and the line is still both of theirs."""
        with app.app_context():
            (hotel, _parking), _line = _one_line_for(seed_user, _TWO)
            before = all_events(), matches()

            _refused(undo_button(_popover(auth_client, hotel.id)).press(auth_client))

            assert (all_events(), matches()) == before

    def test_once_the_match_is_undone_it_goes_through(self, app, auth_client, seed_user):
        """What the refusal says to do works: Hotel's payment goes, and Parking's stays."""
        with app.app_context():
            (hotel, parking), line = _one_line_for(seed_user, _TWO)
            unmatched(match_on(line.id))
            db.session.commit()

            response = undo_button(_popover(auth_client, hotel.id)).press(auth_client)

            assert response.status_code == 200
            _committed()
            assert not events_of(db.session.get(Transaction, hotel.id))
            assert payment_of(db.session.get(Transaction, parking.id)) is not None

    @pytest.mark.parametrize("box", ["settled_amount", "tender_account_id"])
    def test_each_change_the_caption_names_is_refused(
        self, app, auth_client, seed_user, box,
    ):
        """$0.00, or another account, saved from the page's own form: nothing is saved."""
        with app.app_context():
            (hotel, _parking), _line = _one_line_for(seed_user, _TWO)
            savings = add_savings(
                seed_user, observed_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.commit()
            page = _popover(auth_client, hotel.id)
            assert _under_the_boxes(page, hotel.id).endswith(
                "Another account, or $0.00, takes this one out of that match."
            )
            fields = _form_fields(page)
            fields[box] = {
                "settled_amount": "0.00", "tender_account_id": str(savings.id),
            }[box]

            before = all_events(), matches()

            _refused(auth_client.patch(f"/transactions/{hotel.id}", data=fields))

            assert (all_events(), matches()) == before

    def test_matched_again_alone_first_draws_the_page_again(
        self, app, auth_client, seed_user,
    ):
        """In another tab the match is undone, Parking too, and Hotel matched to its own line.

        The page said the line is shared.  Refused with the page drawn as it is,
        naming the new line as one the undo frees, and the second press goes ahead.
        """
        with app.app_context():
            (hotel, parking), shared = _one_line_for(seed_user, _TWO)
            button = undo_button(_popover(auth_client, hotel.id))
            unmatched(match_on(shared.id))
            reopened(parking)
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-120.00", posted_on=_day(seed_user),
                description="HOTEL",
            )
            db.session.commit()
            matched(line, payment_of(hotel))
            db.session.commit()

            redrawn = undo_button(
                _redrawn(button.press(auth_client), f"txn-full-edit-{hotel.id}"),
            )

            _committed()
            assert payment_of(db.session.get(Transaction, hotel.id)) is not None
            assert redrawn.question.endswith(
                f"The bank's {_on(line)} $120.00 line will be unexplained again on your "
                "statement screen."
            )
            assert redrawn.values["shown_lines"] == str(line.id)
            assert redrawn.press(auth_client).status_code == 200
            _committed()
            assert (all_events(), matches()) == ((), ())


class TestATransfer:
    """$500.00 Checking to Savings, each side matched on its own account."""

    def test_one_side_alone_and_one_shared_are_each_said(
        self, app, auth_client, seed_user,
    ):
        """Checking's -$500.00 line is the transfer; Savings' +$530.00 one is it and a deposit.

        The undo posts the first, which it would free, and is refused for the second.
        """
        with app.app_context():
            xfer, (out,) = _matched_transfer(seed_user)
            savings = db.session.get(Transfer, xfer.id).to_account
            gift = a_transaction(
                seed_user, name="Gift", amount="30.00", account=savings, income=True,
            )
            into = a_bank_line(
                seed_user, an_import(seed_user, savings), amount="530.00",
                posted_on=out.posted_on, description="TRANSFER AND GIFT",
            )
            db.session.commit()
            matched(into, xfer, paid(gift, on=out.posted_on))
            db.session.commit()

            page = _transfer_popover(auth_client, xfer.id)

            assert _under_the_boxes(page, xfer.id) == (
                f"Matched to the bank's {_on(out)} $500.00 line. $0.00 unmatches it. "
                f"Matched to the bank's {_on(into)} $530.00 line, with 1 other item. "
                "$0.00 takes this one out of that match."
            )
            button = undo_button(page)
            assert button.question.endswith(
                f"The bank's {_on(out)} $500.00 line will be unexplained again on your "
                f"statement screen. The bank's {_on(into)} $530.00 line stays matched to 1 "
                "other item without this one: check it on your statement screen."
            )
            assert button.values["shown_lines"] == str(out.id)

            before = all_events(), matches()

            _refused(button.press(auth_client))

            assert (all_events(), matches()) == before
