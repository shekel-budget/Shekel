"""
Shekel Budget App -- migration ``4c7e19d2a5f8``: a card's close is counted back

step#6149, developer **ruling#6322**: ``budget.credit_card_params`` stores the
days from a statement's close to its due date in place of the closing day of the
month.  What is pinned, each on this test's own clone:

* the UPGRADE gives every row due on the 7th 25 days, the number each of the
  owner's statements prints, and keeps everything else the row holds, its cash
  back rate and redemption threshold among them; the closing day and its CHECK
  are gone, the new column is NOT NULL and its CHECK refuses 0 and 29;
* the upgrade STOPS on a row due on any other day, naming it and only it, and
  changes nothing: no statement says what its days are, and a guess would move
  every date its card derives;
* the upgrade and the DOWNGRADE each run on an empty table, which is what
  production held when the revision was written;
* the downgrade REFUSES while a row is stored, names it, and changes nothing: no
  closing day of the month says "25 days before the 7th";
* a card's starting terms are stored with no date, one per card (**ruling#6358**):
  the head's date takes NULL and its key holds two of them equal, and below it
  the date is NOT NULL and the key is the plain one.  No stored date changes.

The rows are written in raw SQL, since the model maps the head's shape alone.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "4c7e19d2a5f8_a_cards_close_is_counted_back_from_its_due_date.py",
)

_CLOSE_DAY_CHECK = "ck_credit_card_params_statement_close_day"
_DAYS_CHECK = "ck_credit_card_params_days_from_close_to_due"
_DAY_KEY = "uq_credit_card_params_account_effective_date"

#: What a row holds besides the two days, each value unlike a column's default.
_KEPT = {
    "min_payment_percent": Decimal("0.0250"),
    "min_payment_floor": Decimal("35.00"),
    "cashback_rate": Decimal("0.0150"),
    "auto_redeem_threshold": Decimal("25.00"),
    "credit_limit": Decimal("5000.00"),
}


def _card(seed_user, name="Visa"):
    """A Credit Card account of *seed_user*'s, committed, with no terms."""
    account = create_account_of_type(seed_user, db.session, "Credit Card", name)
    db.session.commit()
    return account


def _store(account, effective_date, **days):
    """Store one terms row for *account*, its *days* columns named; its id, committed."""
    values = {
        **_KEPT, **days, "effective_date": effective_date,
        "account_id": account.id, "user_id": account.user_id,
    }
    row_id = db.session.execute(sqlalchemy.text(
        f"INSERT INTO budget.credit_card_params ({', '.join(values)}) "
        f"VALUES ({', '.join(f':{column}' for column in values)}) RETURNING id"
    ), values).scalar()
    db.session.commit()
    return row_id


def _rows():
    """Every stored terms row, whole, by id."""
    return [dict(row) for row in db.session.execute(sqlalchemy.text(
        "SELECT * FROM budget.credit_card_params ORDER BY id"
    )).mappings()]


def _columns():
    """The table's columns, each with whether it takes NULL."""
    return dict(db.session.execute(sqlalchemy.text(
        "SELECT column_name, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'budget' AND table_name = 'credit_card_params'"
    )).all())


def _checks():
    """The table's CHECK constraints, each with its definition."""
    return dict(db.session.execute(sqlalchemy.text(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'budget.credit_card_params'::regclass "
        "AND contype = 'c'"
    )).all())


def _day_key():
    """The one-version-per-day key's definition."""
    return db.session.execute(sqlalchemy.text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name"
    ), {"name": _DAY_KEY}).scalar()


def _refused(step):
    """Run *step*, which must refuse; its message, with the transaction rolled back."""
    with pytest.raises(RuntimeError) as excinfo:
        run_migration_callable(step, db.session)
    db.session.rollback()
    return str(excinfo.value)


