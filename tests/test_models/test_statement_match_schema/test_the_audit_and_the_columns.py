"""The new tables are audited, the old marker column is gone, and an act records who consented to
it.
"""

import pytest
import sqlalchemy.exc

from app.audit_infrastructure import AUDITED_TABLES
from app.models.statement_match import StatementMatch

from tests._test_helpers import a_match_of_one_purchase

from ._helpers import _MIGRATION, _a_transaction, _an_entry


class TestTheMigrationAndTheAuditListAgree:
    """The migration's own list of new audited tables is not a second copy."""

    def test_every_new_table_is_audited(self, app, db):
        """A table the migration attaches a trigger to must be listed.

        The migration names its new tables in ``_AUDITED_NEW_TABLES`` and
        ``app.audit_infrastructure`` names every audited table; two lists that
        must agree are two lists that can drift, so the agreement is a test
        rather than a convention.
        """
        audited = {name for schema, name in AUDITED_TABLES if schema == "budget"}
        assert set(_MIGRATION._AUDITED_NEW_TABLES) <= audited

    def test_every_new_table_carries_its_trigger(self, app, db):
        """The trigger is attached, under the name the health check enumerates."""
        for table in _MIGRATION._AUDITED_NEW_TABLES:
            found = db.session.execute(
                db.text(
                    "SELECT 1 FROM pg_trigger g "
                    "JOIN pg_class t ON t.oid = g.tgrelid "
                    "JOIN pg_namespace n ON n.oid = t.relnamespace "
                    "WHERE n.nspname = 'budget' AND t.relname = :table "
                    "AND g.tgname = :trigger"
                ),
                {"table": table, "trigger": f"audit_{table}"},
            ).scalar()
            assert found == 1, f"budget.{table} carries no audit trigger"


class TestTheCreationsTableIsAudited:
    """Every new table in ``budget`` carries the audit trigger."""

    def test_it_is_on_the_audited_list(self, app, db):
        """``app.audit_infrastructure.AUDITED_TABLES`` names it."""
        assert ("budget", "statement_match_creations") in AUDITED_TABLES

    def test_it_carries_its_trigger(self, app, db):
        """Under the name the deploy's trigger check enumerates."""
        found = db.session.execute(
            db.text(
                "SELECT 1 FROM pg_trigger g "
                "JOIN pg_class t ON t.oid = g.tgrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE n.nspname = 'budget' "
                "AND t.relname = 'statement_match_creations' "
                "AND g.tgname = 'audit_statement_match_creations'"
            ),
        ).scalar()
        assert found == 1


class TestTheOldMarkerIsGone:
    """``statement_match_members.created_version_id`` was DROPPED.

    Two relations in one column is what left the create-a-purchase arm's
    container unrecordable; a column left behind would be a second place for a
    writer to put the fact and for a reader to miss it.
    """

    def test_the_column_no_longer_exists(self, app, db):
        """Asked of the catalogue, which is the only tier that can see it."""
        found = db.session.execute(
            db.text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = 'budget' "
                "AND table_name = 'statement_match_members' "
                "AND column_name = 'created_version_id'"
            ),
        ).scalar()
        assert found == 0


class TestAnActRecordsWhoConsentedToIt:
    """``filed_at_import``, ruling **R-GT**, plan step ``bank_import:X-gd-2``.

    A standing rule is the owner's consent given ONCE (ruling **R-GH**), so an
    act performed under one is still consented to -- but it is a different fact
    from a tick, and the receipt an application owes (ruling **R-GI**) has to be
    able to say which.  WHICH rule is deliberately not stored: the matched line
    carries the account and the merchant, which is exactly the rule's key.

    **No writer sets it TRUE until plan step ``bank_import:X-ge``**, which
    builds the door that applies a rule at import.  The column ships one leaf
    ahead of that door so the step which MOVES MONEY carries no schema change,
    which is what the cases here can and cannot show: the column holds both
    values and refuses neither, and the DOOR states it.
    """

    def test_an_act_that_STATES_nothing_is_unwritable(
        self, app, db, seed_user,
    ):
        """NOT NULL with no default, and this is what that buys.

        A default of ``false`` would be correct for every row that exists today
        and would still be wrong, because the value it supplies is *the owner
        agreed to this*.  A door added later that simply did not think about
        consent would record that they had given it.
        """
        purchase = _an_entry(db, seed_user, _a_transaction(db, seed_user))
        db.session.add(StatementMatch(
            account_id=seed_user["account"].id,
            user_id=seed_user["user"].id,
            rest_entry_id=purchase.id,
        ))

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            db.session.flush()

        assert "filed_at_import" in str(caught.value)

    def test_it_holds_BOTH_answers(self, app, db, seed_user):
        """The firing control: the column records a fact, it does not forbid one.

        Without this the case above would be satisfied by a column that refused
        every value, and the arm ``bank_import:X-ge`` needs -- an act a rule
        performed -- would be unwritable on the day that step ships.

        **It reads the value BACK from the database rather than off the
        instance.**  A first version asserted ``match.filed_at_import is
        applied`` on the object it had just constructed, which re-read the
        attribute Python had set and would have passed against a column that
        was never written at all.  Found by adversarial review 2026-08-26.
        """
        written = {}
        for applied in (False, True):
            written[applied] = a_match_of_one_purchase(
                seed_user, filed_at_import=applied,
            ).id

        db.session.expire_all()
        stored = {
            row.id: row.filed_at_import
            for row in db.session.query(StatementMatch).all()
        }

        assert stored[written[False]] is False
        assert stored[written[True]] is True

    def test_it_carries_no_pointer_to_the_rule_that_acted(self):
        """Ruling **R-GT**'s other half, graded as an ABSENCE.

        A foreign key to ``budget.merchant_rules`` would store a pointer the
        matched line already determines, and would force a choice none of whose
        arms is right: ``CASCADE`` deletes money records when a rule is
        restated away, ``SET NULL`` claims the owner ticked it, ``RESTRICT``
        refuses to change a rule that ever fired -- which is the dead end
        finding **N-302** records one arc over.

        Asked of the MAPPING rather than of a row, because what is being
        graded is that no such column was added: a case over data could pass
        while the column sat there unused, and the next person to want a rule
        id would find it and fill it in.
        """
        columns = set(StatementMatch.__table__.columns.keys())
        # Every table this act's columns point AT, read off the mapping rather
        # than matched by name.  A first version asked whether any column name
        # CONTAINED "rule_id", which a column called ``standing_rule`` or
        # ``applied_rule`` sails straight past -- a substring probe standing in
        # for the question the docstring asks.  Found by adversarial review
        # 2026-08-26.
        referenced = {
            key.column.table.fullname
            for column in StatementMatch.__table__.columns
            for key in column.foreign_keys
        }

        assert "filed_at_import" in columns
        assert "budget.merchant_rules" not in referenced
