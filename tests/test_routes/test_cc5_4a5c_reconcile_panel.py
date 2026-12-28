"""The reconcile panel refuses a ticked ``$0.00`` box (plan step ``credit_card:CC-5-4a-5``, leaf
5c-1).

Two rulings, graded through the panel's own route as a browser drives it
(every number and hidden input the form renders, plus the ticked checkboxes):

* **R-CC125** (developer 2026-09-30, "Refuse it now"): *"The panel refuses a
  $0.00 payment today ... 'Hotel: a payment can't be $0.00. If it wasn't
  paid, leave it unticked or cancel it on the grid.' Nothing changes"* --
  the row box and the transfer box alike.
* **R-CC136** (developer 2026-10-04, "Deposit wording", leaf 5c-2a) words it
  for money coming in: *"'Paycheck: a deposit can't be $0.00. If it wasn't
  received, leave it unticked or cancel it on the grid.'"*

The module graded two more until step#6229, whose undo removes a payment
where a revert kept it: a row whose kept payment sat on another account
(rulings **R-CC126**, **R-CC44**), and the lines a tick would take out of a
kept payment's match (rulings **R-CC76**, **R-CC127**).  An unpaid row holds
no payment now, so neither state exists.

Every figure and bank line here is a made-up example.
"""

from __future__ import annotations

import re
from decimal import Decimal

from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._events import payment_of
from tests._test_helpers import (
    create_account_of_type,
    create_transfer,
    generate_row_of,
    make_expense_template,
    make_income_template,
)

#: One ``<input ...>`` tag, to read the controls the panel's form renders.
_INPUT = re.compile(r"<input\b[^>]*>", re.S)

#: R-CC125's refusal for the made-up Hotel bill, as the panel HTML-escapes it.
_HOTEL_REFUSED = (
    "Hotel: a payment can&#39;t be $0.00. If it wasn&#39;t paid, leave it "
    "unticked or cancel it on the grid."
)


def _attr(tag, name):
    """Return attribute *name* of an ``<input>`` *tag*, or ``None``."""
    match = re.search(rf'\b{name}="([^"]*)"', tag)
    return None if match is None else match.group(1)


def _payload(body, ticks, typed_boxes=None):
    """Return what a browser submits for the panel with *ticks* checked.

    Every number input (an amount box) and every hidden input (a caption's
    posted lines) is submitted as rendered, whatever is ticked; a checkbox
    only when its ``(name, value)`` is in *ticks*.  *typed_boxes* overrides
    an amount box's value by field name -- what the owner typed over the
    prefill.
    """
    overrides = typed_boxes or {}
    payload = []
    for tag in _INPUT.findall(body):
        name, value, kind = _attr(tag, "name"), _attr(tag, "value"), _attr(tag, "type")
        if kind == "number":
            payload.append((name, overrides.get(name, value)))
        elif kind == "hidden":
            payload.append((name, value))
        elif kind == "checkbox" and (name, value) in ticks:
            payload.append((name, value))
    return MultiDict(payload)


def _panel(auth_client, account_id):
    """Return the account's reconcile panel body."""
    response = auth_client.get(f"/accounts/{account_id}/reconcile")
    assert response.status_code == 200
    return response.data.decode()


def _post(auth_client, account_id, payload):
    """POST the panel's form."""
    return auth_client.post(f"/accounts/{account_id}/reconcile", data=payload)


def _true_up(auth_client, account_id, balance="5000.00"):
    """Assert today's balance through the real PATCH route: the statement the panel reconciles."""
    response = auth_client.patch(
        f"/accounts/{account_id}/true-up", data={"anchor_balance": balance},
    )
    assert response.status_code == 200


def _row(seed_user, period, name, amount, *, is_envelope=False, account=None):
    """The engine's row in *period* of a new every-paycheck definition on checking or *account*."""
    template = make_expense_template(
        db.session, seed_user, amount=amount, name=name,
        category_key="Groceries", is_envelope=is_envelope, account=account,
    )
    row = generate_row_of(template, period)
    db.session.commit()
    return row


def _status(txn_id):
    """Return the row's status id, re-read."""
    db.session.expire_all()
    return db.session.get(Transaction, txn_id).status_id


