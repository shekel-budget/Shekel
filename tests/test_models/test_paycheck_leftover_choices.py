"""One paycheck's own answer for money left over, and migration ``d4b7e1a90c36``.

step#6530, task#6655 (``docs/design/envelopes.md`` section 2).  What the DATABASE holds of
``budget.paycheck_leftover_choices``, behind the one service that writes it
(``tests/test_services/test_paycheck_leftover_service.py``), and both directions of the
migration, EXECUTED against the test database.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.models.paycheck_leftover_choice import PaycheckLeftoverChoice
from tests._test_helpers import (
    constraint_name_from,
    load_migration_module,
    make_expense_template,
    run_migration_callable,
)

_MIGRATION = load_migration_module("d4b7e1a90c36_one_paycheck_can_differ.py")

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID


def _item(db, seed_user):
    """Return a committed "Groceries" that carries over."""
    template = make_expense_template(
        db.session, seed_user, name="Groceries", category_key="Groceries",
        is_envelope=True,
    )
    db.session.commit()
    return template


def _choice(seed_user, template, period, answer=_BACK, **changes):
    """Return an unsaved choice of *answer* for *template* in *period*."""
    return PaycheckLeftoverChoice(**{
        "user_id": seed_user["user"].id,
        "transaction_template_id": template.id,
        "transaction_type_id": template.transaction_type_id,
        "scenario_id": seed_user["scenario"].id,
        "pay_period_id": period.id,
        "leftover_answer_id": ref_cache.leftover_answer_id(answer),
        **changes,
    })


def _refused_by(db, *rows):
    """Commit *rows* and return the name of the constraint that refused them."""
    db.session.add_all(rows)
    with pytest.raises(IntegrityError) as refused:
        db.session.commit()
    db.session.rollback()
    return constraint_name_from(refused.value)


def _names_there(db):
    """Return whether the table, the superkey and the audit trigger each stand."""
    return db.session.execute(text(
        "SELECT to_regclass('budget.paycheck_leftover_choices') IS NOT NULL, "
        "  EXISTS (SELECT 1 FROM pg_constraint "
        "          WHERE conname = 'uq_leftover_answers_id_pooled'), "
        "  EXISTS (SELECT 1 FROM pg_trigger "
        "          WHERE tgname = 'audit_paycheck_leftover_choices')"
    )).one()


class TestTheDatabaseHoldsIt:
    """The last line, behind the service's own rules."""

    def test_one_choice_for_an_item_in_a_paycheck(
        self, app, db, seed_user, seed_periods,
    ):
        """Two would each claim the one leftover.  Another paycheck's is its own."""
        with app.app_context():
            template = _item(db, seed_user)
            db.session.add(_choice(seed_user, template, seed_periods[0]))
            db.session.add(_choice(seed_user, template, seed_periods[1]))
            db.session.commit()

            assert _refused_by(
                db, _choice(seed_user, template, seed_periods[0], _OVER),
            ) == "uq_paycheck_leftover_choices_item_paycheck"

    def test_unpaid_until_paid_is_no_choice(self, app, db, seed_user, seed_periods):
        """The flag must be the answer's own, and it must be true."""
        with app.app_context():
            template = _item(db, seed_user)

            assert _refused_by(
                db, _choice(seed_user, template, seed_periods[0], _UNPAID),
            ) == "fk_paycheck_leftover_choices_pooled_answer"
            assert _refused_by(
                db, _choice(
                    seed_user, template, seed_periods[0], _UNPAID, is_pooled=False,
                ),
            ) == "ck_paycheck_leftover_choices_is_pooled"

    def test_the_item_and_the_paycheck_are_one_owners(
        self, app, db, seed_user, seed_second_user, seed_second_periods,
    ):
        """Whichever owner the row states, the other's half is refused."""
        with app.app_context():
            template = _item(db, seed_user)
            theirs = seed_second_periods[0]

            assert _refused_by(
                db, _choice(seed_user, template, theirs),
            ) == "fk_paycheck_leftover_choices_owner_period"
            assert _refused_by(
                db, _choice(
                    seed_user, template, theirs,
                    user_id=seed_second_user["user"].id,
                ),
            ) == "fk_paycheck_leftover_choices_owner_item"

    def test_an_item_holding_a_choice_cannot_become_income_past_the_service(
        self, app, db, seed_user, seed_periods,
    ):
        """The type goes to the choice, and income has no leftover to choose for."""
        with app.app_context():
            template = _item(db, seed_user)
            db.session.add(_choice(seed_user, template, seed_periods[0]))
            template.leftover_answer_id = ref_cache.leftover_answer_id(_UNPAID)
            db.session.commit()

            template.transaction_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
            assert _refused_by(db) == "fk_paycheck_leftover_choices_answer"

    @pytest.mark.parametrize("gone", ["transaction_templates", "pay_periods"])
    def test_it_goes_with_its_item_or_its_paycheck(
        self, app, db, seed_user, seed_periods, gone,
    ):
        """Deleted by SQL, so the cascade is the database's."""
        with app.app_context():
            template = _item(db, seed_user)
            db.session.add(_choice(seed_user, template, seed_periods[3]))
            db.session.commit()
            ids = {
                "transaction_templates": template.id, "pay_periods": seed_periods[3].id,
            }

            db.session.execute(
                text(f"DELETE FROM budget.{gone} WHERE id = :id"), {"id": ids[gone]},
            )
            db.session.commit()

            assert db.session.query(PaycheckLeftoverChoice).count() == 0

    def test_each_write_is_audited(self, app, db, seed_user, seed_periods):
        """Made, changed, and taken away: three lines of the audit log."""
        with app.app_context():
            choice = _choice(seed_user, _item(db, seed_user), seed_periods[0])
            db.session.add(choice)
            db.session.commit()
            choice.leftover_answer_id = ref_cache.leftover_answer_id(_OVER)
            db.session.commit()
            db.session.delete(choice)
            db.session.commit()

            assert db.session.execute(text(
                "SELECT operation FROM system.audit_log "
                "WHERE table_schema = 'budget' "
                "  AND table_name = 'paycheck_leftover_choices' ORDER BY id"
            )).scalars().all() == ["INSERT", "UPDATE", "DELETE"]


class TestTheMigration:
    """``d4b7e1a90c36``: an empty table, and a way back while it is empty."""

    def test_down_then_up_brings_the_table_back_empty(self, app, db, seed_user):
        """With no choice held it steps back, and forward again."""
        with app.app_context():
            _item(db, seed_user)
            assert _names_there(db) == (True, True, True)

            run_migration_callable(_MIGRATION.downgrade, db.session)
            assert _names_there(db) == (False, False, False)

            run_migration_callable(_MIGRATION.upgrade, db.session)
            assert _names_there(db) == (True, True, True)
            assert db.session.query(PaycheckLeftoverChoice).count() == 0

    def test_down_refuses_while_a_choice_is_held_and_names_it(
        self, app, db, seed_user, seed_periods,
    ):
        """Dropping one would let its paycheck do the other thing."""
        with app.app_context():
            template = _item(db, seed_user)
            db.session.add(_choice(seed_user, template, seed_periods[1]))
            db.session.commit()
            day = seed_periods[1].start_date.isoformat()

            with pytest.raises(RuntimeError) as refused:
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()

            assert "1 choice(s)" in str(refused.value)
            assert f"Groceries in {day}" in str(refused.value)
            assert _names_there(db) == (True, True, True)
            assert db.session.query(PaycheckLeftoverChoice).count() == 1
