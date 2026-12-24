"""An item's dated changes of what happens to money left over, and migration ``c8e3a5f1b702``.

step#6530, task#6653 (``docs/design/envelopes.md`` section 2).  What the DATABASE
holds of ``budget.leftover_answer_changes``, behind the one service that writes it
(``tests/test_services/test_leftover_setting_service.py``), and both directions of the
migration, EXECUTED against the test database.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.models.leftover_answer_change import LeftoverAnswerChange
from tests._test_helpers import (
    constraint_name_from,
    load_migration_module,
    make_expense_template,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "c8e3a5f1b702_a_changed_answer_for_money_left_over_is_dated.py",
)

#: The one after it, whose table stands on the superkey this one adds: a real
#: downgrade steps back through it first.
_LATER = load_migration_module("d4b7e1a90c36_one_paycheck_can_differ.py")

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID


def _item(db, seed_user, name="Groceries"):
    """Return a committed expense whose first answer is "Carries over"."""
    template = make_expense_template(
        db.session, seed_user, name=name, category_key="Groceries", is_envelope=True,
    )
    db.session.commit()
    return template


def _change(day, answer=_BACK):
    """Return an unsaved change to *answer* from *day*."""
    return LeftoverAnswerChange(
        effective_date=day, leftover_answer_id=ref_cache.leftover_answer_id(answer),
    )


def _names_there(db):
    """Return whether the table, the superkey and the audit trigger each stand."""
    return db.session.execute(text(
        "SELECT to_regclass('budget.leftover_answer_changes') IS NOT NULL, "
        "  EXISTS (SELECT 1 FROM pg_constraint "
        "          WHERE conname = 'uq_transaction_templates_id_type'), "
        "  EXISTS (SELECT 1 FROM pg_trigger "
        "          WHERE tgname = 'audit_leftover_answer_changes')"
    )).one()


class TestTheDatabaseHoldsIt:
    """The last line, behind the service's own rules."""

    def test_one_change_a_day(self, app, db, seed_user):
        """Two answers from one paycheck would each claim it."""
        with app.app_context():
            template = _item(db, seed_user)
            template.leftover_changes.append(_change(date(2026, 1, 30)))
            template.leftover_changes.append(_change(date(2026, 1, 30), _UNPAID))

            with pytest.raises(IntegrityError) as refused:
                db.session.commit()
            db.session.rollback()

            assert constraint_name_from(refused.value) == (
                "uq_leftover_answer_changes_definition_date"
            )

    def test_an_item_holding_a_change_cannot_become_income_past_the_service(
        self, app, db, seed_user,
    ):
        """The type goes to each change, and income goes back to nothing.

        Its FIRST answer is one income may have, so the item's own key passes and
        the change's is what refuses.
        """
        with app.app_context():
            template = _item(db, seed_user)
            template.leftover_answer_id = ref_cache.leftover_answer_id(_UNPAID)
            template.leftover_changes.append(_change(date(2026, 1, 30)))
            db.session.commit()

            template.transaction_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
            with pytest.raises(IntegrityError) as refused:
                db.session.commit()
            db.session.rollback()

            assert constraint_name_from(refused.value) == (
                "fk_leftover_answer_changes_answer"
            )

    def test_the_item_takes_its_changes_with_it(self, app, db, seed_user):
        """Deleted by SQL, so the cascade is the database's and not the mapper's."""
        with app.app_context():
            template = _item(db, seed_user)
            template.leftover_changes.append(_change(date(2026, 1, 30)))
            db.session.commit()

            db.session.execute(
                text("DELETE FROM budget.transaction_templates WHERE id = :id"),
                {"id": template.id},
            )
            db.session.commit()

            assert db.session.query(LeftoverAnswerChange).count() == 0

    def test_each_write_is_audited(self, app, db, seed_user):
        """Made, changed, and taken away: three lines of the audit log."""
        with app.app_context():
            template = _item(db, seed_user)
            change = _change(date(2026, 1, 30))
            template.leftover_changes.append(change)
            db.session.commit()
            change.leftover_answer_id = ref_cache.leftover_answer_id(_UNPAID)
            db.session.commit()
            template.leftover_changes.remove(change)
            db.session.commit()

            assert db.session.execute(text(
                "SELECT operation FROM system.audit_log "
                "WHERE table_schema = 'budget' "
                "  AND table_name = 'leftover_answer_changes' ORDER BY id"
            )).scalars().all() == ["INSERT", "UPDATE", "DELETE"]


class TestTheMigration:
    """``c8e3a5f1b702``: an empty table, and a way back while it is empty."""

    def test_down_then_up_leaves_the_items_as_they_were(self, app, db, seed_user):
        """With no change held it steps back, and the first answers never move."""
        with app.app_context():
            template = _item(db, seed_user)
            first = template.leftover_answer_id
            assert _names_there(db) == (True, True, True)

            run_migration_callable(_LATER.downgrade, db.session)
            run_migration_callable(_MIGRATION.downgrade, db.session)
            assert _names_there(db) == (False, False, False)

            run_migration_callable(_MIGRATION.upgrade, db.session)
            run_migration_callable(_LATER.upgrade, db.session)
            assert _names_there(db) == (True, True, True)
            db.session.expire_all()
            assert template.leftover_answer_id == first
            assert template.leftover_changes == []

    def test_down_refuses_while_a_change_is_held_and_names_it(
        self, app, db, seed_user,
    ):
        """Dropping one would move what the paychecks after it say."""
        with app.app_context():
            template = _item(db, seed_user)
            template.leftover_changes.append(_change(date(2026, 1, 30)))
            db.session.commit()

            with pytest.raises(RuntimeError) as refused:
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()

            assert "1 change(s)" in str(refused.value)
            assert "Groceries from 2026-01-30" in str(refused.value)
            assert _names_there(db) == (True, True, True)
            assert db.session.query(LeftoverAnswerChange).count() == 1
