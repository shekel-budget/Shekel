"""
Shekel Budget App -- a refused press in a popup a phone's card opened is said in that popup

step#6598.  Both popups aim their answers at the grid's cell, which a phone hides, so a
refusal closed the popup and said nothing (measured 2026-12-26 at 390 by 844).  The page's
script marks each press of a popup a card opened (``static/js/grid_edit.js``), and every
door answers a marked press at the top of the popup, which stays open with what was typed.

Each case sends ONE press twice: unmarked, as the computer's table sends it, whose answer
keeps its status and is never sent elsewhere; then marked.  A refusal saves nothing, so the
second meets what the first did.  Which presses are marked, and what the page does then, is
``tests/manual/verify_popup_over_a_card.py``'s, since only a browser shows it.
"""

import html
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import pytest
from flask.testing import FlaskClient
from werkzeug.test import TestResponse

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import PageOutOfDate
from app.extensions import db
from app.models.transfer import Transfer
from app.routes._refused_press import (
    CHANGED_ELSEWHERE_MSG,
    PICK_NO_LONGER_EXISTS_MSG,
    POPUP_OVER_CARD_HEADER,
    answer_refused_press,
)
from app.routes._shown_lines import Posted
from app.services import transfer_service
from app.services.match_press import NOTHING_SHOWN
from app.utils.dates import display_today
from app.utils.error_fragments import (
    DESIGNED_FRAGMENT_HEADER,
    RESWAP_HEADER,
    RETARGET_HEADER,
    ROW_NO_LONGER_EXISTS_MSG,
    TRANSFER_NO_LONGER_EXISTS_MSG,
)
from tests._cards import add_savings
from tests._events import bought, paid, transferred
from tests._form_controls import press
from tests._popups import bills_popup
from tests._test_helpers import add_txn, create_envelope_txn, create_transfer

#: This paycheck in ``seed_periods_today``.
_NOW = 4

#: An id no row holds.
_NO_ROW = "999999999"

_FROM_A_CARD = {POPUP_OVER_CARD_HEADER: "1"}


@dataclass(frozen=True)
class _Budget:
    """What a case builds its press from.

    Attributes:
        client: The signed-in owner's client.
        owner: The ``seed_user`` fixture.
        periods: The owner's paychecks.
    """

    client: FlaskClient
    owner: dict
    periods: list

    def bill(self):
        """A ``$50.00`` one-time bill on checking this paycheck."""
        row = add_txn(db.session, self.owner, self.periods[_NOW], "Water", "50.00")
        db.session.commit()
        return row

    def transfer(self):
        """A ``$50.00`` one-time transfer from checking to savings this paycheck."""
        row = create_transfer(
            self.owner, self.owner["account"], add_savings(self.owner),
            self.periods[_NOW], Decimal("50.00"),
        )
        db.session.commit()
        return row

    def transfers_popup(self, xfer: Transfer) -> str:
        """*xfer*'s popup, opened from the side the money leaves."""
        drawn = self.client.get(
            f"/transfers/{xfer.id}/full-edit?leg_account_id={xfer.from_account_id}",
        )
        assert drawn.status_code == 200
        return drawn.get_data(as_text=True)


@dataclass(frozen=True)
class _Refused:
    """A press that is refused.

    Attributes:
        send: Sends it, with the headers given.
        status: What the door answers with.
        says: Words of the reason.
    """

    send: Callable[[dict | None], TestResponse]
    status: int
    says: str


def _a_name_too_long(budget: _Budget) -> _Refused:
    """The Save of a bill whose name is longer than a name may be."""
    save = press(bills_popup(budget.client, budget.bill()), "Save", name="W" * 201)
    return _Refused(lambda headers: save.send(budget.client, headers), 422, "name:")


def _a_paid_bill_cancelled(budget: _Budget) -> _Refused:
    """A paid bill sent Cancelled, as a popup drawn before it was paid would."""
    row = budget.bill()
    paid(row)
    db.session.commit()
    door, cancelled = f"/transactions/{row.id}", ref_cache.status_id(StatusEnum.CANCELLED)
    return _Refused(
        lambda headers: budget.client.patch(
            door, data={"status_id": str(cancelled)}, headers=headers,
        ),
        400, "undo the payment first",
    )


def _a_bill_changed_since(budget: _Budget) -> _Refused:
    """Paid at ``$64.12`` in a popup drawn before the bill's notes were changed."""
    row = budget.bill()
    stale = press(bills_popup(budget.client, row), "Paid", estimated_amount="64.12")
    other = press(bills_popup(budget.client, row), "Save", notes="Meter read")
    assert other.send(budget.client).status_code == 200
    return _Refused(
        lambda headers: stale.send(budget.client, headers), 409, CHANGED_ELSEWHERE_MSG,
    )


