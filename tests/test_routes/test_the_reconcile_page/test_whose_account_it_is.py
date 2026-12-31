"""Every door of the page answers its account's owner, and nobody else.

Each refusal is paired with the same address answering the owner: a door that had moved would
answer 404 to both.
"""

import pytest
from flask import url_for

from app.extensions import db
from tests._made_transfers import a_savings
from tests.test_routes.test_the_reconcile_page._lines import a_line


@pytest.mark.parametrize("door, owner_gets", [
    ("answer_statement_lines", 200),
    ("state_reconcile_merchant_rules", 200),
    ("release_from_reconcile", 200),
    ("unskip_from_reconcile", 302),
])
def test_a_door_that_saves(auth_client, second_auth_client, seed_user, door, owner_gets):
    """A form that names nothing, so what differs is whose account it is."""
    there = url_for(f"accounts.{door}", account_id=seed_user["account"].id)

    assert second_auth_client.post(there).status_code == 404
    assert auth_client.post(there).status_code == owner_gets


@pytest.mark.parametrize("door", [
    "statement_reconcile_match", "statement_reconcile_transfer",
])
def test_a_door_that_reads_one_line(auth_client, second_auth_client, seed_user, door):
    """His own line, and one no page of his could name."""
    savings = a_savings(seed_user)
    line = a_line(seed_user, "Online Transfer", "-500.00")
    picked = {f"other_account-{line.id}": savings.id}

    def there(line_id):
        """The address of *door* for one line of Checking."""
        return url_for(
            f"accounts.{door}", account_id=seed_user["account"].id, line_id=line_id,
        )

    assert second_auth_client.post(there(line.id), data=picked).status_code == 404
    assert auth_client.post(there(line.id), data=picked).status_code == 200
    assert auth_client.post(there(999999), data=picked).status_code == 404


def test_a_line_of_another_account_of_his_is_not_this_pages(auth_client, seed_user):
    """Savings' line asked for under Checking."""
    savings = a_savings(seed_user)
    line = a_line(seed_user, "Interest Paid", "1.25", account=savings)
    db.session.commit()

    asked = auth_client.post(url_for(
        "accounts.statement_reconcile_match",
        account_id=seed_user["account"].id, line_id=line.id,
    ))

    assert asked.status_code == 404
