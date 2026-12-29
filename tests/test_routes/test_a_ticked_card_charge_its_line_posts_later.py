"""
Shekel Budget App -- a charge ticked on the card's list, then matched on the Reconcile page

step#6891's example, through the two forms its owner uses, each posting what the page drew.
$55.00 of Jan 18 on the card, its balance typed at $305.00 for Jan 20 and the $55.00 ticked on
the list that opens.  The card's file then has its line on Jan 22, matched on the Reconcile
page.  The card owes $305.00 from Jan 20 on, and *owed 305 + 55 = $360.00 from Jan 22 until
then*.
"""

import re
from datetime import date

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.services.balance_at import BalanceContext, cash_balance_at
from tests._card_charges import (
    only_purchase_on,
    pharmacy_put_on_the_card,
    plan_charge,
    swiped_from_checking,
)
from tests._card_terms import a_visa
from tests._events import BankDay, HowKnown
from tests._statement_forms import form_fields, reconcile_form_fields
from tests._statement_rows import a_bank_line, an_import
from tests._typed_balances import true_up_card


_JAN_18, _JAN_20, _JAN_21, _JAN_22, _JAN_23 = (
    date(2026, 1, day) for day in (18, 20, 21, 22, 23)
)


def _a_purchase(seed_user, seed_periods, card):
    """$55.00 bought on *card* from a checking envelope."""
    swiped_from_checking(seed_user, seed_periods, card, _JAN_18)


def _a_credit_row(seed_user, seed_periods, _card_it_goes_on):
    """A $55.00 row of checking's that Credit put on the card."""
    pharmacy_put_on_the_card(seed_user, seed_periods, _JAN_18)


def _a_bill(seed_user, seed_periods, card):
    """A $55.00 bill planned on *card*."""
    plan_charge(seed_user, card, seed_periods[1], "55.00", _JAN_18)


@pytest.mark.parametrize("charge,box", [
    (_a_purchase, "entry_ids"), (_a_credit_row, "entry_ids"), (_a_bill, "transaction_ids"),
], ids=["purchase", "credit_row", "bill"])
def test_it_is_owed_once(auth_client, seed_user, seed_periods, charge, box):
    """Ticked, then matched to its Jan 22 line: $305.00 owed on Jan 20, 21, 22 and 23."""
    card = a_visa(seed_user)
    charge(seed_user, seed_periods, card)
    true_up_card(card, "305.00", _JAN_20)

    listing = f"/accounts/{card.id}/reconcile"
    page = auth_client.get(listing).get_data(as_text=True)
    [offered] = re.findall(rf'name="{box}" value="(\d+)"', page)
    ticked = auth_client.post(listing, data=MultiDict([
        *form_fields(page, listing, attribute="hx-post"), (box, offered),
    ]))
    assert ticked.status_code == 200, ticked.data[:400]

    line = a_bank_line(
        seed_user, an_import(seed_user, account=card),
        amount="-55.00", posted_on=_JAN_22, description="PHARMACY",
    )
    db.session.commit()
    reconcile = f"/accounts/{card.id}/statements/reconcile"
    matched = auth_client.post(reconcile, data=MultiDict([
        *reconcile_form_fields(auth_client.get(reconcile).get_data(as_text=True)),
        ("ok", str(line.id)),
    ]))
    assert matched.status_code == 200, matched.data[:400]

    db.session.expire_all()
    assert only_purchase_on(card).side.bank_day == BankDay(_JAN_22, HowKnown.BANK)
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)
    assert [
        str(-cash_balance_at(card, ctx, day)) for day in (_JAN_20, _JAN_21, _JAN_22, _JAN_23)
    ] == ["305.00"] * 4
