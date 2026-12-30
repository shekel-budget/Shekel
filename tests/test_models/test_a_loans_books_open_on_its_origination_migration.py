"""Revision ``e5b2c8a41f73``: a set-up loan's books open on its origination.

Card step#2436, task#3960, **ruling#3954**.  The revision installs
the loan-origination arm (:data:`app.opening_infrastructure.LOAN_ORIGINATION_ARM`)
over a census and withdraws it over another.  What the arm DOES to a write is
graded in ``tests/test_services/test_books_boundary/test_a_loan_opens_on_its_origination.py``;
what the builders emit for it, in ``test_books_boundary_arms.py`` beside this.
This file grades the revision's text: what it calls, what its downgrade leaves, and the
query each of its refusals hands over.
"""

from __future__ import annotations

import ast

from app.opening_infrastructure import LOAN_ORIGINATION_ARM
from tests._repo_root import REPO_ROOT
from tests._test_helpers import load_migration_module

_MIGRATIONS = REPO_ROOT / "migrations" / "versions"

#: The revision under test.
_REVISION_FILE = "e5b2c8a41f73_a_set_up_loans_books_open_on_its_origination.py"

_REVISION = load_migration_module(_REVISION_FILE)

# The revision's arm sets, each bound once.  They are private to the revision's module by
# design, and grading the revision's own rather than a copy of them is this file's point.

# Pylint: protected-access -- the revision's own arm set, graded directly.
_ARMS_BEFORE = _REVISION._ARMS_BEFORE  # pylint: disable=protected-access
# Pylint: protected-access -- the revision's own arm set, graded directly.
_ARMS_AFTER = _REVISION._ARMS_AFTER  # pylint: disable=protected-access


class TestTheLoanRevisionsText:
    """``e5b2c8a41f73`` installs the loan-origination arm over a census, and
    withdraws it over one.

    The upgrade's census finds a movement or matched line on or before a
    configured loan's origination; the downgrade's finds one on or before a
    loan's governing opening record, a row the arm admitted and the restored
    day refuses.
    """

    def test_the_revision_inlines_no_function_body(self):
        """The arm-explicit builder is what the revision calls, not a copy."""
        tree = ast.parse((_MIGRATIONS / _REVISION_FILE).read_text())
        literals = [
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        ]

        for text in literals:
            assert "LANGUAGE plpgsql" not in text
            assert "LANGUAGE sql" not in text

    def test_its_downgrade_leaves_the_matched_line_revisions_arms(self):
        """Withdrawing the loan arm restores ``d1f6a83c9e47``'s boundary."""
        previous = load_migration_module(
            "d1f6a83c9e47_a_matched_bank_line_cannot_predate_the_books.py"
        )

        # Pylint: protected-access -- the previous revision's own arm set,
        # which this one's downgrade must restore.
        previous_arms = previous._ARMS_AFTER  # pylint: disable=protected-access

        assert _ARMS_BEFORE == previous_arms
        assert _ARMS_AFTER == (*previous_arms, LOAN_ORIGINATION_ARM)

    def test_neither_refusal_hands_over_a_query_its_rollback_changes(self):
        """FIRING CONTROL for a diagnostic answered by the wrong body.

        Each refusal rolls back its own ``CREATE OR REPLACE`` of the books day,
        so a query calling ``budget.account_books_opened_on`` would be answered
        by the OTHER direction's body.  Each spells its rule out instead.
        """
        source = (_MIGRATIONS / _REVISION_FILE).read_text()
        for helper, rule in (
            ("_reject_upgrade_over_violations",
             "m.settled_on <= p.origination_date"),
            ("_reject_downgrade_over_violations",
             "budget.account_openings o WHERE o.account_id = m.account_id"),
        ):
            body = source[source.index(f"def {helper}("):]
            message_text = body[
                body.index("raise RuntimeError("):body.index("\n    )")
            ]
            assert "account_books_opened_on" not in message_text, helper
            assert "books_hold" not in message_text, helper
            assert rule in message_text, helper
