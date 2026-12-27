"""step#6229: a payment that shares its bank line with other items says so, and offers no undo.

One bank line can be several payments, and **no press takes one of them out** (ruling#563,
step#7250): the line would be left claimed by less than it is, which it was until then.  So
where the Undo would be, the paid item's page names the line and how many other items share
it, and leads to the match (**ruling#7314**); it asked its question there until then, and the
press was refused.  Every door keeps the rule for itself, so a press that asks anyway is
refused: here the button and the boxes of a page drawn before the match, sent for the row as it
is now, since that page's own is refused for its age.

A payment matched alone is ``test_an_undo_names_the_line_it_frees``'s, and which boxes are
turned off ``test_a_matched_items_boxes_are_locked``'s.

**The figures**: Checking's -$150.00 line is Hotel, $120.00, and Parking,
$30.00, or Parking, $20.00, and Coffee, $10.00.
"""

from __future__ import annotations

from dataclasses import replace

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
    unmatched,
)
from tests.test_routes._undo_button import said, undo_button
from tests.test_routes.test_cc5_4a3_captions import (
    _bank_lines_said,
    _day,
    _form_fields,
    _matched_transfer,
    _popover,
    _transfer_popover,
)
from tests.test_routes.test_cc5_4a5_popover_presses import _committed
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


def _on(line):
    """The day of *line* as a page prints it."""
    return f"{line.posted_on.month}/{line.posted_on.day}"


def _sent_for(item, values):
    """*values*, as a page of *item* would send them now: with the version it has."""
    db.session.expire_all()
    return {**values, "version_id": str(db.session.get(type(item), item.id).version_id)}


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
        """Once, where the Undo would be; and no line posted by the Save, for none is freed."""
        with app.app_context():
            hotel, *_rest = rows = _paid(seed_user, bills)
            line = _one_line_for(seed_user, rows)

            page = _popover(auth_client, hotel.id)

            assert _bank_lines_said(page) == [
                f"This shares the bank's {_on(line)} $150.00 line with {others}. "
                "To change, undo or delete it, undo the match first."
            ]
            assert undo_button(page) is None
            assert _form_fields(page)["shown_lines"] == ""

    def test_an_undo_sent_anyway_is_refused(
        self, app, auth_client, seed_user,
    ):
        """Hotel is still paid, and the line is still both of theirs."""
        with app.app_context():
            hotel, parking = _paid(seed_user, _TWO)
            button = undo_button(_popover(auth_client, hotel.id))
            _one_line_for(seed_user, (hotel, parking))
            before = all_events(), matches()

            _refused(replace(button, values=_sent_for(hotel, button.values)).press(auth_client))

            assert (all_events(), matches()) == before

    def test_once_the_match_is_undone_it_goes_through(self, app, auth_client, seed_user):
        """What the page says to do works: Hotel's payment goes, and Parking's stays."""
        with app.app_context():
            hotel, parking = _paid(seed_user, _TWO)
            line = _one_line_for(seed_user, (hotel, parking))
            unmatched(match_on(line.id))
            db.session.commit()

            response = undo_button(_popover(auth_client, hotel.id)).press(auth_client)

            assert response.status_code == 200
            _committed()
            assert not events_of(db.session.get(Transaction, hotel.id))
            assert payment_of(db.session.get(Transaction, parking.id)) is not None

    @pytest.mark.parametrize("box", ["settled_amount", "tender_account_id"])
    def test_each_change_that_takes_it_out_is_refused(
        self, app, auth_client, seed_user, box,
    ):
        """$0.00, or another account, sent anyway: nothing is saved."""
        with app.app_context():
            hotel, parking = _paid(seed_user, _TWO)
            savings = add_savings(
                seed_user, observed_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.commit()
            fields = _form_fields(_popover(auth_client, hotel.id))
            _one_line_for(seed_user, (hotel, parking))
            assert box in fields, "precondition: the page sends it"
            fields[box] = {
                "settled_amount": "0.00", "tender_account_id": str(savings.id),
            }[box]

            before = all_events(), matches()

            _refused(auth_client.patch(
                f"/transactions/{hotel.id}", data=_sent_for(hotel, fields),
            ))

            assert (all_events(), matches()) == before


class TestATransfer:
    """$500.00 Checking to Savings, each side matched on its own account."""

    def test_one_side_alone_and_one_shared_are_each_said(
        self, app, auth_client, seed_user,
    ):
        """Checking's -$500.00 line is the transfer; Savings' +$530.00 one is it and a deposit.

        The second comes first, in the Undo's place, and either's undo leaves the other's
        amount.  An undo sent anyway is refused for the shared one.
        """
        with app.app_context():
            xfer, (out,) = _matched_transfer(seed_user)
            button = undo_button(_transfer_popover(auth_client, xfer.id))
            assert button.values["shown_lines"] == str(out.id)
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

            assert _bank_lines_said(page) == [
                f"This shares the bank's {_on(into)} $530.00 line with 1 other item. "
                "To change or undo it, undo the match first.",
                f"From the bank's {_on(out)} $500.00 line. To change this day, undo the match "
                "first.",
            ]
            assert "To change the amount, undo both matches first." in said(page)
            assert undo_button(page) is None

            before = all_events(), matches()

            _refused(replace(button, values=_sent_for(xfer, button.values)).press(auth_client))

            assert (all_events(), matches()) == before
