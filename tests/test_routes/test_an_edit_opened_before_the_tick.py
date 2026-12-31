"""A purchase's edit form opened before it was ticked is refused, and the tick stands.

Plan step **step#6235**.  Reconcile stored its tick in one bulk update, which left the
purchase's version where it was.  *The failing control* is that tree: the form saved, its
"Posted" box still blank as it was drawn, and the blank box wiped the tick's day and the
balance it named.  Nothing said so.
"""

from datetime import timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.utils.dates import display_today
from tests._events import bought, purchases_of
from tests._statement_forms import form_fields
from tests._test_helpers import one_off_row_of


def _edit_form(client, row, purchase):
    """The edit form of *purchase* as the list draws it: its address, and what it posts."""
    door = f"/transactions/{row.id}/entries/{purchase.ref}"
    page = client.get(f"/transactions/{row.id}/entries", query_string={"editing": purchase.ref})
    assert page.status_code == 200
    held = form_fields(page.get_data(as_text=True), door, attribute="hx-patch")
    assert held, "fixture: the list draws the form"
    return door, dict(held)


def test_the_form_is_refused_and_the_tick_stands(auth_client, seed_user):
    """$106.86 at Kroger: its form opened, the purchase ticked in another tab, the form saved."""
    envelope = one_off_row_of(
        seed_user["bootstrap_period"], name="Groceries", amount=Decimal("500.00"),
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE), is_envelope=True,
    )
    kroger = bought(
        envelope, Decimal("106.86"), display_today() - timedelta(days=1), description="Kroger",
    )
    db.session.commit()
    checking = seed_user["account"].id
    typed = auth_client.patch(f"/accounts/{checking}/true-up", data={"anchor_balance": "4537.66"})
    assert typed.status_code == 200
    door, held = _edit_form(auth_client, envelope, kroger)

    ticked = auth_client.post(
        f"/accounts/{checking}/reconcile", data={"entry_ids": [str(kroger.ref)]},
    )
    assert ticked.status_code == 200
    db.session.expire_all()
    (as_ticked,) = purchases_of(envelope)
    assert as_ticked.side.in_balance_id is not None, "fixture: the tick landed"

    refused = auth_client.patch(door, data={**held, "description": "Kroger Fuel"})

    assert refused.status_code == 409
    assert "This purchase was changed after this page was drawn, so nothing was saved." in (
        refused.get_data(as_text=True)
    )
    db.session.expire_all()
    assert purchases_of(envelope) == (as_ticked,)
