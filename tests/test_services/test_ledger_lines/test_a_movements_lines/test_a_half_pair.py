"""A transfer holding one side's record is refused by the keys its event has to each side.

The ledger read such a half into transit until step#6537.  Both sides of a transfer were paid on
one day, by the account the money left, so its two records are read together; and a state the
database refuses is tested as its refusal (ruling#926, class 2).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import constraint_name_from, create_settled_transfer


def test_a_transfer_keeps_both_its_sides_or_neither(seed_user, savings):
    """$100.00 from Checking to Savings, its record at Savings removed around the service.

    A record goes only with its event (R-CC54), so the side is removed by raw SQL, and the
    commit is refused.
    """
    transfer = create_settled_transfer(
        seed_user, seed_user["account"], savings,
        seed_user["bootstrap_period"], amount=Decimal("100.00"),
    )
    db.session.commit()
    db.session.execute(db.text(
        "DELETE FROM budget.financial_event_sides WHERE to_transfer_id = :t"
    ), {"t": transfer.id})

    with pytest.raises(IntegrityError) as caught:
        db.session.commit()

    db.session.rollback()
    assert constraint_name_from(caught.value) == "fk_financial_events_second_side"
