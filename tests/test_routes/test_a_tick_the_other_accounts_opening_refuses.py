"""
Shekel Budget App -- a tick refused by the OTHER account's opening says whose, and which payment

Step#4601, its task#7047 and the Decision of 2026-12-25 for it (finding#3050).  A tick
settles a transfer on both its accounts on the payment's own day (**ruling#3046**), so one
ticked on a card's list can be refused by the opening of the account that paid it.  The
refusal said "this account's books" on the card's list and named no payment, while every
row ticked beside it was refused too.

An unpaid payment may keep such a date: it is an overdue one, still to be made.  Paid records
it today, and a tick on the paying account's own list records that side on its statement's
day, so both still save.

**The money.**  Second Checking's books open Jan 10 holding $1,000.00.  A $200.00 payment from
it into the Visa is dated Jan 5 by its popover, beside a $50.00 bill on the Visa dated Jan 22.
Today is Jan 22, and the Visa's balance is typed for that day.
"""

import html
import re
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transfer_service
from tests._events import events_of
from tests._test_helpers import create_account_of_type, restate_account_opening
from tests.test_routes._not_in_the_balance import not_in_it, says_it_is_not_in
from tests.test_routes.test_card_repeating_row_moved import _save
from tests.test_routes.test_card_row_with_no_date import _add_bill, _held_at
from tests.test_routes.test_cc5_4a5c_reconcile_panel import _panel, _payload, _post
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _card

_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)


# Asked for ahead of the signed-in client: a sign-in followed by a move of the clock ends it.
pytestmark = pytest.mark.usefixtures("on_jan_22")


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck."""
    with _held_at(_JAN_22):
        yield


@pytest.fixture(name="second")
def _second(request, seed_user):
    """Second Checking, its books opening Jan 10."""
    request.getfixturevalue("seed_periods")
    account = create_account_of_type(
        seed_user, db.session, "Checking", "Second Checking",
        anchor_balance=Decimal("1000.00"), observed_on=_JAN_10,
    )
    # The helper opens an account's books before every row unless told the day.
    restate_account_opening(db.session, account, _JAN_10)
    db.session.commit()
    return account


@pytest.fixture(name="card")
def _the_card(request, seed_user):
    """The Visa, owing nothing."""
    request.getfixturevalue("second")
    card = _card(seed_user)
    db.session.commit()
    return card


@pytest.fixture(name="payment")
def _payment(auth_client, second, card, seed_user, seed_periods):
    """$200.00 from Second Checking into the Visa, dated Jan 5 by its popover."""
    transfer = transfer_service.create_transfer(transfer_service.TransferSpec(
        user_id=seed_user["user"].id,
        from_account_id=second.id,
        to_account_id=card.id,
        pay_period_id=seed_periods[1].id,
        scenario_id=seed_user["scenario"].id,
        amount_ownership=AmountOwnership.own(Decimal("200.00")),
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        category_id=seed_user["categories"]["Rent"].id,
        name="Extra to the Visa",
        due_date=_JAN_21,
    ))
    db.session.commit()
    response = _save(auth_client, transfer, due_date=_JAN_5.isoformat())
    assert response.status_code == 200, response.data[:400]
    return transfer


def _tick_all(client, account, **said):
    """Tick everything *account*'s reconcile list offers, *said* chosen; what it answered."""
    body = _panel(client, account.id)
    offered = re.findall(
        r'<input[^>]*name="(transaction_ids|transfer_ids)"[^>]*value="(\d+)"', body,
    )
    payload = _payload(body, offered)
    payload.update(said)
    return offered, _post(client, account.id, payload)


def _is_paid(model, row_id):
    """Whether the stored row or transfer is Paid."""
    db.session.expire_all()
    return db.session.get(model, row_id).status_id == ref_cache.status_id(StatusEnum.DONE)


def test_the_cards_list_names_the_account_and_the_payment(
    auth_client, seed_user, seed_periods, card, payment,
):
    """The $50.00 bill ticked beside it is not saved either, and the words say so."""
    bill = _add_bill(auth_client, seed_user, card, seed_periods[1])
    _true_up(card, "50.00", _JAN_22)

    offered, response = _tick_all(auth_client, card)

    assert sorted(name for name, _ in offered) == ["transaction_ids", "transfer_ids"]
    assert response.status_code == 400
    assert (
        "Money cannot have moved on 2026-01-05: Second Checking's books open on "
        "2026-01-10 with $1,000.00, and that figure is the closing balance for its "
        "own day -- so anything that moved by then is already inside it.  Date it after "
        "2026-01-10, or restate that opening to an earlier day if the records really do "
        "start before it.  The payment is Extra to the Visa.  Nothing was saved."
    ) in html.unescape(response.data.decode())
    assert not _is_paid(Transaction, bill.id)
    assert not _is_paid(Transfer, payment.id)
    assert not events_of(bill)


def test_dated_after_that_day_the_same_ticks_save(
    auth_client, seed_user, seed_periods, card, payment,
):
    """What the words say to do is what works: dated Jan 11, both ticks are kept."""
    bill = _add_bill(auth_client, seed_user, card, seed_periods[1])
    _true_up(card, "50.00", _JAN_22)
    assert _save(auth_client, payment, due_date="2026-01-11").status_code == 200

    _, response = _tick_all(auth_client, card)

    assert response.status_code == 200, response.data[:400]
    assert _is_paid(Transaction, bill.id)
    assert _is_paid(Transfer, payment.id)


def test_paid_still_records_it_today(auth_client, payment):
    """Marked Paid, the money leaves Second Checking today, Jan 22."""
    says_it_is_not_in(auth_client, payment)
    response = auth_client.post(f"/transfers/instance/{payment.id}/mark-done")

    assert response.status_code == 200, response.data[:400]
    assert _is_paid(Transfer, payment.id)


def test_the_paying_accounts_own_list_still_records_it(auth_client, second, payment):
    """Ticked on Second Checking's list it settles there by that statement's day."""
    _true_up(second, "-800.00", _JAN_21)

    offered, response = _tick_all(auth_client, second, **{
        f"transfer_balance_answer-{payment.id}": not_in_it(payment)["balance_answer"],
    })

    assert offered == [("transfer_ids", str(payment.id))]
    assert response.status_code == 200, response.data[:400]
    assert _is_paid(Transfer, payment.id)
