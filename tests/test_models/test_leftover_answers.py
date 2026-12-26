"""What happens to money left over: the stored answers, their pairs, and migration ``b7d2f4a91c58``.

step#6530 (``docs/design/envelopes.md`` sections 2, 3 and 10).  A definition
stores one of three answers, and only an expense may have two of them.  The
database holds that by one key, ``fk_transaction_templates_leftover_answer``
onto ``ref.leftover_answers_by_type``, and every door refuses it first
(``tests/test_routes/test_template_flags.py``, ``test_adhoc_flags.py``).

**Both directions of the migration are EXECUTED**, each through
:func:`tests._test_helpers.run_migration_callable`, which commits, against the
test database, built at head, one clone per test.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.models.ref import LeftoverAnswer, LeftoverAnswerByType
from app.models.transaction_template import TransactionTemplate
from app.ref_seeds import seed_reference_data
from app.utils.leftover import (
    CHOOSE_WHAT_HAPPENS,
    ONLY_AN_EXPENSE_HAS_LEFTOVERS,
    leftover_answer_refusal,
)
from tests._test_helpers import (
    bring_the_leftover_setting_up,
    constraint_name_from,
    load_migration_module,
    put_the_envelope_flag_back,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "b7d2f4a91c58_what_happens_to_money_left_over.py",
)

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID

#: Every pair a definition may hold: an expense any answer, income the one.
_ALLOWED = {
    (TxnTypeEnum.EXPENSE, _BACK),
    (TxnTypeEnum.EXPENSE, _OVER),
    (TxnTypeEnum.EXPENSE, _UNPAID),
    (TxnTypeEnum.INCOME, _UNPAID),
}


def _definition(seed_user, name, *, answer=_UNPAID, type_enum=TxnTypeEnum.EXPENSE):
    """Return an unsaved definition of *type_enum* named *name*, answering *answer*."""
    return TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=seed_user["account"].id,
        category_id=seed_user["categories"]["Groceries"].id,
        transaction_type_id=ref_cache.txn_type_id(type_enum),
        name=name,
        leftover_answer_id=(
            None if answer is None else ref_cache.leftover_answer_id(answer)
        ),
    )


def _column_of(session, column) -> dict:
    """Return ``{definition name: its value in *column*}``, read by SQL.

    By SQL because the mapped class has the head's columns only, and half
    these cases read the older shape.
    """
    return dict(session.execute(text(
        f"SELECT name, {column} FROM budget.transaction_templates"
    )).all())


def _answers_by_name(session) -> dict:
    """Return ``{definition name: its answer's name}``, read by SQL."""
    return dict(session.execute(text(
        "SELECT d.name, a.name FROM budget.transaction_templates d "
        "JOIN ref.leftover_answers a ON a.id = d.leftover_answer_id"
    )).all())


class TestTheCatalogue:
    """The three answers, and which each type may have."""

    def test_each_answer_says_whether_its_rows_take_purchases(self, app, db):
        """Back and carries over do; unpaid until paid does not."""
        with app.app_context():
            assert {
                row.name: row.is_pooled for row in db.session.query(LeftoverAnswer)
            } == {
                "Back to checking": True,
                "Carries over": True,
                "Unpaid until paid": False,
            }
            for member in LeftoverAnswerEnum:
                answer_id = ref_cache.leftover_answer_id(member)
                assert ref_cache.leftover_answer_member(answer_id) is member
                assert ref_cache.leftover_answer_is_pooled(answer_id) is (
                    member is not _UNPAID
                )

    def test_the_pairs_are_these_four_and_a_reseed_adds_none(self, app, db):
        """What the migration seeded and what ``app/ref_seeds.py`` seeds are the same four."""
        with app.app_context():
            expected = {
                (ref_cache.txn_type_id(txn_type), ref_cache.leftover_answer_id(answer))
                for txn_type, answer in _ALLOWED
            }

            def stored():
                return [
                    (row.transaction_type_id, row.leftover_answer_id)
                    for row in db.session.query(LeftoverAnswerByType)
                ]

            assert sorted(stored()) == sorted(expected)
            seed_reference_data(db.session)
            assert sorted(stored()) == sorted(expected)

    def test_a_reseed_puts_back_a_pair_that_is_missing(self, app, db):
        """The deploy's own seeding, on a database that lost one."""
        with app.app_context():
            db.session.query(LeftoverAnswerByType).filter_by(
                leftover_answer_id=ref_cache.leftover_answer_id(_OVER),
            ).delete()
            assert db.session.query(LeftoverAnswerByType).count() == 3

            seed_reference_data(db.session)

            assert db.session.query(LeftoverAnswerByType).count() == 4

    @pytest.mark.parametrize("answer", list(LeftoverAnswerEnum))
    @pytest.mark.parametrize("type_enum", list(TxnTypeEnum))
    def test_the_code_refuses_exactly_what_the_pairs_leave_out(
        self, app, type_enum, answer,
    ):
        """One rule in two places, so graded pair by pair against each other."""
        with app.app_context():
            refusal = leftover_answer_refusal(
                ref_cache.txn_type_id(type_enum), ref_cache.leftover_answer_id(answer),
            )
            assert refusal == (
                None if (type_enum, answer) in _ALLOWED
                else ONLY_AN_EXPENSE_HAS_LEFTOVERS
            )

    def test_the_code_asks_only_an_expense_for_one_that_is_missing(self, app):
        """Income shows no choice, and its door states its one answer."""
        with app.app_context():
            assert leftover_answer_refusal(
                ref_cache.txn_type_id(TxnTypeEnum.EXPENSE), None,
            ) == CHOOSE_WHAT_HAPPENS
            assert leftover_answer_refusal(
                ref_cache.txn_type_id(TxnTypeEnum.INCOME), None,
            ) is None


class TestTheDatabaseHoldsIt:
    """The last line, behind every door's own refusal."""

    @pytest.mark.parametrize("answer", list(LeftoverAnswerEnum))
    @pytest.mark.parametrize("type_enum", list(TxnTypeEnum))
    def test_a_definition_holds_only_an_allowed_pair(  # pylint: disable=too-many-arguments
        self, app, db, seed_user, *, type_enum, answer,
    ):
        """Each of the six pairs, written past the doors.

        Pylint: ``too-many-arguments`` (6/5) -- three fixtures and the pair.
        """
        with app.app_context():
            db.session.add(
                _definition(seed_user, "A pair", answer=answer, type_enum=type_enum),
            )
            if (type_enum, answer) in _ALLOWED:
                db.session.commit()
                return
            with pytest.raises(IntegrityError) as refused:
                db.session.commit()
            db.session.rollback()
            assert constraint_name_from(refused.value) == (
                "fk_transaction_templates_leftover_answer"
            )

    def test_an_expense_that_carries_over_cannot_become_income_alone(
        self, app, db, seed_user,
    ):
        """The type's own update is held too: the pair moves together or not at all."""
        with app.app_context():
            definition = _definition(seed_user, "Dining out", answer=_OVER)
            db.session.add(definition)
            db.session.commit()

            definition.transaction_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
            with pytest.raises(IntegrityError) as refused:
                db.session.commit()
            db.session.rollback()
            assert constraint_name_from(refused.value) == (
                "fk_transaction_templates_leftover_answer"
            )

    def test_no_definition_is_stored_without_one(self, app, db, seed_user):
        """No default fills it in, so a writer that forgets is refused."""
        with app.app_context():
            db.session.add(_definition(seed_user, "Unanswered", answer=None))
            with pytest.raises(IntegrityError, match="leftover_answer_id"):
                db.session.commit()
            db.session.rollback()


class TestTheMigration:
    """``b7d2f4a91c58``: the yes or no becomes one of three, and goes back."""

    def test_it_is_reviewed_under_its_ruling(self):
        """It deletes a stored column, on Josh's word (ruling#6646)."""
        review = [
            line for line in _MIGRATION.__doc__.splitlines()
            if line.startswith("Review:")
        ]
        assert len(review) == 1
        assert "ruling#6646" in review[0]

    def test_down_rebuilds_the_yes_or_no_each_answer_means(self, app, db, seed_user):
        """Both pooled answers are yes, the third is no, and the new tables go."""
        with app.app_context():
            for name, answer in (("Gas", _BACK), ("Dining out", _OVER), ("Rent", _UNPAID)):
                db.session.add(_definition(seed_user, name, answer=answer))
            db.session.commit()

            run_migration_callable(put_the_envelope_flag_back, db.session)

            assert _column_of(db.session, "is_envelope") == {
                "Gas": True, "Dining out": True, "Rent": False,
            }
            assert db.session.execute(text(
                "SELECT to_regclass('ref.leftover_answers'), "
                "       to_regclass('ref.leftover_answers_by_type')"
            )).one() == (None, None)

    def test_up_gives_each_definition_the_owners_starting_value(
        self, app, db, seed_user,
    ):
        """ruling#6448, over the old shape: Gas and Groceries back, other envelopes over.

        A bill named Gas is still a bill, and an envelope that is income, which
        no form could make, takes income's one answer.
        """
        with app.app_context():
            for name in ("Gas", "Groceries", "Dining out", "Rent"):
                db.session.add(_definition(seed_user, name))
            for name in ("Side gig", "Odd income"):
                db.session.add(
                    _definition(seed_user, name, type_enum=TxnTypeEnum.INCOME),
                )
            db.session.commit()
            run_migration_callable(put_the_envelope_flag_back, db.session)
            db.session.execute(text(
                "UPDATE budget.transaction_templates SET is_envelope = true "
                "WHERE name IN ('Groceries', 'Dining out', 'Odd income')"
            ))
            db.session.commit()

            run_migration_callable(bring_the_leftover_setting_up, db.session)

            assert _answers_by_name(db.session) == {
                "Gas": "Unpaid until paid",
                "Groceries": "Back to checking",
                "Dining out": "Carries over",
                "Rent": "Unpaid until paid",
                "Side gig": "Unpaid until paid",
                "Odd income": "Unpaid until paid",
            }
            assert db.session.execute(text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = 'budget' "
                "  AND table_name = 'transaction_templates' "
                "  AND column_name = 'is_envelope'"
            )).scalar_one() == 0

    def test_up_seeds_what_the_deploys_reseed_would(self, app, db):
        """The migration's rows alone, before any reseed, are the four pairs."""
        with app.app_context():
            run_migration_callable(put_the_envelope_flag_back, db.session)
            run_migration_callable(bring_the_leftover_setting_up, db.session)

            assert {tuple(row) for row in db.session.execute(text(
                "SELECT t.name, a.name FROM ref.leftover_answers_by_type p "
                "JOIN ref.transaction_types t ON t.id = p.transaction_type_id "
                "JOIN ref.leftover_answers a ON a.id = p.leftover_answer_id"
            ))} == {(txn_type.value, answer.value) for txn_type, answer in _ALLOWED}
