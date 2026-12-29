"""Migration ``a27c4e9b1f83``: the date somebody changed what a match made, for two versions.

step#7253.  Each case makes a thing by a match at head, steps down to where its record keeps the
version it was left at, writes there what the older app or its owner would have, and comes up.

What the audit log says of a write is who was signed in, which the app tells the database at each
request (``app.current_user_id``), so a case writes as somebody by saying who.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.transaction import Transaction
from tests._by_hand import saved_by_hand
from tests._events import Plan, all_made
from tests._filed_lines import a_purchase_in_a_minted_envelope
from tests._made_transfers import a_savings, a_transfer_line, make_transfer, transfers_of
from tests._test_helpers import load_migration_module, run_migration_callable

_MIGRATION = load_migration_module(
    "a27c4e9b1f83_one_date_says_he_changed_what_a_match_made.py",
)

_NEVER_REACHED = 2147483647


def _down():
    """Every record keeps the version its thing was left at, as before this step."""
    run_migration_callable(_MIGRATION.downgrade, db.session)
    db.session.expire_all()


def _up():
    """Every record says when somebody changed its thing."""
    run_migration_callable(_MIGRATION.upgrade, db.session)
    db.session.expire_all()


def _written_by(who, statement, **values):
    """Run *statement* as the request of *who*, or as a migration's where that is ``None``."""
    db.session.execute(
        text("SELECT set_config('app.current_user_id', :who, true)"),
        {"who": "" if who is None else str(who)},
    )
    db.session.execute(text(statement), values)
    db.session.commit()


def _dates():
    """Each record's date, oldest record first."""
    return [made.by_hand_at for made in all_made()]


def _versions():
    """``(version, item's version)`` of each record, oldest first, below the revision."""
    return [tuple(row) for row in db.session.execute(text(
        "SELECT created_version_id, created_definition_version_id "
        "  FROM budget.statement_match_creations ORDER BY id"
    ))]


def _logged_at(table, row_id):
    """When the last write of *row_id* was logged."""
    return db.session.execute(text(
        "SELECT max(executed_at) FROM system.audit_log WHERE table_name = :table AND row_id = :id"
    ), {"table": table, "id": row_id}).scalar_one()


@pytest.fixture(name="owner")
def _owner(seed_user):
    """The owner's id."""
    return seed_user["user"].id


@pytest.fixture(name="envelope")
def _envelope(seed_user):
    """A purchase a match made and the envelope it made to hold it: two records, one match."""
    _, created = a_purchase_in_a_minted_envelope(seed_user)
    db.session.commit()
    return db.session.get(Transaction, created.transaction_id)


@pytest.fixture(name="transfer")
def _transfer(seed_user):
    """The transfer the Transfer button made: one record."""
    make_transfer(seed_user, a_transfer_line(seed_user), a_savings(seed_user))
    db.session.commit()
    (made,) = transfers_of(seed_user)
    return made


