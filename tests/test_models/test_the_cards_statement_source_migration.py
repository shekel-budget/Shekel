"""Migration ``a7c3e15d9b42`` -- the credit card's statements get a source.

Plan task plan#5050 of ``bank_import:X-hf`` (plan#1242).  The enum, the seed
file and the migration agreeing about the row's NAME is
``test_posting_ref_seed_parity``'s, and about its LABEL
``test_reads.TestTheOfferedSourcesAreTheUSABLEOnes``'s.  These cases drive both
directions through the migration's own callables and grade its claim about
itself: that the downgrade refuses while anything recorded names the source, and
leaves what it found.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.statement_import import AccountExternalIdentity
from app.services.statement_import import record_statement
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    run_migration_callable as _run,
)
from tests.test_services.test_statement_import import _ofx_builder as ofx

_MIGRATION = load_migration_module(
    "a7c3e15d9b42_the_card_has_a_statement_source.py",
)

_CARD = StatementSourceEnum.CAPITAL_ONE_CARD_OFX


def _sources():
    """``{name: display_name}``, read from the database."""
    return dict(db.session.execute(text(
        "SELECT name, display_name FROM ref.statement_sources"
    )).all())


def _a_card(seed_user):
    """The owner's credit card."""
    return create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("0.00"),
    )


class TestBothDirections:
    """Down removes the one row, up puts it back, and up twice is up once."""

    def test_down_then_up_twice(self, app, db):
        """The label is written out: comparing the row to itself grades nothing."""
        with app.app_context():
            before = _sources()

            _run(_MIGRATION.downgrade, db.session)
            assert before.keys() - _sources().keys() == {_CARD.value}

            _run(_MIGRATION.upgrade, db.session)
            _run(_MIGRATION.upgrade, db.session)
            assert _sources() == before
            assert before[_CARD.value] == "Capital One card -- OFX download"


class TestTheDowngradeRefuses:
    """What the bank said is the owner's to delete, never a downgrade's."""

    def test_while_an_IMPORT_names_the_source(self, app, db, seed_user):
        """One import holding one line: an import, a pairing and a line id."""
        with app.app_context():
            card = _a_card(seed_user)
            record_statement(
                account_id=card.id, user_id=seed_user["user"].id, source=_CARD,
                file_name="card.ofx", payload=ofx.build(
                    [ofx.line(date(2026, 3, 9), "-5.00", "GROCER")],
                    balance="-5.00",
                ),
            )
            before = _sources()

            with pytest.raises(RuntimeError, match=r"^3 row\(s\) recorded"):
                _run(_MIGRATION.downgrade, db.session)

            assert _sources() == before

    def test_while_only_a_PAIRING_names_it(self, app, db, seed_user):
        """A row the RESTRICT key would refuse in the database's own words."""
        with app.app_context():
            db.session.add(AccountExternalIdentity(
                account_id=_a_card(seed_user).id,
                user_id=seed_user["user"].id,
                source_id=ref_cache.statement_source_id(_CARD),
                external_account_id=ofx.ACCOUNT_IDENTITY,
            ))
            db.session.flush()

            with pytest.raises(RuntimeError, match=r"^1 row\(s\) recorded"):
                _run(_MIGRATION.downgrade, db.session)