class TestAZeroBoxIsRefused:
    """R-CC125: a ticked $0.00 box refuses the whole press; nothing saves."""

    def test_the_rulings_own_hotel_is_refused_and_stays_unpaid(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Hotel's box typed 0.00 and ticked: the ruled sentence, a 400, and nothing changes."""
        with app.app_context():
            checking_id = seed_user["account"].id
            hotel_id = _row(seed_user, seed_periods_today[0], "Hotel", "120.00").id
            _true_up(auth_client, checking_id)
            body = _panel(auth_client, checking_id)

            response = _post(auth_client, checking_id, _payload(
                body, {("transaction_ids", str(hotel_id))},
                typed_boxes={f"settled_amount-{hotel_id}": "0.00"},
            ))

            assert response.status_code == 400
            assert response.headers.get("Shekel-Designed-Fragment") == "1"
            assert _HOTEL_REFUSED in response.data.decode()
            assert _status(hotel_id) == ref_cache.status_id(StatusEnum.PROJECTED)
            assert payment_of(db.session.get(Transaction, hotel_id)) is None

    def test_a_zero_box_left_unticked_is_not_read(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Hotel's box at 0.00 but unticked; another row ticked lands and Hotel is untouched."""
        with app.app_context():
            checking_id = seed_user["account"].id
            hotel_id = _row(seed_user, seed_periods_today[0], "Hotel", "120.00").id
            water_id = _row(seed_user, seed_periods_today[0], "Water", "45.00").id
            _true_up(auth_client, checking_id)
            body = _panel(auth_client, checking_id)

            response = _post(auth_client, checking_id, _payload(
                body, {("transaction_ids", str(water_id))},
                typed_boxes={f"settled_amount-{hotel_id}": "0.00"},
            ))

            assert response.status_code == 200
            assert _status(water_id) == ref_cache.status_id(StatusEnum.DONE)
            assert _status(hotel_id) == ref_cache.status_id(StatusEnum.PROJECTED)

    def test_a_ticked_zero_transfer_box_is_refused(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A transfer's box at 0.00, ticked: refused by the leg's own label; the pair stays
        Projected.
        """
        with app.app_context():
            checking_id = seed_user["account"].id
            savings = create_account_of_type(
                seed_user, db.session, "Savings", "Savings",
                anchor_balance=Decimal("2000.00"),
            )
            xfer = create_transfer(
                seed_user, seed_user["account"], savings,
                seed_periods_today[0], Decimal("500.00"),
            )
            db.session.commit()
            xfer_id = xfer.id
            _true_up(auth_client, checking_id)
            body = _panel(auth_client, checking_id)
            assert f'name="transfer_amount-{xfer_id}"' in body

            response = _post(auth_client, checking_id, _payload(
                body, {("transfer_ids", str(xfer_id))},
                typed_boxes={f"transfer_amount-{xfer_id}": "0.00"},
            ))

            assert response.status_code == 400
            assert (
                "Transfer to Savings: a payment can&#39;t be $0.00. If it "
                "wasn&#39;t paid, leave it unticked or cancel it on the grid."
            ) in response.data.decode()
            db.session.expire_all()
            assert db.session.get(Transfer, xfer_id).status_id == (
                ref_cache.status_id(StatusEnum.PROJECTED)
            )


class TestAZeroDepositIsRefusedAsADeposit:
    """R-CC136: money coming IN is refused as a deposit; nothing saves."""

    def test_a_paycheck_at_zero_is_refused_as_a_deposit(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A paycheck's box typed 0.00 and ticked: the ruled deposit sentence, and it stays
        Projected.
        """
        with app.app_context():
            checking_id = seed_user["account"].id
            paycheck = generate_row_of(
                make_income_template(
                    db.session, seed_user, amount="2000.00", name="Paycheck",
                ),
                seed_periods_today[0],
            )
            db.session.commit()
            paycheck_id = paycheck.id
            _true_up(auth_client, checking_id)
            body = _panel(auth_client, checking_id)
            assert f'name="settled_amount-{paycheck_id}"' in body

            response = _post(auth_client, checking_id, _payload(
                body, {("transaction_ids", str(paycheck_id))},
                typed_boxes={f"settled_amount-{paycheck_id}": "0.00"},
            ))

            assert response.status_code == 400
            text = response.data.decode()
            assert (
                "Paycheck: a deposit can&#39;t be $0.00. If it wasn&#39;t "
                "received, leave it unticked or cancel it on the grid."
            ) in text
            assert "a payment can&#39;t be" not in text
            assert _status(paycheck_id) == ref_cache.status_id(StatusEnum.PROJECTED)

    def test_a_transfers_receiving_side_at_zero_is_refused_as_a_deposit(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The incoming leg on Savings' panel at 0.00: refused by its own label, as a deposit."""
        with app.app_context():
            savings = create_account_of_type(
                seed_user, db.session, "Savings", "Savings",
                anchor_balance=Decimal("2000.00"),
            )
            xfer = create_transfer(
                seed_user, seed_user["account"], savings,
                seed_periods_today[0], Decimal("500.00"),
            )
            db.session.commit()
            savings_id, xfer_id = savings.id, xfer.id
            _true_up(auth_client, savings_id)
            body = _panel(auth_client, savings_id)
            assert f'name="transfer_amount-{xfer_id}"' in body

            response = _post(auth_client, savings_id, _payload(
                body, {("transfer_ids", str(xfer_id))},
                typed_boxes={f"transfer_amount-{xfer_id}": "0.00"},
            ))

            assert response.status_code == 400
            text = response.data.decode()
            assert (
                "Transfer from Checking: a deposit can&#39;t be $0.00. If it "
                "wasn&#39;t received, leave it unticked or cancel it on the grid."
            ) in text
            assert "a payment can&#39;t be" not in text
            db.session.expire_all()
            assert db.session.get(Transfer, xfer_id).status_id == (
                ref_cache.status_id(StatusEnum.PROJECTED)
            )
