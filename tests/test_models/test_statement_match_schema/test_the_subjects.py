"""A member names exactly one subject, a subject belongs to at most one match, and a reader reaches
it through the account too.
"""

import pytest
import sqlalchemy.exc

from app.models.statement_match import StatementMatchCreation, StatementMatchMember

from ._helpers import _a_line, _a_match, _a_member, _a_transaction, _an_entry


class TestAMemberNamesExactlyOneSubject:
    """``ck_statement_match_members_one_subject`` -- the exclusive arc."""

    def test_naming_no_subject_is_refused(self, app, db, seed_user):
        """A membership of nothing is a row every reader has to skip."""
        match = _a_match(db, seed_user)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_member(db, match)

        assert "ck_statement_match_members_one_subject" in str(caught.value)

    def test_naming_two_subjects_is_refused(self, app, db, seed_user):
        """A member on both sides makes the match's two halves unreadable.

        The app's side is a MOVEMENT since the row column went (plan step
        ``credit_card:CC-5-4a-2``, ruling **R-CC45**); this named a row
        through that column until then.
        Developer confirmation 2026-09-22 (rule 5): "Confirm all four groups -- all four are
        rule-5 re-expressions under R-CC45."
        """
        match = _a_match(db, seed_user)
        line = _a_line(db, seed_user)
        movement = _an_entry(
            db, seed_user, _a_transaction(db, seed_user), covers_settlement=True,
        )

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_member(
                db, match,
                bank_statement_line_id=line.id,
                transaction_entry_id=movement.id,
            )

        assert "ck_statement_match_members_one_subject" in str(caught.value)

    def test_naming_one_subject_is_accepted(self, app, db, seed_user):
        """The control: the arm admits the only shape a member may take."""
        match = _a_match(db, seed_user)
        line = _a_line(db, seed_user)

        _a_member(db, match, bank_statement_line_id=line.id)

        assert db.session.query(StatementMatchMember).filter_by(
            bank_statement_line_id=line.id,
        ).count() == 1


class TestASubjectBelongsToAtMostOneMatch:
    """The two partial unique indexes."""

    def test_one_line_in_two_matches_is_refused(self, app, db, seed_user):
        """One bank line explained twice, with both acts looking complete."""
        line = _a_line(db, seed_user)
        _a_member(db, _a_match(db, seed_user), bank_statement_line_id=line.id)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_member(
                db, _a_match(db, seed_user), bank_statement_line_id=line.id,
            )

        assert "uq_statement_match_members_line" in str(caught.value)

    def test_one_movement_in_two_matches_is_refused(
        self, app, db, seed_user,
    ):
        """One app movement claimed by two statements.

        It asked the same of a ROW and ``uq_statement_match_members_transaction``
        until plan step ``credit_card:CC-5-4a-2`` (ruling **R-CC45**) dropped
        that column with its index: a member names a movement, and a row is
        named through its one payment.
        Developer confirmation 2026-09-22 (rule 5): "Confirm all four groups -- all four are
        rule-5 re-expressions under R-CC45."
        """
        movement = _an_entry(
            db, seed_user, _a_transaction(db, seed_user), covers_settlement=True,
        )
        _a_member(
            db, _a_match(db, seed_user), transaction_entry_id=movement.id,
        )

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            _a_member(
                db, _a_match(db, seed_user), transaction_entry_id=movement.id,
            )

        assert "uq_statement_match_members_entry" in str(caught.value)

    def test_two_members_naming_no_line_do_not_collide(
        self, app, db, seed_user,
    ):
        """The index is PARTIAL, and this is what that buys.

        Every member leaves one of the two columns NULL, so a non-partial
        index would let the FIRST member of the second match collide with the
        first member of the first on a column neither of them names.  (Three
        columns until plan step ``credit_card:CC-5-4a-2`` dropped the row's,
        ruling **R-CC45**; this staged a row member until then.)
        Developer confirmation 2026-09-22 (rule 5): "Confirm all four groups -- all four are
        rule-5 re-expressions under R-CC45."
        """
        movement = _an_entry(
            db, seed_user, _a_transaction(db, seed_user), covers_settlement=True,
        )
        line = _a_line(db, seed_user)

        match = _a_match(db, seed_user, holding=movement)
        _a_member(db, match, bank_statement_line_id=line.id)

        assert db.session.query(StatementMatchMember).count() == 2


