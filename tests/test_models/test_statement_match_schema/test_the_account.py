"""A match is one account's and its owner's, by composite keys whose target superkeys are pinned by
name.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_match_of_one_purchase, constraint_name_from

from ._helpers import _another_account


def test_another_accounts_line_is_refused(seed_user):
    """This account's match, that account's line.

    This is the arm a single-column foreign key could not express, and it is the one that
    matters: it is how one bank's statement gets booked against another account's balance.
    """
    match = a_match_of_one_purchase(seed_user)
    elsewhere = a_bank_line(seed_user, an_import(seed_user, _another_account(seed_user)))

    with pytest.raises(IntegrityError) as caught:
        db.session.execute(text(
            "UPDATE budget.statement_matches SET bank_line_id = :line WHERE id = :match"
        ), {"line": elsewhere.id, "match": match.id})

    assert constraint_name_from(caught.value) == "fk_statement_matches_bank_line"


def test_another_owner_is_refused(seed_user, seed_second_user):
    """A match recorded against an account its claimed owner does not own."""
    match = a_match_of_one_purchase(seed_user)

    with pytest.raises(IntegrityError) as caught:
        db.session.execute(text(
            "UPDATE budget.statement_matches SET user_id = :stranger WHERE id = :match"
        ), {"stranger": seed_second_user["user"].id, "match": match.id})

    assert constraint_name_from(caught.value) == "fk_statement_matches_owner"


@pytest.mark.parametrize("table, constraint", [
    ("bank_statement_lines", "uq_bank_statement_lines_id_account"),
    ("statement_matches", "uq_statement_matches_id_account"),
    ("statement_matches", "uq_statement_matches_id_rest_share"),
    ("transactions", "uq_transactions_id_user"),
    ("transaction_templates", "uq_transaction_templates_id_user"),
])
def test_the_superkey_is_present(table, constraint):
    """Each composite key's target exists under the name it is keyed on.

    These UNIQUE constraints constrain nothing on their own, ``id`` being the primary key on each
    table already, so no refusal can show one being dropped.
    """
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
