"""A purchase's edit form that moves the day it was made and the day it posted, in one save.

Plan step **step#6235**.  Each day is written by its own act of the writer, and the database
refuses a purchase that posted before it was made.  So the two are stored together: a bank day
of the 18th beside a purchase re-dated to the 20th is refused, though the save that says the
20th says the 22nd too.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.utils.dates import display_today
from tests._events import bought, purchases_of
from tests._test_helpers import one_off_row_of
from tests.test_routes._statement_forms import form_fields


def _ago(days):
    """The day *days* before today; ``None`` for a day not given."""
    return None if days is None else display_today() - timedelta(days=days)


@pytest.mark.parametrize("held,typed", [
    ((20, 18), (10, 8)), ((10, 8), (20, 18)), ((20, 18), (10, None)), ((20, None), (10, 8)),
], ids=["both later", "both earlier", "later and not posted", "later and now posted"])
def test_both_are_stored(auth_client, seed_user, held, typed):
    """$40.00 of groceries, its two days as held and then as typed, in days before today."""
    envelope = one_off_row_of(
        seed_user["bootstrap_period"], name="Groceries", amount=Decimal("500.00"),
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE), is_envelope=True,
    )
    purchase = bought(envelope, Decimal("40.00"), _ago(held[0]), bank_day=_ago(held[1]))
    db.session.commit()
    door = f"/transactions/{envelope.id}/entries/{purchase.ref}?host="
    page = auth_client.get(
        f"/transactions/{envelope.id}/entries", query_string={"editing": purchase.ref},
    )
    fields = dict(form_fields(page.get_data(as_text=True), door, attribute="hx-patch"))
    assert {"purchased_on", "settled_on"} <= fields.keys(), "fixture: the form asks both days"

    made, posted = _ago(typed[0]), _ago(typed[1])
    saved = auth_client.patch(door, data={
        **fields, "purchased_on": made.isoformat(),
        "settled_on": "" if posted is None else posted.isoformat(),
    })

    assert saved.status_code == 200
    db.session.expire_all()
    (now,) = purchases_of(envelope)
    assert now.happened_on == made
    assert (now.side.bank_day and now.side.bank_day.day) == posted
