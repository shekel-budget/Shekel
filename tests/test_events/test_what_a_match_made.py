"""What a match created is read by the bank line, each fact from its own column.

As :mod:`.test_reading` does for money that moved: the whole of what is read is checked against
what the doors were asked for.  The two counters and the handing on, which no key holds to
another row, are then changed by SQL one at a time, and that reading and no other has to change.
"""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.statement_match import accept_match, release_match
from tests._events import Made, Plan, all_made, made_by, matched, purchases_of

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank line and presses
# Add or Transfer on it (``tests/_events/_acts.py`` imports the first so too).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_purchase_in_a_minted_envelope,
    a_scope,
    a_submission,
    an_import,
)
from tests.test_services.test_statement_match.test_transfer._helpers import a_line, make

from ._plans import a_plan, day_of, savings_of


def _pressed(seed_user):
    """Press Transfer on checking's -$500.00 line, naming savings.

    Returns:
        ``(savings, line, act, transfer)``.
    """
    savings, line = savings_of(seed_user), a_line(seed_user)
    act = make(seed_user, line, savings)
    db.session.commit()
    return savings, line, act, db.session.query(Transfer).one()


def _change(**columns):
    """Change *columns* of the one stored record by SQL, behind the session's back."""
    sets = ", ".join(f"{name} = :{name}" for name in columns)
    db.session.execute(text(f"UPDATE budget.statement_match_creations SET {sets}"), columns)


def test_a_purchase_and_the_envelope_made_to_hold_it(app, seed_user):
    """Two records, the purchase's by its ref and the envelope's by its row."""
    del app
    line, _ = a_purchase_in_a_minted_envelope(seed_user)
    db.session.commit()
    envelope = db.session.query(Transaction).one()
    [bought] = purchases_of(envelope)
    purchase = Made(
        line_ids=frozenset({line.id}), account_id=seed_user["account"].id,
        owner_id=seed_user["user"].id, what=bought.ref, version=bought.record.version,
        definition_version=None, handed_on=False,
    )

    assert set(made_by(line.id)) == {
        purchase, replace(purchase, what=Plan(envelope.id), version=envelope.version_id),
    }
    assert all_made() == made_by(line.id)


def test_a_transfer(app, seed_user):
    """Named as a transfer, with its own counter and its definition's."""
    del app
    _, line, _, transfer = _pressed(seed_user)

    assert made_by(line.id) == (Made(
        line_ids=frozenset({line.id}), account_id=seed_user["account"].id,
        owner_id=seed_user["user"].id, what=Plan(transfer.id, is_transfer=True),
        version=transfer.version_id, definition_version=transfer.template.version_id,
        handed_on=False,
    ),)


@pytest.mark.parametrize("fact, column", [
    ("version", "created_version_id"),
    ("definition_version", "created_definition_version_id"),
    ("handed_on", "inherited"),
])
def test_a_change_to_one_column_changes_that_fact_alone(app, seed_user, fact, column):
    """No fact is read off another's column."""
    del app
    _, line, _, _ = _pressed(seed_user)
    [before] = made_by(line.id)
    after = True if fact == "handed_on" else 71

    _change(**{column: after})

    assert getattr(before, fact) != after
    assert made_by(line.id) == (replace(before, **{fact: after}),)


def test_a_record_handed_on_is_found_by_the_line_that_has_it(app, seed_user):
    """Checking's match made the transfer; undone, its record is on savings' line."""
    del app
    savings, line, act, transfer = _pressed(seed_user)
    theirs = a_line(seed_user, account=savings, amount="500.00", posted_on=day_of(seed_user, 7))
    matched(theirs, transfer)
    db.session.commit()
    [before] = made_by(line.id)
    assert not made_by(theirs.id)

    release_match(act.match_id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()

    assert not made_by(line.id)
    assert made_by(theirs.id) == (replace(
        before, line_ids=frozenset({theirs.id}), account_id=savings.id, handed_on=True,
    ),)


def test_a_match_of_two_lines_answers_for_each(app, seed_user):
    """Bills of $70.00 and $50.00, lines of $80.00 and $45.00: a row was made for the $5.00."""
    del app
    bills = [
        a_plan(seed_user, "Electric", Decimal("70.00")),
        a_plan(seed_user, "Water", Decimal("50.00")),
    ]
    statement = an_import(seed_user)
    first, second = (
        a_bank_line(seed_user, statement, amount=amount, posted_on=day_of(seed_user, 2))
        for amount in ("-80.00", "-45.00")
    )
    scope = a_scope(seed_user)
    accept_match(a_submission(
        scope, lines=[first, second], transactions=bills, residual="-5.00",
    ), scope)

    [made] = made_by(first.id)

    assert made.line_ids == {first.id, second.id}
    assert made.what not in {Plan(bill.id) for bill in bills}
    assert made_by(second.id) == (made,)


def test_every_record_is_told_oldest_first(app, seed_user):
    """Two transfers made one after the other, the later on the earlier day."""
    del app
    savings, line, _, _ = _pressed(seed_user)
    later = a_line(seed_user, amount="-75.00", posted_on=day_of(seed_user, 1))
    make(seed_user, later, savings)
    db.session.commit()

    assert all_made() == made_by(line.id) + made_by(later.id)


def test_a_match_of_what_was_there_made_nothing(app, seed_user):
    """A bill the owner planned, matched to its line."""
    del app
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-120.00", posted_on=day_of(seed_user, 2),
    )
    matched(line, a_plan(seed_user, "Electric", Decimal("120.00")))

    assert not made_by(line.id)
    assert not all_made()
