"""No delete takes away what money that moved rests on, and none takes the money with it.

The object layer is asked too: a cascade on a relationship would delete the money before the
database saw a plan holding any (rulings R-CC54, R-CC64).
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._events import bought, events_of
from tests._test_helpers import append_only_guard_lifted, constraint_name_from

from ._world import refused, write


class TestAPlan:
    """A bill, an envelope or a transfer money moved for."""

    @pytest.mark.parametrize("rule, statement", [
        (
            "fk_financial_event_shares_plan",
            "DELETE FROM budget.transactions WHERE id = :groceries",
        ),
        ("fk_financial_event_shares_plan", "DELETE FROM budget.transactions WHERE id = :rent"),
        ("fk_financial_events_transfer", "DELETE FROM budget.transfers WHERE id = :sent"),
    ])
    def test_it_is_not_deleted(self, world, rule, statement):
        """The bulk delete an account's, a paycheck's or a definition's door writes."""
        refused(world, rule, statement)

    @pytest.mark.parametrize("model, name, rule", [
        (Transaction, "groceries", "fk_financial_event_shares_plan"),
        (Transaction, "rent", "fk_financial_event_shares_plan"),
        (Transfer, "sent", "fk_financial_events_transfer"),
    ])
    def test_nor_through_the_object_layer(self, world, model, name, rule):
        """The unit of work deletes no money first, and leaves the refusal to the key."""
        held = events_of(db.session.get(model, world[name]))
        db.session.delete(db.session.get(model, world[name]))
        with pytest.raises(IntegrityError) as caught:
            db.session.commit()
        db.session.rollback()

        assert constraint_name_from(caught.value) == rule
        assert events_of(db.session.get(model, world[name])) == held

    def test_one_holding_none_goes(self, world):
        """CONTROL: the Phone bill and the transfer that wait."""
        write(
            world, "DELETE FROM budget.transactions WHERE id = :phone",
            "DELETE FROM budget.transfers WHERE id = :waiting",
        )

    def test_its_account_moves_and_its_money_stays_where_it_moved(self, world):
        """The Groceries planned on Savings now: the $25.00 still left Checking."""
        write(world, "UPDATE budget.transactions SET account_id = :savings WHERE id = :groceries")

        assert {one.side.account_id for one in events_of(
            db.session.get(Transaction, world["groceries"]),
        )} == {world["checking"]}


@pytest.mark.parametrize("said", ["in_balance", "after_balance"])
def test_a_typed_balance_that_had_it_or_had_not_is_not_deleted(world, said):
    """The $300.00 to Savings, in the $1,000.00 or not: a delete does not undo what he said.

    The history of typed balances is append-only, and that rule would refuse first, so it is
    lifted for the statement: what is graded is the key (``test_append_only.py`` has the other).
    """
    write(
        world,
        f"UPDATE budget.financial_event_sides SET {said}_id = :typed WHERE id = :sent_side",
    )
    with append_only_guard_lifted(db.session, "budget.account_anchor_history"):
        with pytest.raises(IntegrityError) as caught:
            db.session.execute(
                text("DELETE FROM budget.account_anchor_history WHERE id = :id"),
                {"id": world["typed"]},
            )
    db.session.rollback()

    assert constraint_name_from(caught.value) == f"fk_financial_event_sides_{said}"


def test_who_recorded_it_is_not_deleted(world, seed_companion):
    """A companion's $12.00 purchase is the owner's money, so deleting them does not take it."""
    bought(
        db.session.get(Transaction, world["groceries"]), Decimal("12.00"), world["day_2"],
        by=seed_companion["user"],
    )
    db.session.commit()

    refused(
        world | {"companion": seed_companion["user"].id}, "fk_financial_events_recorded_by",
        "DELETE FROM auth.users WHERE id = :companion",
    )