class TestASubjectIsReachedThroughItsScopeToo:
    """Finding **bank_import:N-358**: the scope is in the JOIN, not in a filter.

    Plan step ``bank_import:X-gf-2``.  Three readers collected the ids off a
    scoped act's members and creations and selected the rows back **by primary
    key alone** -- ``_accepted_view._by_id`` over bank lines, transactions and
    purchases, and ``_release.warm_subjects`` over the last two -- and every
    one of them RENDERS what it returns.  Nothing leaked: each id arrives from
    ``acts_of(owner_id, account_id)``, which is scoped.  That is safety by
    DERIVATION over an open set of future callers, which is the exact ground
    finding **N-353** was refused on one function away.

    **The remedy is not a clause, it is the relationship**: each subject is
    reached through the composite foreign key the schema already holds, so
    the generated SQL reads ``ON subject.id = member.<id> AND
    subject.account_id = member.account_id``.  A reader cannot forget it and a
    new reader cannot fail to add it, because there is nothing to add.

    **A created ROW is reached through its OWNER since task#5051**,
    whose key it is: an act on a card's statement makes its envelope on
    Checking, so the account is not a fact the two share.

    **What these grade is the PAIR.**  A relationship rebuilt on the single-id
    key would still work, still pass every behavioural test in the suite --
    the composite key makes the mismatched state unwritable, so no fixture can
    produce a row it would return wrongly -- and would silently put the scope
    back in the caller's hands.  Only the join's own shape can see that, which
    is why it is asserted directly rather than through a rendered page.
    """

    @pytest.mark.parametrize("model, relation, target, scope", [
        (StatementMatchMember, "line", "bank_statement_lines", "account_id"),
        (StatementMatchMember, "entry", "transaction_entries", "account_id"),
        (StatementMatchCreation, "transaction", "transactions", "user_id"),
        (StatementMatchCreation, "entry", "transaction_entries", "account_id"),
    ])
    def test_the_join_carries_the_scope(
        self, app, model, relation, target, scope,
    ):
        """The scope column is one of the two the join pairs.

        Args:
            app: The application, for the mapper configuration.
            model: The mapped class holding the relationship.
            relation: Its attribute name.
            target: The table the relationship reaches.
            scope: The column the subject's composite key holds equal.
        """
        pairs = sqlalchemy.inspect(model).relationships[relation]
        paired = {
            (local.name, remote.name)
            for local, remote in pairs.local_remote_pairs
        }

        assert pairs.mapper.local_table.name == target
        assert (scope, scope) in paired, (
            f"{model.__name__}.{relation} joins on {sorted(paired)}: "
            f"{scope} is not in the join, so the scope is back in whatever "
            f"the caller remembers to filter on"
        )
        assert len(paired) == 2, (
            f"{model.__name__}.{relation} pairs {sorted(paired)}: a subject "
            f"is reached by its id AND its scope, never by one of them"
        )

    @pytest.mark.parametrize("model, relation", [
        (StatementMatchMember, "line"),
        (StatementMatchMember, "entry"),
        (StatementMatchCreation, "transaction"),
        (StatementMatchCreation, "entry"),
    ])
    def test_the_relationship_writes_nothing(self, app, model, relation):
        """It is a READ projection of a key the writer states in columns.

        A writable second path to the same column pair is how the id and the
        account come apart: the accept door sets the columns
        (``money_writer.attach``), and ``viewonly`` is what says this is the same
        fact read back rather than a second way to state it.

        Args:
            app: The application, for the mapper configuration.
            model: The mapped class holding the relationship.
            relation: Its attribute name.
        """
        assert sqlalchemy.inspect(model).relationships[relation].viewonly
