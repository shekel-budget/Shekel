"""What an act created: exactly one app row per creation, at most one act per subject, a row the
act's owner holds, and the record goes with its subject.
"""

import pytest
import sqlalchemy.exc

from app.models.statement_match import StatementMatchCreation

from ._helpers import _another_account, _a_match, _rows, _a_transaction, _an_entry, _a_creation


class TestACreationNamesExactlyOneAppRow:
    """``ck_statement_match_creations_one_subject`` -- the exclusive arc.

    **There is no bank-line arm and its ABSENCE is the constraint** (ruling
    **R-GG**): a match act cannot bring a line into existence -- an import does
    that, and the line is what the act is ABOUT.  The column this table
    replaced needed a CHECK to say so; here it is unspellable, which is why no
    test below asserts it.
    """

    def test_naming_no_subject_is_refused(self, app, db, seed_user):
        """A creation of nothing is a row the undo would have to skip."""
        match = _a_match(db, seed_user)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_creation(db, match)

        assert "ck_statement_match_creations_one_subject" in str(caught.value)

    def test_naming_two_subjects_is_refused(self, app, db, seed_user):
        """One record cannot say two rows were created by one act."""
        match = _a_match(db, seed_user)
        transaction = _a_transaction(db, seed_user)
        entry = _an_entry(db, seed_user, transaction)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_creation(
                db, match,
                transaction_id=transaction.id,
                transaction_entry_id=entry.id,
            )

        assert "ck_statement_match_creations_one_subject" in str(caught.value)

    def test_a_zero_revision_is_refused(self, app, db, seed_user):
        """``OptimisticLockMixin`` starts every counter at 1.

        A zero would compare equal to nothing the row could ever carry, so an
        undo would silently decline to remove a row it created -- the failure
        mode a NOT NULL alone cannot see.
        """
        match = _a_match(db, seed_user)
        transaction = _a_transaction(db, seed_user)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_creation(
                db, match, transaction_id=transaction.id,
                created_version_id=0,
            )

        assert (
            "ck_statement_match_creations_version_positive" in str(caught.value)
        )

    def test_naming_one_subject_is_accepted(self, app, db, seed_user):
        """The control: the arm admits the only shape a creation may take."""
        match = _a_match(db, seed_user)
        transaction = _a_transaction(db, seed_user)

        _a_creation(db, match, transaction_id=transaction.id)

        assert db.session.query(StatementMatchCreation).count() == 1


class TestASubjectIsCreatedByAtMostOneAct:
    """``uq_statement_match_creations_transaction`` / ``..._entry``.

    Two acts each claiming to have minted one row would each offer to remove
    it, and the second undo would find it gone.
    """

    def test_one_transaction_created_by_two_acts_is_refused(
        self, app, db, seed_user,
    ):
        """The partial unique index, shown to fire."""
        transaction = _a_transaction(db, seed_user)
        _a_creation(db, _a_match(db, seed_user), transaction_id=transaction.id)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_creation(
                db, _a_match(db, seed_user), transaction_id=transaction.id,
            )

        assert "uq_statement_match_creations_transaction" in str(caught.value)

    def test_two_creations_naming_no_entry_do_not_collide(
        self, app, db, seed_user,
    ):
        """The index is PARTIAL: a NULL is not a claim.

        Without the ``WHERE`` clause the second transaction-creation here
        would collide on ``transaction_entry_id IS NULL``, and the table could
        hold exactly one creation of each kind for the whole database.
        """
        first = _a_transaction(db, seed_user, name="Water")
        second = _a_transaction(db, seed_user, name="Gas")

        _a_creation(db, _a_match(db, seed_user), transaction_id=first.id)
        _a_creation(db, _a_match(db, seed_user), transaction_id=second.id)

        assert db.session.query(StatementMatchCreation).count() == 2


