"""What a match brought into existence: exactly one thing a record, at most one match for each,
held to the match's owner, and the record goes with its subject.

A subject is a budget row, a purchase or a transfer (the Transfer button's, task#5267), and each
class below asks its rule of all three.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.statement_match import StatementMatchCreation
from tests._test_helpers import a_match_of_one_purchase, constraint_name_from, create_transfer

from ._helpers import _a_creation, _a_transaction, _another_account, _rows

#: The column naming each kind of subject, and the table it is in.
_KINDS = {
    "transaction_id": "budget.transactions",
    "event_id": "budget.financial_events",
    "transfer_id": "budget.transfers",
}


def _a_transfer(seed_user):
    """Return a new Projected transfer of $500.00 from the seeded Checking to another account."""
    transfer = create_transfer(
        seed_user, seed_user["account"], _another_account(seed_user, name="Savings"),
        seed_user["bootstrap_period"], amount=Decimal("500.00"),
    )
    db.session.flush()
    return transfer


def _subject(seed_user, kind):
    """The id of a new subject of *kind*, a key of :data:`_KINDS`, that no match made.

    The purchase is one a bank line already shows, whose match says nothing about who made it.
    """
    if kind == "event_id":
        return a_match_of_one_purchase(seed_user).rest_event_id
    return (_a_transaction if kind == "transaction_id" else _a_transfer)(seed_user).id


def _refused(match, **subject):
    """Record that *match* made *subject*: the name of the rule that refuses it."""
    with pytest.raises(IntegrityError) as caught:
        _a_creation(match, **subject)
    return constraint_name_from(caught.value)


class TestACreationNamesExactlyOneThing:
    """``ck_statement_match_creations_one_subject`` -- the exclusive arc.

    **There is no bank-line arm and its ABSENCE is the constraint** (ruling
    **R-GG**): a match cannot bring a line into existence -- an import does
    that, and the line is what the match is ABOUT.
    """

    def test_naming_nothing_is_refused(self, seed_user):
        """A creation of nothing is a row the undo would have to skip."""
        assert _refused(
            a_match_of_one_purchase(seed_user),
        ) == "ck_statement_match_creations_one_subject"

    @pytest.mark.parametrize("first, second", [
        ("transaction_id", "event_id"),
        ("transaction_id", "transfer_id"),
        ("event_id", "transfer_id"),
    ])
    def test_naming_two_is_refused(self, seed_user, first, second):
        """One record cannot say two things were made by one match."""
        assert _refused(a_match_of_one_purchase(seed_user), **{
            kind: _subject(seed_user, kind) for kind in (first, second)
        }) == "ck_statement_match_creations_one_subject"

    @pytest.mark.parametrize("kind, relation", [
        ("transaction_id", "transaction"), ("event_id", "event"), ("transfer_id", "transfer"),
    ])
    def test_naming_one_is_accepted_and_loads(self, seed_user, kind, relation):
        """CONTROL: the arm admits the only shape a creation may take, and reads it back."""
        subject = _subject(seed_user, kind)
        creation = _a_creation(a_match_of_one_purchase(seed_user), **{kind: subject})

        db.session.expire_all()
        assert {column: getattr(creation, column) for column in _KINDS} == (
            dict.fromkeys(_KINDS) | {kind: subject}
        )
        assert getattr(creation, relation).id == subject


class TestASubjectIsMadeByAtMostOneMatch:
    """``uq_statement_match_creations_transaction`` / ``..._event`` / ``..._transfer``.

    Two matches each claiming to have made one thing would each offer to remove
    it, and the second undo would find it gone.
    """

    @pytest.mark.parametrize("kind", _KINDS)
    def test_one_made_by_two_is_refused(self, seed_user, kind):
        """The partial unique index of its kind, shown to fire."""
        subject = _subject(seed_user, kind)
        _a_creation(a_match_of_one_purchase(seed_user), **{kind: subject})

        assert _refused(
            a_match_of_one_purchase(seed_user), **{kind: subject},
        ) == f"uq_statement_match_creations_{kind.removesuffix('_id')}"

    def test_two_of_one_kind_do_not_collide_on_the_others(self, seed_user):
        """Two rows made by two matches: neither names a purchase or a transfer, and both stand."""
        for name in ("Water", "Gas"):
            _a_creation(
                a_match_of_one_purchase(seed_user),
                transaction_id=_a_transaction(seed_user, name=name).id,
            )

        assert db.session.query(StatementMatchCreation).count() == 2


class TestWhatAMatchMadeIsItsOwners:
    """A creation naming another OWNER's row would let one owner's undo delete a budget line
    belonging to another: the composite keys are what make that unwritable.

    **It held the row to the match's ACCOUNT until task#5051**: a match on a credit card's
    statement makes its envelope on Checking, where the spending is budgeted.
    """

    @pytest.mark.parametrize("kind, rule", [
        ("transaction_id", "fk_statement_match_creations_transaction_owner"),
        ("event_id", "fk_statement_match_creations_event_owner"),
        ("transfer_id", "fk_statement_match_creations_transfer_owner"),
    ])
    def test_another_owners_is_refused(self, seed_user, seed_second_user, kind, rule):
        """Shown to fire against a row, a purchase and a transfer that really exist."""
        assert _refused(
            a_match_of_one_purchase(seed_user), **{kind: _subject(seed_second_user, kind)},
        ) == rule

    def test_the_creations_owner_is_its_accounts_owner(self, seed_user, seed_second_user):
        """``fk_statement_match_creations_owner``: a co-located key, not a copy."""
        assert _refused(
            a_match_of_one_purchase(seed_user),
            transaction_id=_a_transaction(seed_second_user, name="Elsewhere").id,
            user_id=seed_second_user["user"].id,
        ) == "fk_statement_match_creations_owner"

    def test_a_creation_is_on_the_account_of_its_match(self, seed_user):
        """``fk_statement_match_creations_match_account``: another of the owner's is refused."""
        assert _refused(
            a_match_of_one_purchase(seed_user),
            transaction_id=_a_transaction(seed_user).id,
            account_id=_another_account(seed_user).id,
        ) == "fk_statement_match_creations_match_account"

    @pytest.mark.parametrize("kind, relation", [
        ("transaction_id", "transaction"), ("transfer_id", "transfer"),
    ])
    def test_one_of_another_account_of_the_owners_is_held_and_loads(
        self, seed_user, kind, relation,
    ):
        """Read back through the relationship, which is what the undo reads.

        A key moved without its join would store the row and load ``None``,
        which the undo takes for a row that has gone.  The match is on neither account of the
        transfer, nor on the row's.
        """
        match = a_match_of_one_purchase(seed_user, _another_account(seed_user))
        subject = _subject(seed_user, kind)
        creation = _a_creation(match, **{kind: subject})

        db.session.expire_all()
        made = getattr(creation, relation)
        assert made.id == subject
        assert match.account_id != seed_user["account"].id


