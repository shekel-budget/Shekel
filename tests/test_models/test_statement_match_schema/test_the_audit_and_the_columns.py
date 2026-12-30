"""The match tables are audited, and a match records who consented to it."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.audit_infrastructure import AUDITED_TABLES
from app.extensions import db
from app.models.statement_match import StatementMatch
from tests._test_helpers import a_match_of_one_purchase


@pytest.mark.parametrize("table", ["statement_matches", "statement_match_creations"])
class TestBothTablesAreAudited:
    """A change to either leaves its trace."""

    def test_it_is_on_the_audited_list(self, table):
        """``app.audit_infrastructure.AUDITED_TABLES`` names it."""
        assert ("budget", table) in AUDITED_TABLES

    def test_it_carries_its_trigger(self, table):
        """Under the name the deploy's trigger check enumerates."""
        found = db.session.execute(
            text(
                "SELECT 1 FROM pg_trigger g "
                "JOIN pg_class t ON t.oid = g.tgrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE n.nspname = 'budget' AND t.relname = :table "
                "AND g.tgname = :trigger"
            ),
            {"table": table, "trigger": f"audit_{table}"},
        ).scalar()
        assert found == 1, f"budget.{table} carries no audit trigger"


class TestAMatchRecordsWhoConsentedToIt:
    """``filed_at_import``, ruling **R-GT**, plan step ``bank_import:X-gd-2``.

    A standing rule is the owner's consent given ONCE (ruling **R-GH**), so an
    act performed under one is still consented to -- but it is a different fact
    from a tick, and the receipt an application owes (ruling **R-GI**) has to be
    able to say which.  WHICH rule is deliberately not stored: the matched line
    carries the account and the merchant, which is exactly the rule's key.
    """

    def test_one_that_states_nothing_is_refused(self, seed_user):
        """NOT NULL with no default, and this is what that buys.

        A default of ``false`` would be wrong whatever the rows say, because the value it supplies
        is *the owner agreed to this*.  A door added later that simply did not think about consent
        would record that they had given it.
        """
        match = a_match_of_one_purchase(seed_user)

        with pytest.raises(IntegrityError) as caught:
            db.session.execute(text(
                "INSERT INTO budget.statement_matches "
                "(account_id, user_id, bank_line_id, rest_share_id, rest_event_id) "
                "SELECT account_id, user_id, bank_line_id, rest_share_id, rest_event_id "
                "FROM budget.statement_matches WHERE id = :match"
            ), {"match": match.id})

        assert caught.value.orig.diag.column_name == "filed_at_import"

    def test_it_holds_both_answers(self, seed_user):
        """CONTROL: the column records a fact, it does not forbid one.

        Read BACK from the database rather than off the instance, which would answer with what
        Python had set.
        """
        written = {}
        for filed in (False, True):
            written[filed] = a_match_of_one_purchase(
                seed_user, filed_at_import=filed,
            ).id

        db.session.expire_all()
        stored = {
            row.id: row.filed_at_import
            for row in db.session.query(StatementMatch).all()
        }

        assert stored == {written[False]: False, written[True]: True}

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
        referenced = {
            key.column.table.fullname
            for column in StatementMatch.__table__.columns
            for key in column.foreign_keys
        }

        assert "budget.bank_statement_lines" in referenced
        assert "budget.merchant_rules" not in referenced
