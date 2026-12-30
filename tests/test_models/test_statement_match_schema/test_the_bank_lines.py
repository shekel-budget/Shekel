"""A match explains one bank line, no other match explains it too, and the line's money is money
that is on it.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_match_of_one_purchase, constraint_name_from

from ._helpers import _rows


def _refused_by(statement, **bound):
    """Run *statement* and end the save: the name of the rule that refuses it."""
    db.session.commit()
    with pytest.raises(IntegrityError) as caught:
        db.session.execute(text(statement), bound)
        db.session.commit()
    db.session.rollback()
    return constraint_name_from(caught.value)


def test_a_line_in_two_matches_is_refused(seed_user):
    """One bank line explained twice, with both matches looking complete."""
    first = a_match_of_one_purchase(seed_user)
    second = a_match_of_one_purchase(seed_user)

    assert _refused_by(
        "UPDATE budget.statement_matches SET bank_line_id = :line WHERE id = :match",
        line=first.bank_line_id, match=second.id,
    ) == "uq_statement_matches_bank_line"


class TestTheRestOfTheLineGoesToMoneyThatIsOnIt:
    """Exactly one share takes what the others leave of a line (step#7250)."""

    def test_not_to_a_purchase_of_another_match(self, seed_user):
        """Two $25.00 purchases, each on its own line: neither line's rest is the other's."""
        first = a_match_of_one_purchase(seed_user)
        second = a_match_of_one_purchase(seed_user)

        assert _refused_by(
            "UPDATE budget.statement_matches "
            "SET rest_share_id = :share, rest_event_id = :event WHERE id = :match",
            share=second.rest_share_id, event=second.rest_event_id, match=first.id,
        ) == "fk_statement_matches_rest_side"

    def test_not_to_a_share_of_another_event(self, seed_user):
        """The event is the one on the line, and the share named is no share of it."""
        first = a_match_of_one_purchase(seed_user)
        second = a_match_of_one_purchase(seed_user)

        assert _refused_by(
            "UPDATE budget.statement_matches SET rest_share_id = :share WHERE id = :match",
            share=second.rest_share_id, match=first.id,
        ) == "fk_statement_matches_rest_share"

    def test_not_once_its_money_is_off_the_line(self, seed_user):
        """A match that explains its line by nothing is not stored either."""
        match = a_match_of_one_purchase(seed_user)

        assert _refused_by(
            "UPDATE budget.financial_event_sides SET match_id = NULL WHERE match_id = :match",
            match=match.id,
        ) == "fk_statement_matches_rest_side"


class TestAMatchMayNotLoseItsBankLine:
    """Plan step **bank_import:X-f6a-4**: a line a match explains is not deleted from under it.

    The loss was not visible.  A match with no line asserts nothing about a bank, so the statement
    page cannot draw it and no button to undo it ever exists, while its purchases go on reading as
    already matched, which takes them out of every later suggestion.
    """

    def test_deleting_the_line_is_refused(self, seed_user):
        """The undo ends the match first, so nothing in ordinary use reaches this."""
        match = a_match_of_one_purchase(seed_user)

        assert _refused_by(
            "DELETE FROM budget.bank_statement_lines WHERE id = :line", line=match.bank_line_id,
        ) == "fk_statement_matches_bank_line"

    def test_deleting_its_import_is_refused(self, seed_user):
        """A line goes with its last import, and that delete meets the same refusal.

        Without it, taking an import back took every line of it, the matched ones too.
        """
        match = a_match_of_one_purchase(seed_user)
        [sighting] = match.line.sightings

        assert _refused_by(
            "DELETE FROM budget.statement_imports WHERE id = :id", id=sighting.import_id,
        ) == "fk_statement_matches_bank_line"

    def test_an_unmatched_line_deletes_freely(self, seed_user):
        """CONTROL: the refusal is about the match, not about bank lines in general."""
        line_id = a_bank_line(seed_user, an_import(seed_user)).id

        db.session.execute(text(
            "DELETE FROM budget.bank_statement_lines WHERE id = :id"
        ), {"id": line_id})

        assert _rows("budget.bank_statement_lines", line_id) == 0