class TestACreatedRowIsTheActsOwners:
    """``fk_statement_match_creations_transaction_owner``.

    A creation naming another OWNER's row would let one owner's undo delete a
    budget line belonging to another -- the composite key is what makes that
    unwritable rather than merely unwritten.

    **It held the row to the act's ACCOUNT until plan task plan#5051**, and the
    second case was a refusal: an act on a credit card's statement makes its
    envelope on Checking, where the spending is budgeted.  Developer
    confirmation 2026-12-20 (rule 5), asked with the migration: "Approve both".
    """

    def test_a_creation_naming_another_OWNERS_row_is_refused(
        self, app, db, seed_user, seed_second_user,
    ):
        """Shown to fire against a row that really exists."""
        match = _a_match(db, seed_user)
        foreign = _a_transaction(db, seed_second_user, name="Elsewhere")

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_creation(db, match, transaction_id=foreign.id)

        assert (
            "fk_statement_match_creations_transaction_owner"
            in str(caught.value)
        )

    def test_a_row_on_ANOTHER_ACCOUNT_of_the_owners_is_held_and_LOADS(
        self, app, db, seed_user,
    ):
        """Read back through the relationship, which is what the undo reads.

        A key moved without its join would store the row and load ``None``,
        which the undo takes for a row that has gone.
        """
        other = _another_account(db, seed_user)
        match = _a_match(db, seed_user, account=other)
        elsewhere = _a_transaction(db, seed_user, name="Groceries")
        assert elsewhere.account_id != match.account_id

        creation = _a_creation(db, match, transaction_id=elsewhere.id)

        db.session.expire_all()
        assert creation.transaction is elsewhere

    def test_the_creations_owner_is_its_accounts_owner(
        self, app, db, seed_user, seed_second_user,
    ):
        """``fk_statement_match_creations_owner``: a co-located key, not a copy."""
        match = _a_match(db, seed_user)
        foreign = _a_transaction(db, seed_second_user, name="Elsewhere")

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_creation(
                db, match, transaction_id=foreign.id,
                user_id=seed_second_user["user"].id,
            )

        assert "fk_statement_match_creations_owner" in str(caught.value)

    def test_a_created_PURCHASE_is_still_held_to_the_statements_account(
        self, app, db, seed_user,
    ):
        """The money the bank showed moved on the statement's account."""
        other = _another_account(db, seed_user)
        match = _a_match(db, seed_user, account=other)
        entry = _an_entry(
            db, seed_user, _a_transaction(db, seed_user, name="Groceries"),
        )

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_creation(db, match, transaction_entry_id=entry.id)

        assert (
            "fk_statement_match_creations_entry_account" in str(caught.value)
        )


class TestASubjectTakesItsCreationRecordWithIt:
    """``ON DELETE CASCADE`` on both subject keys, and it is deliberate.

    A row the owner deletes themselves takes its creation record with it, so
    an undo has nothing to remove and nothing to refuse.  Refusing an ordinary
    delete because of a record the user cannot see from the row they are
    deleting is the dead end finding **N-302** records one table over.
    """

    def test_deleting_the_created_row_removes_the_record(
        self, app, db, seed_user,
    ):
        """Read from the DATABASE, not the identity map."""
        match = _a_match(db, seed_user)
        transaction = _a_transaction(db, seed_user, name="Vanishing")
        creation = _a_creation(db, match, transaction_id=transaction.id)
        creation_id = creation.id

        db.session.execute(
            db.text("DELETE FROM budget.transactions WHERE id = :id"),
            {"id": transaction.id},
        )
        db.session.flush()

        assert _rows(
            db, "budget.statement_match_creations", creation_id,
        ) == 0

    def test_deleting_the_ACT_removes_the_record(self, app, db, seed_user):
        """The act's own key cascades too, so a release leaves nothing."""
        match = _a_match(db, seed_user)
        transaction = _a_transaction(db, seed_user, name="Kept")
        creation = _a_creation(db, match, transaction_id=transaction.id)
        creation_id = creation.id

        db.session.execute(
            db.text("DELETE FROM budget.statement_matches WHERE id = :id"),
            {"id": match.id},
        )
        db.session.flush()

        assert _rows(
            db, "budget.statement_match_creations", creation_id,
        ) == 0
        assert _rows(db, "budget.transactions", transaction.id) == 1, (
            "the CASCADE runs from the act to its record, never on to the row "
            "the record names -- removing that is the release DOOR's decision"
        )
