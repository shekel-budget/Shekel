"""Migration ``e1098f65e4e1``: the database holds a paid plan to a payment, or a closing day.

step#6239, task#7735.  What the rule refuses is ``test_what_the_triggers_refuse``'s; here is that
the revision puts it on and takes it off, and refuses to put it on over a plan that breaks it.
"""

import pytest
from sqlalchemy import text

from app.extensions import db
from tests._empty import EMPTY_LIST
from tests._test_helpers import load_migration_module, run_migration_callable

from ._world import refused, write

_MIGRATION = load_migration_module("e1098f65e4e1_a_paid_plan_holds_a_payment.py")

_RULE = "ck_transactions_paid_holds_a_payment"

_PAID_WITH_NOTHING = "UPDATE budget.transactions SET status_id = :paid WHERE id = :phone"


def _down() -> None:
    """Take the rule off."""
    run_migration_callable(_MIGRATION.downgrade, db.session)


def _up() -> None:
    """Put it on."""
    run_migration_callable(_MIGRATION.upgrade, db.session)


def _installed() -> list[str]:
    """The rule's triggers and its function, in PostgreSQL's own words."""
    return list(db.session.scalars(text(
        "SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgname = :rule UNION ALL "
        "SELECT pg_get_functiondef(oid) FROM pg_proc "
        "WHERE proname = 'assert_paid_plan_holds_a_payment' ORDER BY 1"
    ), {"rule": _RULE}))


def test_down_takes_the_rule_off_and_up_puts_it_back(world):
    """Off, the Phone is marked paid with nothing paid; opened again, the rule goes back on."""
    before = _installed()
    assert len(before) == 3

    _down()
    assert _installed() == EMPTY_LIST
    write(world, _PAID_WITH_NOTHING)
    write(world, "UPDATE budget.transactions SET status_id = :projected WHERE id = :phone")
    _up()

    assert _installed() == before
    refused(world, _RULE, _PAID_WITH_NOTHING)


def test_up_refuses_a_plan_that_breaks_it(world):
    """It names the Phone, paid with no payment and no closing day, and installs nothing."""
    _down()
    write(world, _PAID_WITH_NOTHING)

    with pytest.raises(RuntimeError) as caught:
        _up()
    db.session.rollback()

    assert f"refuses: Phone ({world['phone']}) is paid, holds no payment" in str(caught.value)
    assert _installed() == EMPTY_LIST
