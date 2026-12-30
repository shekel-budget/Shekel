"""What a match explains and what it made are reached through its account or its owner too.

Finding **bank_import:N-358**: the scope is in the JOIN, not in a filter.  Three readers collected
the ids off a match and selected the rows back **by primary key alone**, and every one of them
RENDERS what it returns.  Nothing leaked: each id arrived from a scoped match.  That is safety by
DERIVATION over an open set of future callers, which is the exact ground finding **N-353** was
refused on one function away.

**The remedy is not a clause, it is the relationship**: each subject is reached through both
columns of a composite key the schema holds.  A reader cannot forget it and a new reader
cannot fail to add it, because there is nothing to add.  The bank line and the sides are the
match's own ACCOUNT's; what it made is its OWNER's, since a card's match makes its envelope
on Checking (task#5051).

**What these grade is the PAIR.**  A relationship rebuilt on the single-id
key would still work, still pass every behavioural test in the suite --
the composite key makes the mismatched state unwritable, so no fixture can
produce a row it would return wrongly -- and would silently put the scope
back in the caller's hands.  Only the join's own shape can see that, which
is why it is asserted directly rather than through a rendered page.
"""

import pytest
import sqlalchemy

from app.models.statement_match import StatementMatch, StatementMatchCreation


@pytest.mark.parametrize("model, relation, target, pair, scope", [
    (
        StatementMatch, "line", "bank_statement_lines",
        ("bank_line_id", "id"), ("account_id", "account_id"),
    ),
    (
        StatementMatch, "sides", "financial_event_sides",
        ("id", "match_id"), ("account_id", "account_id"),
    ),
    (
        StatementMatchCreation, "transaction", "transactions",
        ("transaction_id", "id"), ("user_id", "user_id"),
    ),
    (
        StatementMatchCreation, "event", "financial_events",
        ("event_id", "id"), ("user_id", "owner_id"),
    ),
    (
        StatementMatchCreation, "transfer", "transfers",
        ("transfer_id", "id"), ("user_id", "user_id"),
    ),
])
def test_the_join_carries_the_scope(model, relation, target, pair, scope):
    """The scope is one of the two pairs the join is on, and it only reads.

    A writable second path to the same columns is how the id and its scope come apart: the
    writer sets the columns (``money_writer.attach``), and ``viewonly`` is what says this is
    the same fact read back.

    Args:
        model: The mapped class holding the relationship.
        relation: Its attribute name.
        target: The table the relationship reaches.
        pair: The two columns that name the subject, this side's first.
        scope: The two its composite key holds equal, this side's first.
    """
    reached = sqlalchemy.inspect(model).relationships[relation]

    assert reached.mapper.local_table.name == target
    assert {
        (local.name, remote.name) for local, remote in reached.local_remote_pairs
    } == {pair, scope}
    assert reached.viewonly
