"""Repeating items whose rounds have come and gone, as a test of their budgets holds them
(step#7650).
"""

from decimal import Decimal

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum
from app.extensions import db
from app.services import transaction_service, transfer_service
from app.services.balance_at import BalanceContext
from app.services.budget_check import budget_check
from tests._cadences import EVERY_PERIOD
from tests._carried_envelopes import spend_on_payday
from tests._events import paid
from tests._test_helpers import (
    clear_the_schedule,
    generate_row_of,
    generate_transfer_of,
    make_cadence_rule,
    make_expense_template,
)


def a_budget(
    seed_user, name, amount, *, left_over=LeftoverAnswerEnum.BACK_TO_CHECKING,
    cadence=EVERY_PERIOD, **said,
):
    """A repeating expense planned at *amount*, committed.

    Args:
        seed_user: The seeded user bundle.
        name: What its owner calls it.
        amount: What each round is planned at.
        left_over: What happens to what is left: "Unpaid until paid" makes it a bill.
        cadence: How often it repeats (:mod:`tests._cadences`), every paycheck by default.
        **said: What else its schedule says (``make_cadence_rule``), and its ``account``.
    """
    item = make_expense_template(
        db.session, seed_user, amount=amount, name=name, category_key="Groceries",
        is_envelope=left_over is not LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
        account=said.pop("account", None),
    )
    item.leftover_answer_id = ref_cache.leftover_answer_id(left_over)
    if cadence is not EVERY_PERIOD or said:
        clear_the_schedule(item)
        make_cadence_rule(item, cadence, **said)
        db.session.refresh(item)
    db.session.commit()
    return item


def came_round(item, period, *spent, closed=True):
    """*item*'s round in *period*, each of *spent* bought on its payday, then closed; its row.

    Closed with nothing bought it says so: Paid alone would record the whole amount as spent.
    """
    row = generate_row_of(item, period)
    db.session.commit()
    for amount in spent:
        spend_on_payday(row, amount)
    if closed:
        paid(row, amount=None if spent else Decimal("0.00"))
        db.session.commit()
    return row


def charged(item, period, amount):
    """The bill *item* paid in *period* for *amount*; its row."""
    row = generate_row_of(item, period)
    paid(row, on=row.due_date, amount=Decimal(amount))
    db.session.commit()
    return row


def cancelled(row):
    """Press Cancel on an expense's *row*, committed; the row."""
    transaction_service.apply_requested_status(
        row, ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()
    return row


def transfer_cancelled(item, period):
    """The repeating transfer *item*'s round in *period*, cancelled."""
    row = generate_transfer_of(item, period)
    transfer_service.update_transfer(
        row.id, row.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()


def checked(seed_user, *, as_of=None):
    """The list of budgets, read afresh."""
    db.session.expire_all()
    return budget_check(BalanceContext.build(seed_user["user"].id, as_of=as_of))


def line_of(seed_user, name, *, as_of=None):
    """The one line of the item called *name*, on top or among the rest."""
    found = checked(seed_user, as_of=as_of)
    [line] = [one for one in (*found.off, *found.rest) if one.item.name == name]
    return line
