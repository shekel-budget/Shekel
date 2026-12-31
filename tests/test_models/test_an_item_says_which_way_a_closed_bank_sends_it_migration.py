"""
Shekel Budget App -- migration ``8b2d5f7a1c64``: an item says which way a closed bank sends it

step#1253, task#7751.  What is pinned, on this test's own clone, for each of the two tables:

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
    "8b2d5f7a1c64_an_item_says_which_way_a_closed_bank_sends_it.py",
)


@pytest.mark.usefixtures("seed_periods")
def test_an_item_whose_maker_says_nothing_goes_after(seed_user):
    """Both kinds start at the business day after (ruling#7743)."""
    items = a_bill_and_a_transfer(seed_user)
    assert [item.business_day_before for item in items] == [False, False]


@pytest.mark.parametrize("table", ITEM_TABLES)
def test_down_and_up_again(table, seed_user):
    """One that goes the day before goes down with no answer and comes up going after."""
    for item in a_bill_and_a_transfer(seed_user):
        item.business_day_before = True
    db.session.commit()
    goes_down_and_up_at_no(_MIGRATION, table, "business_day_before")