class TestTheUpgrade:
    """Down to the closing day, plant rows, up again."""

    def test_a_row_due_on_the_7th_takes_25_days_and_keeps_the_rest(
        self, app, seed_user,
    ):
        """Two versions of one card, closing the 13th and the 10th: both 25 days.

        The closing day a row held is not read: his statements closed on the
        10th, 11th, 12th and 13th, each 25 days before the 7th, so any of them
        may be the one he typed.
        """
        with app.app_context():
            account = _card(seed_user)
            run_migration_callable(_MIGRATION.downgrade, db.session)
            first = _store(
                account, date(2026, 1, 1), statement_close_day=13, payment_due_day=7,
            )
            second = _store(
                account, date(2026, 3, 1), statement_close_day=10, payment_due_day=7,
            )
            before = _rows()

            run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.commit()

            after = _rows()
            assert [row["id"] for row in after] == [first, second]
            assert [row["days_from_close_to_due"] for row in after] == [25, 25]
            for was, now in zip(before, after, strict=True):
                assert {**was, "days_from_close_to_due": 25} == {
                    **now, "statement_close_day": was["statement_close_day"],
                }

    def test_a_row_due_on_another_day_stops_it_and_nothing_changes(
        self, app, seed_user,
    ):
        """Due the 7th and due the 15th: the 15th is named, the 7th is not, both as they were."""
        with app.app_context():
            known, unknown = _card(seed_user), _card(seed_user, name="Other")
            run_migration_callable(_MIGRATION.downgrade, db.session)
            fine = _store(
                known, date(2026, 1, 1), statement_close_day=13, payment_due_day=7,
            )
            stopped = _store(
                unknown, date(2026, 2, 1), statement_close_day=20, payment_due_day=15,
            )
            rows, columns, checks = _rows(), _columns(), _checks()

            message = _refused(_MIGRATION.upgrade)

            assert (
                f"row {stopped} (account {unknown.id}, from 2026-02-01, due on day 15)"
            ) in message
            assert f"row {fine} " not in message
            assert "Nothing was changed" in message
            assert "WHERE payment_due_day <> 7" in message
            assert (_rows(), _columns(), _checks()) == (rows, columns, checks)

    def test_the_new_column_holds_1_to_28_and_the_old_one_is_gone(
        self, app, seed_user,
    ):
        """After a round trip: NOT NULL, 1 and 28 stored, 0 and 29 refused by name."""
        with app.app_context():
            run_migration_callable(_MIGRATION.downgrade, db.session)
            run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.commit()

            assert "statement_close_day" not in _columns()
            assert _columns()["days_from_close_to_due"] == "NO"
            assert _columns()["effective_date"] == "YES"
            assert _CLOSE_DAY_CHECK not in _checks()
            account = _card(seed_user)
            _store(account, date(2026, 1, 1), payment_due_day=7, days_from_close_to_due=1)
            _store(account, date(2026, 2, 1), payment_due_day=7, days_from_close_to_due=28)
            for days in (0, 29):
                with pytest.raises(IntegrityError) as excinfo:
                    _store(
                        account, date(2026, 3, 1),
                        payment_due_day=7, days_from_close_to_due=days,
                    )
                db.session.rollback()
                assert _DAYS_CHECK in str(excinfo.value)

    def test_a_card_holds_one_row_with_no_date(self, app, seed_user):
        """One undated row beside a dated one; a second undated is refused by the key."""
        with app.app_context():
            run_migration_callable(_MIGRATION.downgrade, db.session)
            run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.commit()
            account = _card(seed_user)
            days = {"payment_due_day": 7, "days_from_close_to_due": 25}
            _store(account, None, **days)
            _store(account, date(2026, 2, 1), **days)

            with pytest.raises(IntegrityError) as excinfo:
                _store(account, None, **days)
            db.session.rollback()

            assert _DAY_KEY in str(excinfo.value)
            assert [row["effective_date"] for row in _rows()] == [
                None, date(2026, 2, 1),
            ]


class TestTheDowngrade:
    """It puts the closing day back only while no row would lose what it says."""

    def test_with_no_row_the_closing_day_is_back_and_the_round_trip_is_exact(
        self, app,
    ):
        """Down: the old column, NOT NULL, and its CHECK.  Up: the head's shape again."""
        with app.app_context():
            columns, checks, key = _columns(), _checks(), _day_key()
            assert key == "UNIQUE NULLS NOT DISTINCT (account_id, effective_date)"

            run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.commit()

            assert _columns()["effective_date"] == "NO"
            assert _day_key() == "UNIQUE (account_id, effective_date)"
            assert _columns()["statement_close_day"] == "NO"
            assert "days_from_close_to_due" not in _columns()
            assert _DAYS_CHECK not in _checks()
            assert _CLOSE_DAY_CHECK in _checks()

            run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.commit()

            assert (_columns(), _checks(), _day_key()) == (columns, checks, key)

    def test_a_stored_row_refuses_it_and_nothing_changes(self, app, seed_user):
        """One row, due the 7th, 25 days: named with both, and the table as it was."""
        with app.app_context():
            account = _card(seed_user)
            row_id = _store(
                account, date(2026, 1, 1), payment_due_day=7, days_from_close_to_due=25,
            )
            rows, columns, checks = _rows(), _columns(), _checks()

            message = _refused(_MIGRATION.downgrade)

            assert (
                f"row {row_id} (account {account.id}, from 2026-01-01, closing "
                f"25 days before day 7)"
            ) in message
            assert f"at or before {_MIGRATION.down_revision}" in message
            assert (_rows(), _columns(), _checks()) == (rows, columns, checks)
