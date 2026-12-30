"""
Shekel Budget App -- migration ``c7d41f0a9b36``: an item says whether its owner pays it by hand

step#7066, task#7635.  What is pinned, on this test's own clone, for each of the two tables:

* the DOWNGRADE drops the column and moves nothing else on a row;
* the UPGRADE puts it back, NOT NULL and no on every item, the one that said yes included.
"""

import pytest

from app.extensions import db
from tests._test_helpers import load_migration_module
from tests.test_models._an_answer_on_both_kinds_of_item import (
    ITEM_TABLES,
    a_bill_and_a_transfer,
    goes_down_and_up_at_no,
)

_MIGRATION = load_migration_module(
    "c7d41f0a9b36_an_item_says_whether_its_owner_pays_it_by_hand.py",
)


@pytest.mark.parametrize("table", ITEM_TABLES)
def test_down_and_up_again(table, seed_user):
    """A ticked item goes down with no answer and comes up at no, like every other."""
    for item in a_bill_and_a_transfer(seed_user):
        item.paid_by_hand = True
    db.session.commit()
    goes_down_and_up_at_no(_MIGRATION, table, "paid_by_hand")


@pytest.mark.usefixtures("seed_periods")
def test_an_item_nobody_has_ticked_is_not_paid_by_hand(seed_user):
    """Both kinds are born at no where their maker says nothing of it."""
    items = a_bill_and_a_transfer(seed_user)
    assert [item.paid_by_hand for item in items] == [False, False]
