"""A row with a typed amount is asked of its item too, and a set of them reads the items once.

No item prices such a row, so its amount alone reads none
(``test_the_door_loads_what_it_prices``).  What is left of it asks the item one thing, whether
one-time expenses come out of the row (step#6129), and so does what an envelope carries on.
Each row here is of an item of its own, which is what reading them one by one would cost.
"""

from decimal import Decimal

import pytest
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.cash_ledger import (
    amounts_by_key,
    money_by_key,
    planned_deltas,
    whole_amounts_by_key,
)
from app.services.money_moved import recorded_load
from tests._carried_envelopes import envelope_item
from tests._test_helpers import generate_row_of, repriced_by_the_owner

from ._helpers import _basis_for, _loaded
from .test_the_door_loads_what_it_prices import _statements_for

#: The loader re-selects the rows with their items, in two statements for any number of them.
_ROWS_AND_ITEMS = ["budget.transactions", "budget.transaction_templates"]


def _typed(seed_user, period, number):
    """A row of item *number*, its amount typed on it."""
    row = generate_row_of(envelope_item(seed_user, name=f"Envelope {number}"), period)
    repriced_by_the_owner(row, "80.00")
    return row


def _read(door, ids, basis):
    """The tables *door* reads to price the rows *ids*, each holding all it needs but its item.

    A row missing anything else is read again with all it could need, its item among it.
    """
    rows = _loaded(
        Transaction, ids, recorded_load(),
        selectinload(Transaction.carried_from).options(
            recorded_load(), selectinload(Transaction.carried_from),
        ),
    )
    return _statements_for(door, rows, basis, expired=False)


@pytest.mark.parametrize("door", [
    money_by_key, planned_deltas, whole_amounts_by_key,
    transaction_service.settle_amounts_by_key,
])
def test_for_what_is_left_of_each(seed_user, seed_periods, door):
    """Ten rows of ten items read what one does, the items among it."""
    ids = [
        _typed(seed_user, period, number).id
        for number, period in enumerate(seed_periods)
    ]
    db.session.commit()
    basis = _basis_for(seed_user)

    one, ten = (_read(door, some, basis) for some in (ids[:1], ids))

    assert ten == one == _ROWS_AND_ITEMS


def test_for_what_an_envelope_carries_into_each(seed_user, seed_periods):
    """Four envelopes carried into four rows read what one does: 80 + 80 = $160.00 each."""
    ids = []
    for number in range(4):
        item = envelope_item(seed_user, name=f"Envelope {number}")
        source, target = (generate_row_of(item, period) for period in seed_periods[:2])
        for row in (source, target):
            repriced_by_the_owner(row, "80.00")
        transaction_service.settle_from_entries(source, rolled_into=target)
        ids.append(target.id)
    db.session.commit()
    basis = _basis_for(seed_user)

    one, four = (_read(amounts_by_key, some, basis) for some in (ids[:1], ids))

    assert four == one == _ROWS_AND_ITEMS
    assert set(amounts_by_key(_loaded(Transaction, ids), basis).values()) == {
        Decimal("160.00"),
    }
