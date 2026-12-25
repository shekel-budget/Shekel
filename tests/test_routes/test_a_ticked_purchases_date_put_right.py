"""
Shekel Budget App -- putting a ticked card purchase's date right moves its posted day

Step#4601, its task#7048 and the Decision of 2026-12-25 for it (finding#3043).  A tick on a
card's list records the purchase's own date as the day it posted, so a date corrected later
left the old day behind and the purchase on the wrong statement.  The day moves with the date
now, and the tick stays: it says which balance typed holds the purchase (**ruling#5060**),
and without it a balance typed earlier could take the purchase in.

**The money unless a case says otherwise.**  The Visa's books open Jan 1; it closes on the 5th
and is due the 27th, and its payment pays each statement in full.  $800.00 bought Jan 6 under
a $900.00 envelope on checking, the Visa's balance typed at $800.00 for Jan 20 and the purchase
ticked on it.  Today is Jan 22.
"""

import html
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from tests._cards import tick_the_purchases
from tests._events import event, matched
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_bill_counts_from_its_date import _envelope, _swipe
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _scheduled,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card, _price

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line as the app does (``tests._matched_payment``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    an_import,
)

_ZERO = Decimal("0.00")
_OWED = Decimal("-800.00")
_JAN_3 = date(2026, 1, 3)
_JAN_4 = date(2026, 1, 4)
_JAN_5 = date(2026, 1, 5)
_JAN_6 = date(2026, 1, 6)
_JAN_8 = date(2026, 1, 8)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_27 = date(2026, 1, 27)
_FEB_27 = date(2026, 2, 27)

