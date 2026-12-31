"""``budget.financial_events.form_key``: one form records one event.

step#1038.  The key a form was drawn with is kept on the event it recorded, unique per owner, so
the database holds at most one event for a form.  The Redeem door looks the key up before it
writes (``tests/test_routes/test_card_cash_back_redeem.py``); these grade the backstop under it.
"""

from uuid import uuid4

import pytest

from app.extensions import db
from app.models.financial_event import FinancialEvent

from ._world import refused, write

_KEYED = "UPDATE budget.financial_events SET form_key = :key WHERE id = :{}"


def _keys_of(owner_id):
    """Every form's key an event of *owner_id*'s holds."""
    return [key for (key,) in db.session.query(FinancialEvent.form_key).filter(
        FinancialEvent.owner_id == owner_id, FinancialEvent.form_key.isnot(None),
    )]


def test_a_second_event_with_the_key_is_refused(world):
    """The same key twice for one owner."""
    world["key"] = uuid4()
    write(world, _KEYED.format("purchase_event"))

    refused(world, "uq_financial_events_owner_form_key", _KEYED.format("shown_event"))


def test_two_keys_and_no_key_are_as_many_events(world):
    """CONTROL: two forms, and three events no form of these recorded."""
    first, second = uuid4(), uuid4()
    write(world | {"key": first}, _KEYED.format("purchase_event"))
    write(world | {"key": second}, _KEYED.format("shown_event"))

    assert set(_keys_of(world["owner"])) == {first, second}
    assert db.session.query(FinancialEvent).filter_by(form_key=None).count() == 3


@pytest.mark.parametrize("whose", ["stranger", "owner"])
def test_the_key_is_held_per_owner(world, whose):
    """CONTROL: the same key for two owners is two events; for one, it is refused."""
    world |= {"key": uuid4(), "whose": world[whose]}
    write(world, _KEYED.format("purchase_event"))
    account, plan = (
        ("theirs", "their_plan") if whose == "stranger" else ("checking", "groceries")
    )
    another = f"""
        WITH made AS (
            INSERT INTO budget.financial_events
                   (owner_id, recorded_by_id, occurred_on, description, form_key)
            VALUES (:whose, :whose, :day_2, 'Kroger', :key) RETURNING id
        ), side AS (
            INSERT INTO budget.financial_event_sides (event_id, owner_id, account_id)
            SELECT id, :whose, :{account} FROM made
        )
        INSERT INTO budget.financial_event_shares
               (event_id, owner_id, transaction_id, amount, is_purchase)
        SELECT id, :whose, :{plan}, 5, TRUE FROM made
    """

    if whose == "owner":
        refused(world, "uq_financial_events_owner_form_key", another)
    else:
        write(world, another)
        assert _keys_of(world["stranger"]) == _keys_of(world["owner"]) == [world["key"]]
