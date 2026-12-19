"""The Recurring and savings pages run no more statements for more definitions.

Plan step X-bp (plan#1045), task plan#2733: Review A of plan#2686, finding 2.
Both pages price every definition on the read pass's day through
``obligations_aggregator.todays_price`` (ruling plan#2693), which reads a
definition's price history (``amount_versions``) and whether it owns its price:
a transaction definition's salary link (``salary_profiles``), a transfer's
loan-payment settings (``settings``).  All three are lazy relationships, so a
query of definitions that does not load them with the rows costs the page
statements per definition, which no page did before X-bp read the price there.

The first case builds two of every definition the page prices, measures one GET,
adds six more of each and measures again: the count must not move.  The
definitions are one active expense on checking (the Recurring page's expense
section, the ``/savings`` emergency-fund floor), one active transfer from
checking into a goal's account (the transfer section, the floor and the goal's
monthly contribution) and one archived of each kind (the Archived drawer), so
every loader behind the two pages is measured.

**Since plan#4236 no loader on either page loads what pricing reads**: the
pages price their definitions as one set, and the amount model's definition
doors load what they price (ruling plan#4162).  The ``/savings`` goal cards
priced each goal's definitions apart until then, so a second case grows the
number of GOALS, each on an account of its own with a transfer into it, and
counts the statements on the tables pricing a definition reads.  Only those:
each goal's account costs the page its balance fold's statements whatever
pricing does (measured on c336fe18c, nine per account), which is not this
control's subject.
"""

import re
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.savings_goal import SavingsGoal
from app.services.cash_ledger._input_graph import DEFINITION, _relation_of
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    make_expense_template,
    make_transfer_template,
)

_TABLE_READ = re.compile(r"\bFROM ([a-z_]+\.[a-z_]+)")


def _add_definitions(seed_user, savings, first, count):
    """Add *count* of each definition the two pages price, numbered from *first*.

    Committed, so every instance is expired and the page loads it afresh.

    Args:
        seed_user: The ``seed_user`` fixture's dict.
        savings: The goal's account each transfer pays into.
        first: The number the first added definitions are named with.
        count: How many of each kind to add.
    """
    for number in range(first, first + count):
        make_expense_template(
            db.session, seed_user, amount="100.00", name=f"Bill {number}",
        )
        make_expense_template(
            db.session, seed_user, amount="100.00", is_active=False,
            name=f"Old Bill {number}",
        )
        for prefix, active in (("", True), ("Old ", False)):
            transfer = make_transfer_template(
                db.session, seed_user, savings, amount="50.00",
            )
            # The builder names every transfer "To Savings", which is unique
            # per owner, so each is renamed before the next is flushed.
            transfer.name = f"{prefix}To Savings {number}"
            transfer.is_active = active
            db.session.flush()
    db.session.commit()


def _statements_for(auth_client, path):
    """How many SQL statements one GET of *path* runs, the page rendered."""
    resp, statements = capture_sql_statements(lambda: auth_client.get(path))
    assert resp.status_code == 200, (path, resp.status_code)
    return len(statements)


@pytest.mark.usefixtures("seed_periods_today")
@pytest.mark.parametrize("path", ["/templates", "/savings"])
def test_the_page_runs_no_more_statements_for_more_definitions(
    app, auth_client, seed_user, path,
):
    """Two of each definition and eight of each: the same statement count."""
    with app.app_context():
        savings = create_savings_account(
            seed_user, db.session, "Goal Savings", Decimal("0.00"),
        )
        db.session.add(SavingsGoal(
            user_id=seed_user["user"].id,
            account_id=savings.id,
            name="Cushion",
            target_amount=Decimal("5000.00"),
        ))
        _add_definitions(seed_user, savings, first=1, count=2)
        # The first request's one-time reads (the session's user, the
        # reference caches) are not the page's, so neither count holds them.
        assert auth_client.get(path).status_code == 200

        two = _statements_for(auth_client, path)
        _add_definitions(seed_user, savings, first=3, count=6)
        eight = _statements_for(auth_client, path)

        assert eight == two, (
            f"{path} ran {two} statements with two of each definition and "
            f"{eight} with eight"
        )


def _add_goals(seed_user, funding, first, count):
    """Add *count* savings goals numbered from *first*, each on an account of its own.

    Each account has one active transfer paying into it from *funding*, which
    the goal's card prices for its monthly contribution.  **Not from
    checking**: the emergency-fund floor prices every active transfer out of
    checking, so it could load these before the cards ask and hide the
    cards' own cost.  From *funding*, the cards are the only reader that
    prices them.  Committed, so every instance is expired and the page loads
    it afresh.
    """
    for number in range(first, first + count):
        account = create_savings_account(
            seed_user, db.session, f"Goal Savings {number}", Decimal("0.00"),
        )
        db.session.add(SavingsGoal(
            user_id=seed_user["user"].id,
            account_id=account.id,
            name=f"Cushion {number}",
            target_amount=Decimal("5000.00"),
        ))
        transfer = make_transfer_template(
            db.session, seed_user, account, amount="50.00",
        )
        # Renamed before the next is flushed, for the reason _add_definitions
        # gives; paid from *funding* rather than the builder's checking.
        transfer.name = f"To Goal {number}"
        transfer.from_account_id = funding.id
        db.session.flush()
    db.session.commit()


def _pricing_tables():
    """The tables pricing a definition reads, off the declared graph.

    Each definition's own table and every table one of its inputs holds
    (:data:`~app.services.cash_ledger._input_graph.DEFINITION`), so an input added
    to the graph is counted here too.  Read at call time, because one input
    is a backref the mappers declare only once they are configured.
    """
    return {table.__table__.fullname for table in DEFINITION} | {
        _relation_of(node).property.mapper.local_table.fullname
        for inputs in DEFINITION.values() for node in inputs
    }


def _pricing_statements_for(auth_client, path):
    """How many of one GET's statements read a table pricing a definition reads."""
    resp, statements = capture_sql_statements(lambda: auth_client.get(path))
    assert resp.status_code == 200, (path, resp.status_code)
    tables = _pricing_tables()
    return sum(
        1 for text, _params in statements
        if (read := _TABLE_READ.search(text)) and read.group(1) in tables
    )


@pytest.mark.usefixtures("seed_periods_today")
def test_the_goal_cards_price_no_more_for_more_goals(
    app, auth_client, seed_user,
):
    """Two goals and eight: the same statements on the tables pricing reads.

    Every goal's definitions are priced in one set (plan#4236); a page that
    priced each goal's apart would read them again for each goal, since no
    loader loads them for it.  Measured with the grouped ask replaced by one
    ask per goal: 12 statements at two goals and 30 at eight, three a goal
    (the definitions, their settings rows and their price series).
    """
    with app.app_context():
        funding = create_savings_account(
            seed_user, db.session, "Funding", Decimal("10000.00"),
        )
        _add_goals(seed_user, funding, first=1, count=2)
        # The first request's one-time reads, as in the case above.
        assert auth_client.get("/savings").status_code == 200

        two = _pricing_statements_for(auth_client, "/savings")
        _add_goals(seed_user, funding, first=3, count=6)
        eight = _pricing_statements_for(auth_client, "/savings")

        assert two > 0, "the page read no table pricing reads: nothing measured"
        assert eight == two, (
            f"/savings ran {two} statements on the tables pricing reads with "
            f"two goals and {eight} with eight"
        )
