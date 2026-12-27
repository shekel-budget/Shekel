"""A match may not lose its bank lines, and the migration deletes the acts that already had."""

import pytest
import sqlalchemy.exc

from tests._explained import payment_is_explained
from tests._test_helpers import load_migration_module, run_migration_callable

from ._helpers import (
    _another_account,
    _a_line,
    _a_match,
    _rows,
    _a_member,
    _a_transaction,
    _an_entry,
)

#: step#7250's revision, which requires a match to name one of its own records.
_THE_REST = load_migration_module(
    "a7c41e9b5d20_a_match_names_the_record_that_takes_the_rest.py",
)


class TestAMatchMayNotLoseItsBankLines:
    """Plan step **bank_import:X-f6a-4**: the asymmetry is the whole point.

    Losing APP ROWS was visible, so those keys still cascaded when this was
    written, and refusing there would have refused an ordinary delete because of
    a record the user cannot see from the row they are deleting.  They are NO
    ACTION now, and the act that takes a row off the books withdraws the match.

    Losing BANK LINES was not visible.  A match with no line asserts nothing
    about a bank, so ``accepted_groups`` cannot render it and no release button
    ever exists for it, while the reader of what a match explains reads the member rows
    directly and goes on reporting its transactions as already matched -- which
    takes those rows out of every future proposal, permanently and invisibly.
    MEASURED on a production clone 2026-08-20, before the constraint changed:
    deleting one import took 361 lines and left the act standing with 0 line
    members and 1 transaction member.
    """

    def test_deleting_a_line_a_match_names_is_refused(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL for the ``NO ACTION`` key.

        The undo door releases the match first, so nothing in ordinary use
        reaches this -- which is exactly why it is asserted at the database
        tier, the only place that can see a future writer skipping that door.
        """
        line = _a_line(db, seed_user)
        match = _a_match(db, seed_user)
        _a_member(db, match, bank_statement_line_id=line.id)

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            db.session.execute(db.text(
                "DELETE FROM budget.bank_statement_lines WHERE id = :id"
            ), {"id": line.id})
            db.session.flush()

        assert "fk_statement_match_members_line_account" in str(caught.value)

    def test_deleting_the_IMPORT_of_a_matched_line_is_refused(
        self, app, db, seed_user,
    ):
        """The cascade from the import reaches the same refusal.

        This is the path the repair door takes, and the one the measurement
        above walked: without the constraint the import delete succeeded and
        shredded the membership.
        """
        line = _a_line(db, seed_user)
        match = _a_match(db, seed_user)
        _a_member(db, match, bank_statement_line_id=line.id)
        [sighting] = line.sightings

        with pytest.raises(sqlalchemy.exc.IntegrityError):
            db.session.execute(db.text(
                "DELETE FROM budget.statement_imports WHERE id = :id"
            ), {"id": sighting.import_id})
            db.session.flush()

    def test_an_UNMATCHED_line_still_deletes_freely(
        self, app, db, seed_user,
    ):
        """The refusal is about the match, not about bank lines in general.

        A guard that refused every line delete would make the repair door
        impossible, which is the opposite of what X-f6a-4 is for.
        """
        line = _a_line(db, seed_user)

        db.session.execute(db.text(
            "DELETE FROM budget.bank_statement_lines WHERE id = :id"
        ), {"id": line.id})
        db.session.flush()

        # Counted in the DATABASE, not read back through the session: the
        # identity map still holds the object a raw DELETE removed, so
        # ``session.get`` would answer from memory and pass whatever happened.
        assert _rows(db, "budget.bank_statement_lines", line.id) == 0

    def test_deleting_the_ACCOUNT_still_cascades_everything(
        self, app, db, seed_user,
    ):
        """Why ``NO ACTION`` and not ``RESTRICT``, asserted rather than argued.

        Both refuse the delete above; ``RESTRICT`` is checked per row as the
        delete happens, where ``NO ACTION`` defers to the end of the statement.
        A whole-account delete cascades to ``statement_matches`` (taking its
        members) and to ``statement_imports`` (taking its lines) inside ONE
        statement, and only the deferred check tolerates that ordering.

        Staged below step#7250's revision.  A match has held a record since,
        and the record refuses its account's delete before this key is asked.
        """
        other = _another_account(db, seed_user, name="Doomed Checking")
        line = _a_line(db, seed_user, account=other)
        run_migration_callable(_THE_REST.downgrade, db.session)
        match_id = db.session.execute(db.text(
            "WITH act AS ("
            "  INSERT INTO budget.statement_matches (account_id, user_id, filed_at_import) "
            "  VALUES (:account, :owner, false) RETURNING id) "
            "INSERT INTO budget.statement_match_members "
            "  (match_id, account_id, bank_statement_line_id) "
            "SELECT id, :account, :line FROM act RETURNING match_id"
        ), {
            "account": other.id, "owner": seed_user["user"].id, "line": line.id,
        }).scalar_one()

        db.session.execute(db.text(
            "DELETE FROM budget.accounts WHERE id = :id"
        ), {"id": other.id})
        db.session.flush()

        assert _rows(db, "budget.bank_statement_lines", line.id) == 0
        assert _rows(db, "budget.statement_matches", match_id) == 0
        assert _rows(db, "budget.statement_match_members", None,
                     "account_id", other.id) == 0


class TestTheMigrationRepairsWhatTheConstraintCannotSee:
    """Plan step **bank_import:X-f6a-4**: a foreign key cannot see an absence.

    ``ADD CONSTRAINT FOREIGN KEY`` validates dangling REFERENCES.  A match with
    ZERO line members breaks no reference -- it is a missing row, not a wrong
    one -- so the constraint stops the state being PRODUCED and says nothing
    about databases that already carry it.  And the recipe was published: the
    refusal message this arc shipped before the repair door told the owner the
    situation "needs a human before anything overwrites it", and hand-run SQL
    against ``statement_imports`` is exactly what makes one.

    Migration ``e4a7c0f13b92`` therefore deletes such acts before it swaps the
    key.  Measured on the 2026-08-20 production clone: **0** of them, because
    production holds no imports at all -- so the statement is a no-op there and
    exists for the databases that are not production.  Found by adversarial
    financial review 2026-08-20.
    """

    #: The migration's own repair statement, read from the migration rather
    #: than restated -- a second spelling here would let the two drift, and the
    #: one that matters is the one that runs at deploy.
    _REPAIR = load_migration_module(
        "e4a7c0f13b92_a_match_may_not_lose_its_bank_lines.py",
    )._REPAIR_LINELESS_ACTS

    def test_it_deletes_an_act_that_holds_no_bank_line(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL: the state the constraint alone would leave standing.

        Developer confirmation 2026-09-22 (rule 5): "Confirm all four groups -- all four are
        rule-5 re-expressions under R-CC45."
        """
        movement = _an_entry(
            db, seed_user, _a_transaction(db, seed_user), covers_settlement=True,
        )
        lineless = _a_match(db, seed_user)
        _a_member(db, lineless, transaction_entry_id=movement.id)
        db.session.flush()

        db.session.execute(db.text(self._REPAIR))
        db.session.flush()

        assert _rows(db, "budget.statement_matches", lineless.id) == 0
        assert _rows(db, "budget.statement_match_members", None,
                     "match_id", lineless.id) == 0

    def test_it_leaves_an_act_that_HOLDS_one_alone(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL against over-deleting: a real match must survive.

        Developer confirmation 2026-09-22 (rule 5): "Confirm all four groups -- all four are
        rule-5 re-expressions under R-CC45."
        """
        line = _a_line(db, seed_user)
        movement = _an_entry(
            db, seed_user, _a_transaction(db, seed_user), covers_settlement=True,
        )
        held = _a_match(db, seed_user, holding=movement)
        _a_member(db, held, bank_statement_line_id=line.id)
        db.session.flush()

        db.session.execute(db.text(self._REPAIR))
        db.session.flush()

        assert _rows(db, "budget.statement_matches", held.id) == 1
        assert _rows(db, "budget.statement_match_members", None,
                     "match_id", held.id) == 2

    def test_it_frees_the_rows_the_lineless_act_was_claiming(
        self, app, db, seed_user,
    ):
        """MONEY-ADJACENT: this is what the deletion is FOR.

        A lineless act is invisible on the review screen and yet still claims
        its records (``money_moved.explained``), so those rows can never
        be offered or matched again.  Freeing them is the point of removing it,
        not a side effect.

        The act names the row's PAYMENT, the one app-side member shape since
        plan step ``credit_card:CC-5-4a-2`` (ruling **R-CC45**); it named the
        row through the dropped column until then.
        Developer confirmation 2026-09-22 (rule 5): "Confirm all four groups -- all four are
        rule-5 re-expressions under R-CC45."
        """
        txn = _a_transaction(db, seed_user)
        payment = _an_entry(db, seed_user, txn, covers_settlement=True)
        lineless = _a_match(db, seed_user)
        _a_member(db, lineless, transaction_entry_id=payment.id)
        db.session.flush()
        assert payment_is_explained(txn)

        db.session.execute(db.text(self._REPAIR))
        db.session.flush()
        db.session.expire_all()

        assert not payment_is_explained(txn)