# Asked for ahead of the signed-in client: a sign-in followed by a move of the clock ends it.
pytestmark = pytest.mark.usefixtures("on_jan_22")


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22."""
    with _held_at(_JAN_22):
        yield


@pytest.fixture(name="card")
def _the_card(on_jan_22, seed_user, seed_periods):
    """The Visa, $800.00 on it from Jan 6 under a checking envelope, nothing ticked."""
    del on_jan_22
    card = _card(seed_user)
    row = _envelope(seed_user, seed_periods[0], "900.00")
    _swipe(seed_user, row, card, "800.00", _JAN_6)
    return card


@pytest.fixture(name="payment")
def _payment(card, seed_user):
    """The payment on each due date, of what the statement asks."""
    return _scheduled(seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE)


def _ticked(card):
    """Type $800.00 for Jan 20 and tick the purchase on it."""
    _true_up(card, "800.00", _JAN_20)
    tick_the_purchases(card)


def _stored(card):
    """The one purchase on *card*, read back."""
    db.session.expire_all()
    return db.session.query(TransactionEntry).filter_by(account_id=card.id).one()


def _put_right(client, card, **typed):
    """Save the purchase's edit form as drawn, with *typed* over it.

    Its CC tick posts ``true`` and the hidden ``false`` behind it, as a browser sends them.
    """
    entry = _stored(card)
    action = f"/transactions/{entry.transaction_id}/entries/{entry.id}?host="
    page = client.get(f"/transactions/{entry.transaction_id}/entries?editing={entry.id}")
    posted = MultiDict(form_fields(page.data.decode(), action, attribute="hx-patch"))
    for name, value in typed.items():
        posted[name] = value
    return client.patch(action, data=posted)


def test_an_earlier_date_moves_it_to_the_statement_it_was_on(
    auth_client, seed_user, card, payment,
):
    """finding#3043: put right to Jan 4 it is on the statement that closed Jan 5.

    Jan 27 pays that statement's $800.00 and Feb 27 pays nothing.  Left posted Jan 6 the
    card read $0.00 at the end of Jan 5, Jan 27 asked $0.00 and Feb 27 $800.00.
    """
    _ticked(card)
    tick = _stored(card).reconciled_by_id

    response = _put_right(auth_client, card, purchased_on=_JAN_4.isoformat())

    assert response.status_code == 200, response.data[:400]
    entry = _stored(card)
    assert (entry.purchased_on, entry.settled_on) == (_JAN_4, _JAN_4)
    assert tick is not None and entry.reconciled_by_id == tick
    assert [_balances(seed_user, card, _JAN_22, day)[1] for day in (_JAN_3, _JAN_5, _JAN_20)] == (
        [_ZERO, _OWED, _OWED]
    )
    assert _price(payment, _JAN_27, _JAN_22) == Decimal("800.00")
    assert _price(payment, _FEB_27, _JAN_22) == _ZERO


def test_it_reads_as_one_never_ticked_does(auth_client, seed_user, card, payment):
    """The control: with no balance typed and no tick, the same correction asks the same."""
    response = _put_right(auth_client, card, purchased_on=_JAN_4.isoformat())

    assert response.status_code == 200, response.data[:400]
    assert _stored(card).settled_on is None
    assert _balances(seed_user, card, _JAN_22, _JAN_5)[1] == _OWED
    assert _price(payment, _JAN_27, _JAN_22) == Decimal("800.00")
    assert _price(payment, _FEB_27, _JAN_22) == _ZERO


def test_a_later_date_moves_it_too(auth_client, seed_user, card):
    """Jan 8 is saved, where the day left behind refused it: $0.00 owed Jan 6, $800.00 Jan 8."""
    _ticked(card)

    response = _put_right(auth_client, card, purchased_on=_JAN_8.isoformat())

    assert response.status_code == 200, response.data[:400]
    entry = _stored(card)
    assert (entry.purchased_on, entry.settled_on) == (_JAN_8, _JAN_8)
    assert entry.reconciled_by_id is not None
    assert _balances(seed_user, card, _JAN_22, _JAN_6)[1] == _ZERO
    assert _balances(seed_user, card, _JAN_22, _JAN_8)[1] == _OWED


def test_an_earlier_balance_does_not_take_it_in(auth_client, seed_user, card):
    """$0.00 typed for Jan 5 left it out, and still does once it is dated Jan 4.

    Ticked on Jan 20's $800.00 it is on top of Jan 5's $0.00: the card owes $800.00 on Jan 5.
    Its tick dropped, the day alone would place it inside the $0.00.
    """
    _true_up(card, "0.00", _JAN_5)
    _ticked(card)

    response = _put_right(auth_client, card, purchased_on=_JAN_4.isoformat())

    assert response.status_code == 200, response.data[:400]
    assert _balances(seed_user, card, _JAN_22, _JAN_5)[1] == _OWED
    assert _balances(seed_user, card, _JAN_22, _JAN_20)[1] == _OWED


def test_a_date_after_the_balance_it_is_ticked_on_is_refused(auth_client, card):
    """Bought Jan 21 it cannot be in the balance of Jan 20, so the two dates are named."""
    _ticked(card)

    response = _put_right(auth_client, card, purchased_on=_JAN_21.isoformat())

    assert response.status_code == 400
    assert "2026-01-06 is earlier than the purchase date (2026-01-21)" in html.unescape(
        response.data.decode(),
    )
    entry = _stored(card)
    assert (entry.purchased_on, entry.settled_on) == (_JAN_6, _JAN_6)
    assert entry.reconciled_by_id is not None


def test_a_date_by_the_opening_is_posted_the_day_after_it(auth_client, card):
    """The books open Jan 1: a purchase made by then counts from Jan 2, ticked or not."""
    _ticked(card)

    response = _put_right(auth_client, card, purchased_on="2025-12-30")

    assert response.status_code == 200, response.data[:400]
    entry = _stored(card)
    assert (entry.purchased_on, entry.settled_on) == (date(2025, 12, 30), date(2026, 1, 2))


def test_a_day_the_bank_showed_stays(auth_client, seed_user, card):
    """The card's own line posted it Jan 6 after the tick: dated Jan 4, it still posted Jan 6.

    The day is the bank's word though it is the date's own day, and the tick stands beside it.
    """
    _ticked(card)
    line = a_bank_line(
        seed_user, an_import(seed_user, account=card),
        amount="-800.00", posted_on=_JAN_6, description="KROGER",
    )
    db.session.commit()
    matched(line, event(_stored(card).id))
    db.session.commit()
    shown = _stored(card)
    assert (shown.settled_on, shown.reconciled_by_id is not None) == (_JAN_6, True)

    response = _put_right(auth_client, card, purchased_on=_JAN_4.isoformat())

    assert response.status_code == 200, response.data[:400]
    entry = _stored(card)
    assert (entry.purchased_on, entry.settled_on) == (_JAN_4, _JAN_6)
    assert entry.settled_day_basis_id == shown.settled_day_basis_id
    assert _balances(seed_user, card, _JAN_22, _JAN_5)[1] == _ZERO


def test_a_posted_day_typed_apart_from_the_date_stays(auth_client, card):
    """Posted Jan 8 on his word, then the date put right to Jan 4: still posted Jan 8."""
    _ticked(card)
    typed = _put_right(auth_client, card, settled_on=_JAN_8.isoformat())
    assert typed.status_code == 200, typed.data[:400]

    response = _put_right(auth_client, card, purchased_on=_JAN_4.isoformat())

    assert response.status_code == 200, response.data[:400]
    entry = _stored(card)
    assert (entry.purchased_on, entry.settled_on) == (_JAN_4, _JAN_8)


def test_a_posted_day_typed_in_the_same_save_is_kept_and_drops_the_tick(auth_client, card):
    """Jan 4 and Posted Jan 5 typed together: his day stands, and nobody saw it on Jan 20."""
    _ticked(card)

    response = _put_right(
        auth_client, card, purchased_on=_JAN_4.isoformat(), settled_on=_JAN_5.isoformat(),
    )

    assert response.status_code == 200, response.data[:400]
    entry = _stored(card)
    assert (entry.settled_on, entry.reconciled_by_id) == (_JAN_5, None)


def test_a_save_that_leaves_the_date_alone_moves_nothing(auth_client, card):
    """Its name put right: the day and the tick are as they were."""
    _ticked(card)
    tick = _stored(card).reconciled_by_id

    response = _put_right(auth_client, card, description="Kroger fuel")

    assert response.status_code == 200, response.data[:400]
    entry = _stored(card)
    assert (entry.description, entry.settled_on) == ("Kroger fuel", _JAN_6)
    assert entry.reconciled_by_id == tick
