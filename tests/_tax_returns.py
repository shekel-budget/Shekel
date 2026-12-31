"""A year's refund, or the tax owed, standing in the plan as a test holds it (step#7648)."""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import TaxReturnKindEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.services import recurrence_engine
from tests._cadences import ANNUAL
from tests._recurring_items import schedule_of
from tests._test_helpers import (
    leftover_answer_for,
    make_cadence_rule,
    make_full_year_periods,
    make_tax_profile,
)

FEDERAL = TaxReturnKindEnum.FEDERAL
STATE = TaxReturnKindEnum.STATE

#: What :func:`years_of_pay`'s federal return for 2026 comes to.  Withheld, on $104,000.00 a year
#: less $32,200.00, or $71,800.00: 24,800 x 10% + 47,000 x 12% = $8,120.00, a 26th of it $312.31 a
#: paycheck and $5.00 more, so $317.31 x 26 = $8,250.06.  Owed on the return: the same $8,120.00.
FEDERAL_2026 = Decimal("130.06")

#: And for 2027, whose 27 paydays pay $108,000.00.  Withheld, on $104,000.00 a year less
#: $33,200.00, or $70,800.00: 25,600 x 10% + 45,200 x 12% = $7,984.00, $307.08 a paycheck and $5.00
#: more, so $312.08 x 27 = $8,426.16.  Owed on the return, on $74,800.00: 2,560 + 49,200 x 12% =
#: $8,464.00.  So $37.84 more is owed.
FEDERAL_OWED_2027 = Decimal("37.84")

#: What its North Carolina return for 2026 comes to.  Withheld, on $104,000.00 less $12,750.00 at
#: 4.09%: $3,732.13, a 26th of it $144 to the whole dollar, so $3,744.00.  Owed on the return, on
#: $104,000.00 less $25,500.00 at 3.99%: $3,132.15.
STATE_2026 = Decimal("611.85")

#: And for 2027.  Withheld, on the same $91,250.00 at 3.59%: $3,275.88, $126 a paycheck, so
#: $126 x 27 = $3,402.00.  Owed on the return, on $108,000.00 less $25,500.00 at 3.49%: $2,879.25.
STATE_2027 = Decimal("522.75")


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


def years_of_pay(owner, saved=26):
    """A married North Carolina filer paid $4,000.00 every 14 days from 2026-01-02, committed.

    The job takes $5.00 a paycheck more than the tables ask (Form W-4, Step 4(c)), so 2026 comes
    back (:data:`FEDERAL_2026`) and 2027, which has a 27th payday, is owed
    (:data:`FEDERAL_OWED_2027`).

    Args:
        owner: The seeded user bundle, whose schedule is written here.
        saved: How many paychecks are saved: 26 ends them on 2026-12-31, 40 on 2027-07-15.

    Returns:
        The salary profile.
    """
    profile = make_tax_profile(
        owner, filing_status_name="married_jointly", pay="4000.00",
        extra_withholding=Decimal("5.00"),
    )
    make_full_year_periods(owner["user"], count=saved)
    db.session.commit()
    return profile


def the_four(owner):
    """The four items the plan holds a filer's returns by, each once a year from 2027, committed.

    Refunds on March 15 and what is owed on April 15.

    Returns:
        ``{(tax return, type): item}``.
    """
    return {
        (kind, txn_type): tax_return_item(owner, kind, first, txn_type)
        for kind in (FEDERAL, STATE)
        for txn_type, first in (
            (TxnTypeEnum.INCOME, date(2027, 3, 15)), (TxnTypeEnum.EXPENSE, date(2027, 4, 15)),
        )
    }