class TestASubjectTakesItsCreationRecordWithIt:
    """``ON DELETE CASCADE`` on every subject key, and it is deliberate.

    A row the owner deletes themselves takes its creation record with it, so
    an undo has nothing to remove and nothing to refuse.  Refusing an ordinary
    delete because of a record the user cannot see from the row they are
    deleting is the dead end finding **N-302** records one table over.
    """

    @pytest.mark.parametrize("kind", _KINDS)
    def test_deleting_the_subject_removes_the_record(self, seed_user, kind):
        """Read from the DATABASE, not the identity map.

        The purchase is taken off its own line first, since a match keeps what it explains.
        """
        subject = _subject(seed_user, kind)
        creation_id = _a_creation(a_match_of_one_purchase(seed_user), **{kind: subject}).id
        if kind == "event_id":
            db.session.execute(text(
                "UPDATE budget.financial_event_shares SET amount = 25.00, "
                "amount_from_match_id = NULL WHERE event_id = :id"
            ), {"id": subject})
            db.session.execute(text(
                "UPDATE budget.financial_event_sides SET match_id = NULL WHERE event_id = :id"
            ), {"id": subject})
            db.session.execute(text(
                "DELETE FROM budget.statement_matches WHERE rest_event_id = :id"
            ), {"id": subject})

        db.session.execute(text(f"DELETE FROM {_KINDS[kind]} WHERE id = :id"), {"id": subject})
        db.session.commit()

        assert _rows(_KINDS[kind], subject) == 0
        assert _rows("budget.statement_match_creations", creation_id) == 0

    def test_ending_the_match_removes_the_record_and_never_the_row(self, seed_user):
        """The match's own key cascades to its record, never on to the row the record names:
        removing that is the undo's decision.
        """
        match = a_match_of_one_purchase(seed_user)
        row_id = _a_transaction(seed_user, name="Kept").id
        creation_id = _a_creation(match, transaction_id=row_id).id
        for statement in (
            "UPDATE budget.financial_event_sides SET match_id = NULL WHERE match_id = :id",
            "DELETE FROM budget.statement_matches WHERE id = :id",
        ):
            db.session.execute(text(statement), {"id": match.id})

        assert _rows("budget.statement_match_creations", creation_id) == 0
        assert _rows("budget.transactions", row_id) == 1
