"""Migration ``e11ecf940de6`` -- a record of a made transfer keeps its definition's revision.

task#5699 under step#5047.  step#7253 dropped what it built, so each case steps
down through that one first (:func:`_below_the_date`).  They grade the
revision's claims about itself: a record of a transfer must carry the revision
and no other record may, the revision is positive, and the round trip leaves
the schema and the rows it found.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import (
    a_record_of_what_a_match_made,
    a_match_of_one_purchase,
    create_account_of_type,
    create_transfer,
    generate_row_of,
    keep_the_version_of_what_a_match_made,
    load_migration_module,
    make_expense_template,
    run_migration_callable as _run,
)

_MIGRATION = load_migration_module(
    "e11ecf940de6_a_record_of_a_made_transfer_keeps_its_definitions_revision.py",
)

#: The two CHECKs the revision adds, by the names PostgreSQL holds them under.
_WITH_TRANSFER = "ck_statement_match_creations_transfer_definition_version"
_POSITIVE = "ck_statement_match_creations_definition_version_positive"


@pytest.fixture(name="_below_the_date", autouse=True)
def _below_the_date_fixture(request):
    """Every case runs where a record keeps versions."""
    if "seed_user" in request.fixturenames:
        request.getfixturevalue("seed_user")
    keep_the_version_of_what_a_match_made(db.session)


def _checks():
    """The two CHECKs' definitions on the creations table, by name."""
    return dict(db.session.execute(text(
        "SELECT c.conname, pg_get_constraintdef(c.oid) "
        "  FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
        "  JOIN pg_namespace n ON n.oid = t.relnamespace "
        " WHERE n.nspname = 'budget' "
        "   AND t.relname = 'statement_match_creations' "
        "   AND c.conname IN (:with_transfer, :positive)"
    ), {"with_transfer": _WITH_TRANSFER, "positive": _POSITIVE}).all())


def _column():
    """``(is_nullable, data_type, column_default)`` of the revision, or ``None``."""
    found = db.session.execute(text(
        "SELECT is_nullable, data_type, column_default "
        "  FROM information_schema.columns "
        " WHERE table_schema = 'budget' "
        "   AND table_name = 'statement_match_creations' "
        "   AND column_name = 'created_definition_version_id'"
    )).one_or_none()
    return None if found is None else tuple(found)


def _an_act(bundle):
    """One act on *bundle*'s Checking statement, having made nothing yet."""
    return a_match_of_one_purchase(bundle)


def _a_record(match, **columns):
    """The id of one record that *match* made a subject, at revision 1."""
    return a_record_of_what_a_match_made(db.session, match, **columns)


def _a_row(bundle):
    """One row of an expense definition on *bundle*'s Checking."""
    return generate_row_of(
        make_expense_template(
            db.session, bundle, amount="25.00", name="Water",
            category_key="Groceries",
        ),
        bundle["bootstrap_period"],
    )


def _a_transfer(bundle):
    """One Projected $500.00 transfer from *bundle*'s Checking to a savings."""
    savings = create_account_of_type(
        bundle, db.session, "Savings", "Savings",
        anchor_balance=Decimal("0.00"),
    )
    transfer = create_transfer(
        bundle, bundle["account"], savings, bundle["bootstrap_period"],
        amount=Decimal("500.00"),
    )
    db.session.flush()
    return transfer


def test_what_the_revision_built():
    """Nullable integer, no default, and both CHECKs.

    The models built the same until step#7253 dropped the column.
    """
    assert (_column(), _checks()) == (
        ("YES", "integer", None),
        {
            _WITH_TRANSFER: (
                "CHECK (((transfer_id IS NULL) = "
                "(created_definition_version_id IS NULL)))"
            ),
            _POSITIVE: "CHECK ((created_definition_version_id > 0))",
        },
    )


class TestTheRevisionGoesWithATransfer:
    """``ck_statement_match_creations_transfer_definition_version`` and its positive twin."""

    def test_a_record_of_a_transfer_carrying_it_is_admitted(self, seed_user):
        """The Transfer button's record: the transfer, and its definition at revision 1."""
        record = _a_record(
            _an_act(seed_user), transfer_id=_a_transfer(seed_user).id,
            created_definition_version_id=1,
        )

        assert db.session.execute(text(
            "SELECT created_definition_version_id "
            "  FROM budget.statement_match_creations WHERE id = :id"
        ), {"id": record}).scalar_one() == 1

    def test_a_record_of_a_transfer_without_it_is_refused(self, seed_user):
        """Every transfer the button makes has its definition, so its record keeps the revision."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_WITH_TRANSFER):
            _a_record(match, transfer_id=_a_transfer(seed_user).id)
        db.session.rollback()

    def test_a_record_of_a_row_carrying_it_is_refused(self, seed_user):
        """A row's record names no transfer definition, so it holds no such revision."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_WITH_TRANSFER):
            _a_record(
                match, transaction_id=_a_row(seed_user).id,
                created_definition_version_id=1,
            )
        db.session.rollback()

    def test_a_revision_of_zero_is_refused(self, seed_user):
        """A revision is positive, as the subject's own is."""
        match = _an_act(seed_user)

        with pytest.raises(IntegrityError, match=_POSITIVE):
            _a_record(
                match, transfer_id=_a_transfer(seed_user).id,
                created_definition_version_id=0,
            )
        db.session.rollback()


class TestBothDirections:
    """Down takes the revision away and up puts it back; a row's record survives both."""

    def test_the_round_trip_leaves_the_schema_and_the_rows_it_found(self, seed_user):
        """A record of a row, the only kind the upgrade can meet, survives both ways.

        A record of a transfer would hold no revision after the upgrade and
        fail its CHECK, which is why the revision's docstring rests on none
        existing where it runs: the transfer's arm ships in the same release.
        """
        row = _a_row(seed_user)
        record = (_a_record(_an_act(seed_user), transaction_id=row.id), row.id, None)
        held = (_column(), _checks())

        _run(_MIGRATION.downgrade, db.session)

        assert (_column(), _checks()) == (None, {})
        assert db.session.execute(text(
            "SELECT id, transaction_id, transfer_id "
            "  FROM budget.statement_match_creations"
        )).all() == [record]

        _run(_MIGRATION.upgrade, db.session)

        assert (_column(), _checks()) == held
        assert db.session.execute(text(
            "SELECT id, created_definition_version_id "
            "  FROM budget.statement_match_creations"
        )).all() == [(record[0], None)]
