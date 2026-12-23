"""
Shekel Budget App -- ``budget.card_cash_back_readings`` (step#1038, task#5578)

What the card company's site showed a card's cash back to be on a day
(ruling#5570), stored as a check beside the walk's figure.  These tests pin the
schema half:

* the owner is the card's by key;
* the table is append-only on both tiers: the database refuses an UPDATE, a
  DELETE while the card stands and a TRUNCATE, and the ORM names the refusal;
  the card's disposal still takes its readings with it (the positive control,
  without which a refusal that also refused the cascade would pass);
* a negative figure is storable: the walk it checks goes below zero;
* the table is audited, and the revision round-trips on this test's clone,
  its downgrade refusing while a reading is stored.  Model-against-migration
  drift is the test-database builder's own refusal
  (``scripts.schema_parity.refuse_schema_drift``), and the census of the
  append-only arms is ``test_append_only``'s, which reads
  ``APPEND_ONLY_TABLES``.

Every case that reaches the DEFERRED delete arm COMMITS: a deferred trigger
fires at commit, so a case that asserted on the flush alone would grade
nothing.  Figures are made up.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy import exc, text

from app.audit_infrastructure import AUDITED_TABLES
from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_reading import (
    CardCashBackReading,
    CardCashBackReadingImmutableError,
)
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    refused_by_database_rule,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "3da1e00ab010_a_cards_cash_back_is_read_off_its_site.py",
)


def _card(seed_user, name="Visa"):
    """A committed credit card of *seed_user*'s."""
    card = create_account_of_type(seed_user, db.session, "Credit Card", name)
    db.session.commit()
    return card


def _reading(card, *, cash_back="8.01", read_on=date(2026, 12, 15), **overrides):
    """Stage one reading of *card*; returns it flushed."""
    row = CardCashBackReading(
        account_id=card.id,
        user_id=card.user_id,
        read_on=read_on,
        cash_back=Decimal(cash_back),
    )
    for column, value in overrides.items():
        setattr(row, column, value)
    db.session.add(row)
    db.session.flush()
    return row


class TestTheRow:
    """The owner key, and the figure's range."""

    def test_another_owner_is_unstorable(self, app, seed_user, seed_second_user):
        """A reading of the card naming another owner: refused at flush."""
        with app.app_context():
            card = _card(seed_user)
            with pytest.raises(
                exc.IntegrityError, match="fk_card_cash_back_readings_owner",
            ):
                _reading(card, user_id=seed_second_user["user"].id)
            db.session.rollback()

    def test_a_negative_figure_is_stored(self, app, seed_user):
        """The site may show the walk's negative range, and it is kept as read."""
        with app.app_context():
            card = _card(seed_user)
            row_id = _reading(card, cash_back="-0.95").id
            db.session.commit()
            stored = db.session.execute(text(
                "SELECT cash_back FROM budget.card_cash_back_readings WHERE id = :i"
            ), {"i": row_id}).scalar()
            assert stored == Decimal("-0.95")


