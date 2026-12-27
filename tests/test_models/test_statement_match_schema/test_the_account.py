"""A match is one account's and its owner's, by composite keys whose target superkeys are pinned by
name.
"""

import pytest
import sqlalchemy.exc

from app.models.statement_match import StatementMatch

from ._helpers import (
    _another_account, _a_line, _a_match, _a_member, _a_transaction, _an_entry,
)


class TestAMatchCannotSpanTwoAccounts:
    """The composite foreign keys, which is what makes the scope structural."""

    def test_a_member_on_another_account_than_its_act_is_refused(
        self, app, db, seed_user,
    ):
        """A membership filed under an account its act does not name."""
        match = _a_match(db, seed_user)
        other = _another_account(db, seed_user)
        line = _a_line(db, seed_user, account=other)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_member(
                db, match,
                account_id=other.id,
                bank_statement_line_id=line.id,
            )

        assert "fk_statement_match_members_match_account" in str(caught.value)

    def test_a_member_naming_another_accounts_line_is_refused(
        self, app, db, seed_user,
    ):
        """The other direction: this account's act, that account's line.

        This is the arm a single-column foreign key could not express, and it
        is the one that matters -- it is how one bank's statement gets booked
        against another account's balance.
        """
        match = _a_match(db, seed_user)
        other = _another_account(db, seed_user, name="Third Checking")
        line = _a_line(db, seed_user, account=other)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_member(db, match, bank_statement_line_id=line.id)

        assert "fk_statement_match_members_line_account" in str(caught.value)


class TestTheSuperkeysExist:
    """The UNIQUE constraints the composite keys target.

    They constrain nothing on their own -- ``id`` is already the primary key on
    both tables -- so no rejection test can see one being dropped.  These pin
    them by NAME, which is what makes the composite keys above buildable.
    """

    @pytest.mark.parametrize("table, constraint", [
        ("bank_statement_lines", "uq_bank_statement_lines_id_account"),
        ("transaction_entries", "uq_transaction_entries_id_account"),
        ("statement_matches", "uq_statement_matches_id_account"),
        ("transactions", "uq_transactions_id_user"),
        ("transaction_templates", "uq_transaction_templates_id_user"),
    ])
    def test_the_superkey_is_present(self, app, db, table, constraint):
        """Each composite key's target exists under the name it is keyed on."""
        found = db.session.execute(
            db.text(
                "SELECT 1 FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE n.nspname = 'budget' AND t.relname = :table "
                "AND c.conname = :constraint AND c.contype = 'u'"
            ),
            {"table": table, "constraint": constraint},
        ).scalar()
        assert found == 1, f"{constraint} is missing from budget.{table}"


class TestAnActsOwnerIsItsAccountsOwner:
    """``fk_statement_matches_owner`` -- the co-located key."""

    def test_an_act_naming_another_user_is_refused(self, app, db, seed_user):
        """A match recorded against an account its claimed owner does not own."""
        from app.models.user import User  # local: schema test only
        from app.services import auth_service

        stranger = User(
            email="matchstranger@shekel.local",
            password_hash=auth_service.hash_password("otherpass"),
            display_name="Stranger",
        )
        db.session.add(stranger)
        db.session.flush()

        purchase = _an_entry(db, seed_user, _a_transaction(db, seed_user))
        db.session.add(StatementMatch(
            account_id=seed_user["account"].id, user_id=stranger.id,
            filed_at_import=False, rest_entry_id=purchase.id,
        ))
        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            db.session.flush()

        assert "fk_statement_matches_owner" in str(caught.value)
