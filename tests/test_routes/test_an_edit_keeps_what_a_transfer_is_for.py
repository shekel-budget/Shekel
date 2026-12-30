"""A repeating transfer's edit keeps the goals it is for, unless it sends the money elsewhere.

step#7072's task#7660.  $250.00 on the 8th of each month from Jan 8 into Savings, $50.00 of it for
Homeschool; paydays are every second Friday from Nov 28, 2025, and today is Jan 10.
"""

from datetime import date

import pytest

from app.extensions import db
from app.services.definition_goals import goals_of
from app.services.goal_splits import SideGoals
from app.utils.by_day import ByDay
from tests._definition_edits import as_flashed, save_edit
from tests._goal_splits import a_named_goal, a_split
from tests._held_clock import signed_in_on
from tests._recurring_items import empty_savings, recurring_item, row_answering
from tests._test_helpers import rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY

_JAN_8, _FEB_8, _APR_8 = date(2026, 1, 8), date(2026, 2, 8), date(2026, 4, 8)


@pytest.fixture(name="house")
def _house(seed_user):
    """Another savings account, made before the clock is held."""
    return empty_savings(seed_user, "House fund")


@pytest.fixture(name="put_by")
def _put_by(auth_client, seed_user, house):
    """The repeat, it and each of its transfers for the same goals."""
    assert house
    rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)
    repeat = recurring_item(seed_user, "transfer", MONTHLY, _JAN_8, "250.00")
    savings = repeat.newest_to_account
    split = a_split(savings, (a_named_goal(savings, "Homeschool"), "50.00"))
    for named in (repeat, *(row_answering(repeat, day) for day in (_JAN_8, _FEB_8, _APR_8))):
        named.to_goal_split_id = split.id
    db.session.commit()
    with signed_in_on(auth_client, date(2026, 1, 10)):
        yield repeat


def _named(repeat):
    """What January's, February's and April's transfers are for."""
    return [row_answering(repeat, day).to_goal_split_id for day in (_JAN_8, _FEB_8, _APR_8)]


def test_a_rename_keeps_them(auth_client, put_by):
    """A page naming no goal says nothing of them."""
    split_id = put_by.to_goal_split_id

    page = save_edit(auth_client, put_by, name="Put by")

    assert as_flashed("Recurring transfer 'Put by' updated.").decode() in page
    assert goals_of(put_by) == ByDay(SideGoals(to_goal_split_id=split_id))
    assert _named(put_by) == [split_id] * 3


def test_sent_to_another_account_they_go(auth_client, put_by, house):
    """The house fund's goals are not Savings': each transfer moves there for none of them."""
    save_edit(auth_client, put_by, to_account_id=str(house.id))

    assert row_answering(put_by, _FEB_8).to_account_id == house.id
    assert goals_of(put_by) == ByDay(SideGoals())
    assert _named(put_by) == [None] * 3


def test_sent_there_from_a_later_day_they_stay_until_it(auth_client, put_by, house):
    """From Mar 1: February's is in Savings for Homeschool still, and April's has moved."""
    split_id = put_by.to_goal_split_id

    save_edit(
        auth_client, put_by, to_account_id=str(house.id), effective_from="2026-03-01",
    )

    assert goals_of(put_by) == ByDay(
        SideGoals(), ((date(2026, 2, 28), SideGoals(to_goal_split_id=split_id)),),
    )
    assert _named(put_by) == [split_id, split_id, None]