def _a_bills_item_changed_since(budget: _Budget) -> _Refused:
    """A Save in a popup drawn before the bill's own item was renamed.

    The row's counter is put back, so the item's alone is behind.
    """
    row = budget.bill()
    stale = press(bills_popup(budget.client, row), "Save", estimated_amount="64.12")
    other = press(bills_popup(budget.client, row), "Save", name="Water and sewer")
    assert other.send(budget.client).status_code == 200
    db.session.expire_all()
    stale.posted["version_id"] = [str(row.version_id)]
    assert stale.posted["template_version_id"] != [str(row.template.version_id)]
    return _Refused(
        lambda headers: stale.send(budget.client, headers), 409, CHANGED_ELSEWHERE_MSG,
    )


def _a_bill_deleted_since(budget: _Budget) -> _Refused:
    """The Save of a one-time bill its delete has erased."""
    row = budget.bill()
    save = press(bills_popup(budget.client, row), "Save")
    assert budget.client.delete(f"/transactions/{row.id}").status_code == 200
    return _Refused(
        lambda headers: save.send(budget.client, headers), 404, ROW_NO_LONGER_EXISTS_MSG,
    )


def _a_bills_category_gone(budget: _Budget) -> _Refused:
    """A Save naming a category that is not there."""
    save = press(bills_popup(budget.client, budget.bill()), "Save")
    save.posted["category_id"] = [_NO_ROW]
    return _Refused(
        lambda headers: save.send(budget.client, headers), 404, PICK_NO_LONGER_EXISTS_MSG,
    )


def _an_envelope_with_a_purchase_cancelled(budget: _Budget) -> _Refused:
    """Cancel on an envelope that holds a purchase (step#6230)."""
    row = create_envelope_txn(
        budget.owner, db.session, budget.periods[_NOW], "Groceries", "200.00",
    )
    bought(row, Decimal("40.00"), display_today())
    db.session.commit()
    door = f"/transactions/{row.id}/cancel"
    return _Refused(
        lambda headers: budget.client.post(door, headers=headers),
        400, "Groceries holds 1 purchase",
    )


def _a_gone_bill_cancelled(budget: _Budget) -> _Refused:
    """Cancel on a bill that is not there."""
    return _Refused(
        lambda headers: budget.client.post(
            f"/transactions/{_NO_ROW}/cancel", headers=headers,
        ),
        404, ROW_NO_LONGER_EXISTS_MSG,
    )


def _a_gone_bill_deleted(budget: _Budget) -> _Refused:
    """Delete on a bill that is not there."""
    return _Refused(
        lambda headers: budget.client.delete(f"/transactions/{_NO_ROW}", headers=headers),
        404, ROW_NO_LONGER_EXISTS_MSG,
    )


def _a_delete_naming_no_purchase(budget: _Budget) -> _Refused:
    """Delete whose dialog names a purchase by no number."""
    door = f"/transactions/{budget.bill().id}?shown_purchases=x"
    return _Refused(
        lambda headers: budget.client.delete(door, headers=headers), 422, "shown_purchases",
    )


def _a_transfer_of_nothing(budget: _Budget) -> _Refused:
    """``$0.00`` typed over a transfer's ``$50.00``."""
    save = press(budget.transfers_popup(budget.transfer()), "Save", amount="0.00")
    return _Refused(
        lambda headers: save.send(budget.client, headers), 422, "Must be greater than 0",
    )


def _a_paid_transfer_cancelled(budget: _Budget) -> _Refused:
    """Cancel on a transfer paid since its popup was drawn."""
    xfer = budget.transfer()
    transferred(xfer)
    db.session.commit()
    door = f"/transfers/instance/{xfer.id}/cancel"
    return _Refused(
        lambda headers: budget.client.post(
            door, data={"leg_account_id": str(xfer.from_account_id)}, headers=headers,
        ),
        400, "Invalid transfer status transition",
    )


def _a_transfer_changed_since(budget: _Budget) -> _Refused:
    """Paid in a popup drawn before the transfer's notes were changed."""
    xfer = budget.transfer()
    stale = press(budget.transfers_popup(xfer), "Paid", amount="64.12")
    other = press(budget.transfers_popup(xfer), "Save", notes="Rent")
    assert other.send(budget.client).status_code == 200
    return _Refused(
        lambda headers: stale.send(budget.client, headers), 409, CHANGED_ELSEWHERE_MSG,
    )


def _a_transfer_deleted_since(budget: _Budget) -> _Refused:
    """The Save of a transfer that has been erased."""
    save = press(budget.transfers_popup(budget.transfer()), "Save")
    return _Refused(
        lambda headers: budget.client.patch(
            f"/transfers/instance/{_NO_ROW}", data=save.posted, headers=headers,
        ),
        404, TRANSFER_NO_LONGER_EXISTS_MSG,
    )


