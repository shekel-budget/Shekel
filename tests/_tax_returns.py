"""A year's refund, or the tax owed, standing in the plan as a test holds it (step#7648)."""

from app import ref_cache
from app.enums import TaxReturnKindEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.services import recurrence_engine
from tests._cadences import ANNUAL
from tests._recurring_items import schedule_of
from tests._test_helpers import leftover_answer_for, make_cadence_rule

FEDERAL = TaxReturnKindEnum.FEDERAL
STATE = TaxReturnKindEnum.STATE


def bare_tax_return_item(owner, kind, txn_type=TxnTypeEnum.INCOME, **columns):
    """An item whose money is *kind*'s, flushed: no schedule, and no price, as it never has one.

    Args:
        owner: The seeded user bundle, whose checking it is on.
        kind: The tax return.
        txn_type: Income for the refund, an expense for the tax owed.
        **columns: What else it says: ``name`` by default says which it is.
    """
    what = "refund" if txn_type is TxnTypeEnum.INCOME else "tax owed"
    item = TransactionTemplate(**{
        "user_id": owner["user"].id,
        "newest_account_id": owner["account"].id,
        "category_id": owner["categories"]["Salary"].id,
        "transaction_type_id": ref_cache.txn_type_id(txn_type),
        "leftover_answer_id": leftover_answer_for(),
        "name": f"{kind.value.capitalize()} {what}",
        "tax_return_kind_id": ref_cache.tax_return_kind_id(kind),
        **columns,
    })
    db.session.add(item)
    db.session.flush()
    return item


def tax_return_item(owner, kind, first, txn_type=TxnTypeEnum.INCOME, **rule):
    """The same item once a year from *first*, its rows generated and committed.

    *rule* is anything else the schedule states (``make_cadence_rule``).
    """
    item = bare_tax_return_item(owner, kind, txn_type)
    make_cadence_rule(item, ANNUAL, starts_on=first, **rule)
    db.session.flush()
    recurrence_engine.generate_for_template(
        item, schedule_of(item.user_id), owner["scenario"].id,
    )
    db.session.commit()
    return item
