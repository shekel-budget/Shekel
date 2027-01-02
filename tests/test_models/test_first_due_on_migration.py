"""
Shekel Budget App -- migration ``b3d7f1a9c5e2``: the day a repeat first gave its row

task#5092, **ruling#5109**.  What is pinned, on this test's own clone:

* the UPGRADE saves, for a repeating row off a card, its due date; on a card, the day its
  repeat gives its occurrence, whatever date the card holds; and leaves NULL a row no
  repeat wrote;
* those are the days the engines write on a new row, so the two cannot differ;
* the DOWNGRADE drops both columns and moves no due date.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy

from app import ref_cache
from app.enums import PeriodPlacementEnum, TxnTypeEnum
from app.extensions import db
from tests._card_terms import a_visa
from tests._recurring_items import fund_from, monthly_bill, monthly_transfer
from tests._test_helpers import (
    load_migration_module,
    one_off_row_of,
    put_the_terms_back_on_the_rule,
    run_migration_callable,
)

_MIGRATION = load_migration_module("b3d7f1a9c5e2_the_day_a_repeat_first_gave_its_row.py")

_FEB_5 = date(2026, 2, 5)
_FEB_13 = date(2026, 2, 13)
_FEB_20 = date(2026, 2, 20)
_ON_OR_AFTER = PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER


def _day_of(table, link, template_id, occurs_on):
    """``(due_date, first_due_on)`` of the row answering *occurs_on*, read off the table."""
    return tuple(db.session.execute(sqlalchemy.text(
        f"SELECT due_date, first_due_on FROM budget.{table} "
        f"WHERE {link} = :template AND occurs_on = :occurs_on"
    ), {"template": template_id, "occurs_on": occurs_on}).one())


def _has_column(table):
    """Whether ``budget.<table>.first_due_on`` exists."""
    return db.session.execute(sqlalchemy.text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'budget' AND table_name = :table "
        "AND column_name = 'first_due_on')"
    ), {"table": table}).scalar()


class TestTheDayARepeatFirstGaveItsRow:
    """Down to the shape without the column, up again over rows already there."""

    @pytest.mark.usefixtures("seed_periods")
    def test_each_row_takes_its_repeats_own_day(self, seed_user):
        """Due the 5th: Feb 5 from the paycheck covering it, Feb 13 from the next one.

        Each card row is put on Feb 20 as a card would date it, which the saved day must
        not follow.
        """
        checking, card = seed_user["account"], a_visa(seed_user)
        rows = {}
        for name, account, make, on_or_after, first in (
            ("covering", checking, monthly_bill, False, _FEB_5),
            ("next", checking, monthly_bill, True, _FEB_13),
            ("card covering", card, monthly_bill, False, _FEB_5),
            ("card next", card, monthly_bill, True, _FEB_13),
            ("into the card", card, monthly_transfer, False, _FEB_5),
        ):
            template = make(seed_user, account, _FEB_5)
            template.name = name
            if on_or_after:
                fund_from(template, _ON_OR_AFTER)
            where = (
                ("transfers", "transfer_template_id") if make is monthly_transfer
                else ("transactions", "template_id")
            )
            rows[name] = (*where, template.id, first)
            # What the engine wrote on the new row, before any migration ran.
            assert _day_of(*rows[name][:3], _FEB_5)[1] == first, name
            if account is card:
                db.session.execute(sqlalchemy.text(
                    f"UPDATE budget.{where[0]} SET due_date = :day, on_card_from = :day "
                    f"WHERE {where[1]} = :template AND occurs_on = :occurs_on"
                ), {"day": _FEB_20, "template": template.id, "occurs_on": _FEB_5})
        db.session.commit()
        due = {name: _day_of(*row[:3], _FEB_5)[0] for name, row in rows.items()}

        put_the_terms_back_on_the_rule(db.session)
        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert not _has_column("transactions") and not _has_column("transfers")
        run_migration_callable(_MIGRATION.upgrade, db.session)

        assert {name: _day_of(*row[:3], _FEB_5) for name, row in rows.items()} == {
            name: (due[name], row[3]) for name, row in rows.items()
        }
        assert due["card covering"] == _FEB_20

    def test_a_row_no_repeat_wrote_saves_none(self, seed_user, seed_periods):
        """A one-time bill: its own due date stands for it."""
        once = one_off_row_of(
            seed_periods[1], name="Gift", amount=Decimal("100.00"),
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            due_date=seed_periods[1].start_date,
        )
        db.session.commit()
        assert once.first_due_on is None
        once_id = once.id

        put_the_terms_back_on_the_rule(db.session)
        run_migration_callable(_MIGRATION.downgrade, db.session)
        run_migration_callable(_MIGRATION.upgrade, db.session)

        assert db.session.execute(sqlalchemy.text(
            "SELECT due_date, first_due_on FROM budget.transactions WHERE id = :id"
        ), {"id": once_id}).one() == (seed_periods[1].start_date, None)
