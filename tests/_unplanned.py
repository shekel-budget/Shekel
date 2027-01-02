"""Money set aside for one-time expenses, and those expenses, as a test holds them (step#6129)."""

from datetime import timedelta

from app import ref_cache
from app.enums import LeftoverAnswerEnum, OneTimeAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.services.balance_at import BalanceContext, balance_at
from app.services.one_time_answer import OneTimeTerms, state_terms
from tests._carried_envelopes import spend_on_payday
from tests._test_helpers import (
    generate_row_of,
    last_covered_day,
    make_expense_template,
    one_off_row_of,
)


def set_aside(
    seed_user, *periods, name="Unplanned", left_over=LeftoverAnswerEnum.CARRIES_OVER,
    amount="350.00",
):
    """*amount* on checking in every paycheck for one-time expenses, committed.

    Args:
        seed_user: The seeded user bundle.
        *periods: The saved paychecks it holds a row in.
        name: What its owner calls it.
        left_over: What happens to what is left when its paycheck ends.
        amount: What it sets aside in each.

    Returns:
        ``(item, row of each of the periods)``.
    """
    item = make_expense_template(
        db.session, seed_user, amount=amount, name=name,
        category_key="Groceries", is_envelope=True,
    )
    item.leftover_answer_id = ref_cache.leftover_answer_id(left_over)
    item.takes_one_time_expenses = True
    rows = [generate_row_of(item, period) for period in periods]
    db.session.commit()
    return item, rows


def bought_once(seed_user, period, name, *amounts, **said):
    """A one-time expense in *period*, each of *amounts* recorded on its first day, committed.

    *said* is what else it says: the ``account`` it is filed on, checking by default; its
    ``answer``, "comes out of Unplanned" by default; what it was ``planned`` at, $50.00 by
    default; its ``category``, Groceries by default; and, for a bill, ``is_envelope=False``.
    """
    row = one_off_row_of(
        period, name=name, amount=said.get("planned", "50.00"),
        is_envelope=said.get("is_envelope", True),
        user_id=seed_user["user"].id,
        account_id=said.get("account", seed_user["account"]).id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"][said.get("category", "Groceries")].id,
    )
    state_terms(row, OneTimeTerms(said.get("answer", OneTimeAnswerEnum.COMES_OUT)))
    db.session.commit()
    for amount in amounts:
        spend_on_payday(row, amount)
    return row


def checking_after(seed_user, period):
    """What checking comes to as the paycheck after *period* begins, all planned money counted."""
    next_payday = last_covered_day(period) + timedelta(days=1)
    db.session.expire_all()
    return balance_at(
        seed_user["account"], BalanceContext.build(seed_user["user"].id), next_payday,
    )