def _a_transfers_category_gone(budget: _Budget) -> _Refused:
    """A transfer's Save naming a category that is not there."""
    save = press(budget.transfers_popup(budget.transfer()), "Save")
    save.posted["category_id"] = [_NO_ROW]
    return _Refused(
        lambda headers: save.send(budget.client, headers), 404, PICK_NO_LONGER_EXISTS_MSG,
    )


def _a_transfers_paycheck_gone(budget: _Budget) -> _Refused:
    """A transfer's Save naming a paycheck that is not there, which its service refuses."""
    save = press(budget.transfers_popup(budget.transfer()), "Save")
    save.posted["pay_period_id"] = [_NO_ROW]
    return _Refused(
        lambda headers: save.send(budget.client, headers), 404, PICK_NO_LONGER_EXISTS_MSG,
    )


def _a_gone_transfer_cancelled(budget: _Budget) -> _Refused:
    """Cancel on a transfer that is not there."""
    return _Refused(
        lambda headers: budget.client.post(
            f"/transfers/instance/{_NO_ROW}/cancel", headers=headers,
        ),
        404, TRANSFER_NO_LONGER_EXISTS_MSG,
    )


def _an_archived_transfer_cancelled(budget: _Budget) -> _Refused:
    """Cancel on a transfer archived since its popup was drawn: its row is kept, deleted."""
    xfer = budget.transfer()
    transfer_service.delete_transfer(xfer.id, budget.owner["user"].id, soft=True)
    db.session.commit()
    return _Refused(
        lambda headers: budget.client.post(
            f"/transfers/instance/{xfer.id}/cancel", headers=headers,
        ),
        404, TRANSFER_NO_LONGER_EXISTS_MSG,
    )


_CASES = (
    _a_name_too_long,
    _a_paid_bill_cancelled,
    _a_bill_changed_since,
    _a_bills_item_changed_since,
    _a_bill_deleted_since,
    _a_bills_category_gone,
    _an_envelope_with_a_purchase_cancelled,
    _a_gone_bill_cancelled,
    _a_gone_bill_deleted,
    _a_delete_naming_no_purchase,
    _a_transfer_of_nothing,
    _a_paid_transfer_cancelled,
    _a_transfer_changed_since,
    _a_transfer_deleted_since,
    _a_transfers_category_gone,
    _a_transfers_paycheck_gone,
    _a_gone_transfer_cancelled,
    _an_archived_transfer_cancelled,
)


@pytest.fixture(name="budget")
def _budget(auth_client, seed_user, seed_periods_today) -> _Budget:
    """The owner's budget, signed in."""
    return _Budget(auth_client, seed_user, seed_periods_today)


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.__name__.strip("_"))
def test_a_refusal_is_said_where_the_popup_was_opened(budget, case):
    """The table's press is answered as it always was; the card's, at its popup's top."""
    refused = case(budget)

    table = refused.send(None)
    assert table.status_code == refused.status
    assert RETARGET_HEADER not in table.headers
    assert 'role="alert"' not in table.get_data(as_text=True)

    card = refused.send(_FROM_A_CARD)
    assert card.status_code == refused.status
    assert card.headers[DESIGNED_FRAGMENT_HEADER] == "1"
    assert card.headers[RETARGET_HEADER] == "#popup-refusal"
    assert card.headers[RESWAP_HEADER] == "innerHTML show:.txn-full-edit-content:top"
    assert "HX-Trigger" not in card.headers
    said = html.unescape(card.get_data(as_text=True))
    assert refused.says in said
    assert said.count('role="alert"') == 1
    assert "txn-c" not in said, "the banner alone, with no cell or card beside it"


def test_both_popups_draw_the_place_once(budget):
    """The answer is sent to an element each popup holds, planned or paid."""
    row, xfer = budget.bill(), budget.transfer()
    planned = (bills_popup(budget.client, row), budget.transfers_popup(xfer))
    paid(row)
    transferred(xfer)
    db.session.commit()
    done = (bills_popup(budget.client, row), budget.transfers_popup(xfer))

    for drawn in (*planned, *done):
        assert drawn.count('id="popup-refusal"') == 1


@pytest.mark.parametrize("headers, body", [
    ({}, "Not found"), (_FROM_A_CARD, ROW_NO_LONGER_EXISTS_MSG),
])
def test_a_page_out_of_date_with_no_popup_left_to_draw(app, headers, body):
    """An out-of-date press whose item is gone too: bare on a computer, said on a phone."""
    with app.test_request_context(headers=headers):
        answer = answer_refused_press(
            PageOutOfDate("The page is out of date."),
            Posted(shown=NOTHING_SHOWN, from_popover=True),
            redraw=lambda facts: None,
            refuse=lambda: pytest.fail("the door's own error is for other refusals"),
            gone_says=ROW_NO_LONGER_EXISTS_MSG,
        )
    assert answer[1] == 404
    assert body in answer[0]