class TestTheAppendOnlyRefusal:
    """What the shared trigger refuses on the table, and what it PERMITS."""

    def test_a_raw_UPDATE_is_refused(self, app, seed_user):
        """The UPDATE arm.  The row is asserted present first: an UPDATE
        matching nothing fires no row trigger and would read as a pass."""
        with app.app_context():
            row_id = _reading(_card(seed_user)).id
            db.session.commit()
            assert db.session.get(CardCashBackReading, row_id) is not None

            with refused_by_database_rule("append-only; UPDATE rejected"):
                db.session.execute(text(
                    "UPDATE budget.card_cash_back_readings "
                    "SET cash_back = 9.99 WHERE id = :i"
                ), {"i": row_id})
            db.session.rollback()
            assert db.session.get(CardCashBackReading, row_id).cash_back == (
                Decimal("8.01")
            )

    def test_a_reading_may_NOT_be_picked_off_while_its_card_stands(
        self, app, seed_user,
    ):
        """The DELETE arm, refused at COMMIT."""
        with app.app_context():
            row_id = _reading(_card(seed_user)).id
            db.session.commit()

            db.session.execute(text(
                "DELETE FROM budget.card_cash_back_readings WHERE id = :i"
            ), {"i": row_id})
            with refused_by_database_rule("append-only; DELETE rejected"):
                db.session.commit()
            db.session.rollback()
            assert db.session.get(CardCashBackReading, row_id) is not None

    def test_TRUNCATE_is_refused(self, app):
        """The statement arm, the one spelling no row trigger sees."""
        with app.app_context():
            with refused_by_database_rule("TRUNCATE rejected"):
                db.session.execute(text("TRUNCATE budget.card_cash_back_readings"))
            db.session.rollback()

    def test_the_ORM_names_the_refusal(self, app, seed_user):
        """The listener pair: a named Shekel exception at the call site."""
        with app.app_context():
            row_id = _reading(_card(seed_user)).id
            db.session.commit()

            db.session.get(CardCashBackReading, row_id).cash_back = Decimal("1.00")
            with pytest.raises(
                CardCashBackReadingImmutableError, match="UPDATE rejected",
            ):
                db.session.flush()
            db.session.rollback()

            db.session.delete(db.session.get(CardCashBackReading, row_id))
            with pytest.raises(
                CardCashBackReadingImmutableError, match="DELETE rejected",
            ):
                db.session.flush()
            db.session.rollback()

    def test_a_card_takes_its_readings_with_it(self, app, seed_user):
        """Positive control: the card's disposal still passes, at COMMIT.

        Asserts the ROWS are gone rather than that nothing raised, since a
        cascade that did nothing passes the weaker claim.
        """
        with app.app_context():
            card = _card(seed_user, name="Disposable Visa")
            ids = (card.id, _reading(card).id)
            db.session.commit()
            db.session.expunge_all()

            db.session.execute(text(
                "DELETE FROM budget.accounts WHERE id = :id"
            ), {"id": ids[0]})
            db.session.commit()

            assert db.session.get(Account, ids[0]) is None
            assert db.session.get(CardCashBackReading, ids[1]) is None


class TestAuditAndMigration:
    """The audit trigger, and the revision's round trip on this test's clone."""

    #: Everything the revision makes, by name: the table, its index, its
    #: three append-only arms and its audit trigger.
    _CENSUS = sqlalchemy.text(
        "SELECT "
        "to_regclass('budget.card_cash_back_readings') IS NOT NULL, "
        "to_regclass('budget.idx_card_cash_back_readings_account') IS NOT NULL, "
        "(SELECT count(*) FROM pg_trigger t "
        " JOIN pg_class c ON c.oid = t.tgrelid "
        " WHERE c.relname = 'card_cash_back_readings' "
        " AND t.tgname LIKE 'ck\\_append\\_only%'), "
        "(SELECT count(*) FROM pg_trigger "
        " WHERE tgname = 'audit_card_cash_back_readings'), "
        "(SELECT count(*) FROM pg_proc p "
        " JOIN pg_namespace n ON n.oid = p.pronamespace "
        " WHERE n.nspname = 'budget' "
        " AND p.proname = 'refuse_append_only_change')"
    )

    def test_every_reading_is_audited(self, app, seed_user):
        """``audit_card_cash_back_readings`` records the INSERT, every column."""
        with app.app_context():
            assert ("budget", "card_cash_back_readings") in AUDITED_TABLES
            row_id = _reading(_card(seed_user)).id
            db.session.commit()
            rows = db.session.execute(text(
                "SELECT operation, new_data->>'cash_back', new_data->>'read_on' "
                "FROM system.audit_log "
                "WHERE table_name = 'card_cash_back_readings' AND row_id = :i"
            ), {"i": row_id}).all()
            assert rows == [("INSERT", "8.01", "2026-12-15")]

    def test_the_revision_round_trips(self, app):
        """Down drops all it made and keeps the shared function; up restores it all."""
        with app.app_context():
            assert tuple(db.session.execute(self._CENSUS).one()) == (True, True, 3, 1, 1)
            run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.commit()
            assert tuple(db.session.execute(self._CENSUS).one()) == (False, False, 0, 0, 1)
            run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.commit()
            assert tuple(db.session.execute(self._CENSUS).one()) == (True, True, 3, 1, 1)

    def test_the_downgrade_refuses_while_a_reading_is_stored(self, app, seed_user):
        """It names the card and its count, and drops nothing."""
        with app.app_context():
            card = _card(seed_user)
            _reading(card)
            _reading(card, read_on=date(2026, 12, 18), cash_back="9.40")
            db.session.commit()
            with pytest.raises(
                RuntimeError,
                match=(
                    rf"1 card\(s\) hold cash back readings "
                    rf"\(card {card.id} \(2 reading\(s\)\)\)"
                ),
            ):
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()
            assert tuple(db.session.execute(self._CENSUS).one()) == (True, True, 3, 1, 1)
            assert db.session.query(CardCashBackReading).count() == 2
