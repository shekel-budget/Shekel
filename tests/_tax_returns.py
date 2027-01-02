"""A year's refund, or the tax owed, standing in the plan as a test holds it (step#7648)."""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import TaxReturnKindEnum, TxnTypeEnum, WithholdingKindEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import recurrence_engine
from tests import _events
from tests._cadences import ANNUAL
from tests._recurring_items import schedule_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_test_pay_stub,
    leftover_answer_for,
    make_cadence_rule,
    make_full_year_periods,
    make_tax_profile,
    record_test_pay_stub_year_to_date,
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

#: What the bank shows for 2026's federal refund, and the day it posts: sixteen days before the
#: paycheck that holds the March 15 it is planned for.
REFUND_CAME = Decimal("125.00")
REFUND_DAY = date(2027, 2, 24)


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


def tax_return_item(owner, kind, first, txn_type=TxnTypeEnum.INCOME, *, called=None, **rule):
    """The same item once a year from *first*, its rows generated and committed.

    *called* is its name, where an archived one of the return has the usual one.  *rule* is
    anything else the schedule states (``make_cadence_rule``).
    """
    item = bare_tax_return_item(
        owner, kind, txn_type, **({} if called is None else {"name": called}),
    )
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


def year_end_stub(profile, withheld):
    """2026's last stub, saying *withheld* came out for federal tax by then, committed.

    Its wages and what the state took are the ones the plan had, so the federal return alone
    moves: it comes to *withheld* less the $8,120.00 it asks (:data:`FEDERAL_2026`).

    Args:
        profile: :func:`years_of_pay`'s.
        withheld: The year to date the stub prints, as a string.
    """
    taxes = {
        WithholdingKindEnum.FEDERAL_INCOME: "317.31",
        WithholdingKindEnum.STATE_INCOME: "144.00",
        WithholdingKindEnum.SOCIAL_SECURITY: "248.00",
        WithholdingKindEnum.MEDICARE: "58.00",
    }
    stub = add_test_pay_stub(profile, date(2026, 12, 18), "4000.00", taxes=taxes)
    record_test_pay_stub_year_to_date(stub, "104000.00", {
        **taxes,
        WithholdingKindEnum.FEDERAL_INCOME: withheld,
        WithholdingKindEnum.STATE_INCOME: "3744.00",
    })
    db.session.commit()


def row_of(item, year=2027):
    """The saved row *item*'s repeat names by a date in *year*: the tax year before it."""
    return (
        db.session.query(Transaction)
        .filter(
            Transaction.template_id == item.id,
            Transaction.occurs_on.between(date(year, 1, 1), date(year, 12, 31)),
        )
        .one()
    )


def refund_line(owner, amount=str(REFUND_CAME), on=REFUND_DAY, **line):
    """A line of the bank's on checking, in a file that ends with it, committed.

    The federal refund by default, in the words the bank gives one; *line* is anything else
    ``a_bank_line`` takes.
    """
    stated = {
        "description": "ACH DEPOSIT IRS TREAS 310 TAX REF (IRS Tax Refund)",
        "merchant": "IRS Tax Refund", **line,
    }
    shown = a_bank_line(
        owner, an_import(owner, declared=(on.replace(day=1), on)),
        amount=amount, posted_on=on, **stated,
    )
    db.session.commit()
    return shown


def record(row, amount, on):
    """Record *amount* on *row*, one of a return's, dated *on*, committed.

    Args:
        row: The refund's plan row, or the tax owed's.
        amount: What moved, as a string.
        on: The day it did.
    """
    _events.paid(row, amount=Decimal(amount), on=on)
    db.session.commit()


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
