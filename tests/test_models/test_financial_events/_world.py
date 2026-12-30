"""One owner's money that moved, of each kind, made by the app; and what refuses a write to it."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.financial_event import EventSide, FinancialEvent
from app.models.statement_match import StatementMatch
from tests._events import bought, paid, shown, transferred
from tests._ledger_rows import an_assertion
from tests._test_helpers import (
    constraint_name_from,
    create_account_of_type,
    create_envelope_txn,
    create_transfer,
    generate_row_of,
    make_expense_template,
)


def _plans(seed_user, savings):
    """Plan the owner's money for the pay period they stand in: two envelopes, two bills, and
    three transfers to *savings*, by the names :func:`a_world` gives them.
    """
    period = seed_user["bootstrap_period"]
    return {
        name: create_envelope_txn(seed_user, db.session, period, title, Decimal("200.00"))
        for name, title in (("groceries", "Groceries"), ("dining", "Dining out"))
    } | {
        name: generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="120.00", name=title, category_key="Rent",
            ),
            period,
        )
        for name, title in (("rent", "Rent"), ("phone", "Phone"))
    } | {
        name: create_transfer(
            seed_user, seed_user["account"], savings, period, amount=Decimal(amount),
        )
        for name, amount in (("sent", "300.00"), ("other", "40.00"), ("waiting", "70.00"))
    }


def _money(plans, day):
    """Record what moved for *plans* on each *day*, as :func:`a_world` tells it.

    Returns:
        The five events by name, each as the database holds it.
    """
    recorded = {
        "purchase": bought(
            plans["groceries"], Decimal("25.00"), day["day_2"], description="Kroger",
        ),
        "shown": bought(plans["groceries"], Decimal("10.00"), day["day_2"], description="Aldi"),
        "payment": paid(plans["rent"], on=day["day_3"]),
    }
    shown(recorded["shown"], Decimal("-10.00"), day["day_3"])
    for name in ("sent", "other"):
        transferred(plans[name], on=day["day_4"])
    return {
        name: db.session.query(FinancialEvent).filter(
            FinancialEvent.sides.any(EventSide.id == what.ref)
        ).one()
        for name, what in recorded.items()
    } | {name: plans[name].event for name in ("sent", "other")}


def a_world(seed_user, stranger):
    """Record money of each kind through the app's own doors, and say where each thing is.

    Everything is dated from the owner's first payday, day 0:

    * day 1, the balances typed: $1,000.00 for Checking, $500.00 for Savings;
    * day 2, a $25.00 purchase for Groceries on Checking, which no bank has shown, and a second
      of $10.00 the bank took on day 3, by its line;
    * day 3, the $120.00 Rent paid from Checking; the Phone bill waits;
    * day 4, $300.00 to Savings, Paid, and $40.00 the same way, Paid; a third waits.

    Args:
        seed_user: The owner's bundle.
        stranger: Another owner's.

    Returns:
        Each thing's id by a plain name, and each day, for a case's SQL to bind.
    """
    day = {
        f"day_{count}": seed_user["bootstrap_period"].start_date + timedelta(days=count)
        for count in range(6)
    }
    things = {
        "checking": seed_user["account"], "theirs": stranger["account"],
        "savings": create_account_of_type(seed_user, db.session, "Savings", "Rainy day"),
        "second": create_account_of_type(seed_user, db.session, "Checking", "Second checking"),
        "owner": seed_user["user"], "stranger": stranger["user"],
    }
    for name, figure, account in (
        ("typed", "1000.00", "checking"), ("typed_for_savings", "500.00", "savings"),
    ):
        things[name] = an_assertion(
            seed_user, observed_on=day["day_1"], balance=figure, account=things[account],
        )
    plans = _plans(seed_user, things["savings"])
    held = _money(plans, day)
    things["their_plan"] = create_envelope_txn(
        stranger, db.session, stranger["bootstrap_period"], "Theirs", Decimal("50.00"),
    )
    db.session.commit()

    for name, one in held.items():
        things |= {
            f"{name}_event": one, f"{name}_side": one.sides[0], f"{name}_share": one.shares[0],
        }
        if one.is_transfer:
            things[f"{name}_to_side"] = one.sides[1]
    things["match"] = db.session.get(StatementMatch, things["shown_side"].match_id)
    return {name: thing.id for name, thing in (things | plans).items()} | day | {
        "line": things["match"].bank_line_id,
        "projected": ref_cache.status_id(StatusEnum.PROJECTED),
        "cancelled": ref_cache.status_id(StatusEnum.CANCELLED),
        "paid": ref_cache.status_id(StatusEnum.DONE),
    }


def write(world, *statements):
    """Run *statements* around the app, in one save, and end it.

    Args:
        world: What :func:`a_world` answered; each statement binds the names it uses.
        *statements: The SQL.
    """
    for statement in statements:
        clause = text(statement)
        db.session.execute(clause, {
            name: world[name] for name in clause.compile().params
        })
    db.session.commit()


def refused(world, rule, *statements):
    """Expect *statements*, run in one save, to be refused by *rule* and to change nothing.

    A key may refuse as the statement runs or as the save ends: which is no part of what it says.

    Args:
        world: As :func:`write` takes it.
        rule: The name of the key, CHECK or trigger's rule that refuses.
        *statements: The SQL.
    """
    with pytest.raises(DBAPIError) as caught:
        write(world, *statements)
    db.session.rollback()
    assert constraint_name_from(caught.value) == rule, str(caught.value)