class TestWhatAPlansLogSays:
    """The envelope's version moves for the app's writes too, so its log is asked."""

    @pytest.mark.parametrize("change", [
        "name = 'Library fines'", "notes = 'for the late books'", "category_id = NULL",
        "is_override = true",
    ])
    def test_a_field_he_changed(self, owner, envelope, change):
        """Dated by the moment it was written, and the purchase in it with it."""
        _down()
        _written_by(
            owner, f"UPDATE budget.transactions SET {change}, version_id = version_id + 1 "
                   " WHERE id = :id", id=envelope.id,
        )

        _up()

        assert _dates() == [_logged_at("transactions", envelope.id)] * 2

    @pytest.mark.parametrize("who, change", [
        ("owner", "closed_on = closed_on + 1"),
        ("owner", "status_id = (SELECT id FROM ref.statuses WHERE name = 'Projected'), "
                  "closed_on = NULL"),
        (None, "notes = 'a migration wrote it'"),
    ])
    def test_what_is_no_change_of_his(self, owner, envelope, who, change):
        """Closed again by a later line, reopened, or written by a migration."""
        _down()
        _written_by(
            who and owner,
            f"UPDATE budget.transactions SET {change}, version_id = version_id + 1 WHERE id = :id",
            id=envelope.id,
        )

        _up()

        assert _dates() == [None, None]

    def test_the_items_own_change(self, owner, envelope):
        """Its item holds that one row, so a price typed on the item's page is the row's."""
        _down()
        _written_by(
            owner, "UPDATE budget.transaction_templates SET version_id = version_id + 1 "
                   " WHERE id = :id", id=envelope.template_id,
        )

        _up()

        assert _dates() == [_logged_at("transaction_templates", envelope.template_id)] * 2

    @pytest.mark.parametrize("change, his", [
        ("name = 'Library fines'", False), ("category_id = NULL", False), ("notes = 'x'", True),
    ])
    def test_an_item_with_another_row(self, owner, envelope, change, his):
        """The name and category are the item's, which outlives either row; the note is his."""
        _down()
        _another_row_of(envelope)
        _written_by(
            owner, "UPDATE budget.transaction_templates SET version_id = version_id + 1 "
                   " WHERE id = :id", id=envelope.template_id,
        )
        _written_by(
            owner, f"UPDATE budget.transactions SET {change} WHERE id = :id", id=envelope.id,
        )

        _up()

        assert [date is not None for date in _dates()] == [his, his]


def _another_row_of(row):
    """Give *row*'s item a second row, a copy of it in the same paycheck with no purchases."""
    columns = [name for (name,) in db.session.execute(text(
        "SELECT column_name FROM information_schema.columns "
        " WHERE table_schema = 'budget' AND table_name = 'transactions' "
        "   AND is_generated = 'NEVER' AND column_name NOT IN ('id', 'occurs_on', 'is_deleted')"
    ))]
    copied = ", ".join(columns)
    _written_by(
        None, f"INSERT INTO budget.transactions ({copied}, is_deleted) "
              f"SELECT {copied}, true FROM budget.transactions WHERE id = :id", id=row.id,
    )


class TestAVersionThatMoved:
    """Nothing but his save moves a purchase's, or a made transfer's or its item's."""

    def test_a_purchase(self, owner, envelope):
        """And the envelope that was made to hold it is his with it."""
        assert envelope.id is not None
        _down()
        _written_by(owner, "UPDATE budget.transaction_entries SET version_id = version_id + 1")

        _up()

        assert None not in _dates()

    @pytest.mark.parametrize("table", ["transfers", "transfer_templates"])
    def test_a_transfer_or_its_item(self, owner, transfer, table):
        """Its popup writes one and the Transfers page the other."""
        assert transfer.id is not None
        _down()
        _written_by(owner, f"UPDATE budget.{table} SET version_id = version_id + 1")

        _up()

        assert None not in _dates()


def test_nothing_changed(envelope, transfer):
    """Down gives each its subject's present version, and up reads none of them as changed."""
    kept = [made.what for made in all_made()]
    assert {Plan(envelope.id), Plan(transfer.id, is_transfer=True)} < set(kept)

    _down()

    assert [
        (version, item) for version, item in _versions() if item is not None
    ] == [(transfer.version_id, transfer.template.version_id)]
    assert envelope.version_id in [version for version, item in _versions() if item is None]
    # The older app's word for a record another match passed on: it says each match made its own.
    assert db.session.execute(text(
        "SELECT inherited FROM budget.statement_match_creations"
    )).scalars().all() == [False] * 3

    _up()

    assert [made.what for made in all_made()] == kept
    assert _dates() == [None] * 3


def test_a_changed_one_down_and_up_again(transfer):
    """The older app reads it as changed whatever it does to it next, and so does the way back."""
    saved_by_hand(transfer, notes="rainy day")
    before = datetime.now(UTC)

    _down()
    assert _versions() == [(_NEVER_REACHED, _NEVER_REACHED)]
    _up()

    (date,) = _dates()
    assert date >= before
