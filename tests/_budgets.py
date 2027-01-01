"""Repeating items whose rounds have come and gone, as a test of their budgets holds them
(step#7650).
"""

from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service, transfer_service
from app.services.balance_at import BalanceContext
from app.services.budget_check import (
    BudgetKind,
    BudgetLine,
    Came,
    NextRound,
    Skips,
    budget_check,
)
from app.services.budget_rounds import RoundState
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

#: The day the first round of a line made by hand was due; the others follow every two weeks.
_FIRST_DAY = date(2026, 1, 8)


def a_line(planned, *came, kind=BudgetKind.BOUGHT, price=None, said_no=None, **said):
    """A budget called Food, planned at *planned*, whose rounds came to *came*; nothing stored.

    Args:
        planned: The amount its next round will use.
        *came: What each round came to, oldest first.
        kind: What its rounds are compared as.
        price: What a bill was charged both of its last two times.
        said_no: ``(the amount turned down, the amount kept)``.
        **said: What else the line says: ``a_year``, how often it comes round, 26 by default;
            ``set_on``, the day its amount started; ``skips``; ``same_name``.
    """
    refused, kept = said_no or (None, None)
    return BudgetLine(
        item=TransactionTemplate(
            name="Food",
            amount_turned_down=refused and Decimal(refused), amount_kept=kept and Decimal(kept),
        ),
        kind=kind,
        planned=NextRound(
            Decimal(planned), _FIRST_DAY + timedelta(weeks=52), said.get("set_on"),
            "Every paycheck", Decimal(said.get("a_year", "26")),
        ),
        came=tuple(
            Came(_FIRST_DAY + timedelta(weeks=2 * at), Decimal(amount))
            for at, amount in enumerate(came)
        ),
        price=price and Decimal(price),
        skips=said.get("skips", Skips(0, (), RoundState.CAME)),
        same_name=said.get("same_name"),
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
