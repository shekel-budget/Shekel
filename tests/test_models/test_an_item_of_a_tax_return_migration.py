"""What is stored of an item whose money is a tax return's, and its revision (step#7648).

Revision ``e5b7c2d94a18`` lets an item name the return its money comes from.  On this test's own
clone: what the table refuses and what it allows, and that the way down leaves each such item a
plain one at $0.00, which every page can add up, while an ordinary item keeps its own price.
"""

from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction_template import TransactionTemplate
from app.utils.dates import display_today
from tests._tax_returns import FEDERAL, STATE, bare_tax_return_item
from tests._test_helpers import (
    constraint_name_from,
    load_migration_module,
    make_income_template,
    run_migration_callable,
)

_MIGRATION = load_migration_module("e5b7c2d94a18_an_item_can_be_a_tax_returns_refund.py")

#: Each part of the schema the revision adds, by where PostgreSQL lists it.
_ADDED = """
SELECT table_name || '.' || column_name FROM information_schema.columns
 WHERE table_schema IN ('budget', 'ref')
   AND (column_name = 'tax_return_kind_id' OR table_name = 'tax_return_kinds')
UNION ALL
SELECT conname FROM pg_constraint WHERE conname = 'fk_transaction_templates_tax_return_kind'
UNION ALL
SELECT indexname FROM pg_indexes
 WHERE indexname = 'uq_transaction_templates_one_live_item_of_a_tax_return'
"""


def _added():
    """The names of what the revision adds that the database holds now."""
    return set(db.session.scalars(sa.text(_ADDED)))


def _price_rows():
    """``{item's name: [(series, day, amount)]}`` of every price stored."""
    stated = {}
    for name, *price in db.session.query(
        TransactionTemplate.name, TemplateAmountVersion.series_number,
        TemplateAmountVersion.effective_date, TemplateAmountVersion.amount,
    ).join(TemplateAmountVersion.transaction_template):
        stated.setdefault(name, []).append(tuple(price))
    return stated


class TestOneLiveItemOfEachReturn:
    """A second federal refund would count one year's money twice."""

    @pytest.mark.parametrize("txn_type", [TxnTypeEnum.INCOME, TxnTypeEnum.EXPENSE])
    def test_a_second_is_refused(self, seed_user, txn_type):
        """Two live items of one return and one direction."""
        bare_tax_return_item(seed_user, FEDERAL, txn_type)

        with pytest.raises(IntegrityError) as refused:
            bare_tax_return_item(seed_user, FEDERAL, txn_type, name="Another")
        db.session.rollback()

        assert constraint_name_from(refused.value) == (
            "uq_transaction_templates_one_live_item_of_a_tax_return"
        )

    def test_the_four_items_stand_together(self, seed_user, second_user):
        """Each return's refund and its tax owed, and another owner's beside them."""
        for owner in (seed_user, second_user):
            for kind in (FEDERAL, STATE):
                for txn_type in (TxnTypeEnum.INCOME, TxnTypeEnum.EXPENSE):
                    bare_tax_return_item(owner, kind, txn_type)
        db.session.commit()

        assert db.session.query(TransactionTemplate).filter(
            TransactionTemplate.tax_return_kind_id.is_not(None),
        ).count() == 8

    def test_an_archived_one_is_not_counted(self, seed_user):
        """An owner who stopped counting it can start again."""
        bare_tax_return_item(seed_user, FEDERAL, archived_on=display_today())
        bare_tax_return_item(seed_user, FEDERAL, name="Another")
        db.session.commit()

        assert db.session.query(TransactionTemplate).filter(
            TransactionTemplate.tax_return_kind_id.is_not(None),
        ).count() == 2


def test_the_way_down_leaves_a_plain_item_at_nothing(seed_user):
    """$0.00 with no day in the first series; the salary's $2,000.00 stands; and up again."""
    item = bare_tax_return_item(seed_user, FEDERAL)
    make_income_template(db.session, seed_user)
    db.session.commit()
    every_part = _added()
    assert len(every_part) == 5
    first = (1, None, Decimal("2000.00"))
    assert _price_rows() == {"Paycheck": [first]}

    run_migration_callable(_MIGRATION.downgrade, db.session)

    assert _added() == set()
    assert _price_rows() == {
        "Paycheck": [first], "Federal refund": [(1, None, Decimal("0.00"))],
    }

    run_migration_callable(_MIGRATION.upgrade, db.session)

    db.session.expire_all()
    assert _added() == every_part
    assert item.tax_return_kind_id is None
