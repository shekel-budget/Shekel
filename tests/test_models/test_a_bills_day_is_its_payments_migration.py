"""step#6236: a bill's day is its payment's, and a plan closed with no payment says when.

Migration ``f0efafc440bd`` takes the day, how it is known and the balance it was found in off
``budget.transactions``, where each was a copy of the payment's, and gives a row closed with no
payment ``closed_on``.  Graded here, in both directions:

* the downgrade writes the three back, from the payment or from the closed day;
* the upgrade refuses, writing nothing, where a day would be lost, and only there;
* down and up again leaves the schema and every closed day as they were;
* the key the new column stands under, which holds a closed day to a settled row.

Every item is made by the app's own acts at head, and each case then steps down past step#7251's
revision (``have_each_opening_state_itself``), as a downgrade walks them.  Below it the mapped
classes name columns the table has not, so those reads are SQL.
"""

from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import text

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.transaction import Transaction
from tests._events import bought, in_balance, paid, payment_of
from tests._test_helpers import (
    append_balance_assertion,
    constraint_name_from,
    create_account_of_type,
    create_envelope_txn,
    generate_row_of,
    have_each_opening_state_itself,
    load_migration_module,
    make_expense_template,
    restate_account_opening,
    run_migration_callable,
    settle_instant_on,
)

_MIGRATION = load_migration_module("f0efafc440bd_a_bills_day_is_its_payments.py")

_KEY = "fk_transactions_closed_is_settled"

#: Everything the migration changes on the two tables, as PostgreSQL words it.
_SCHEMA = """
SELECT conrelid::regclass || ' ' || conname || ' ' || pg_get_constraintdef(oid)
FROM pg_constraint
WHERE conrelid IN ('budget.transactions'::regclass, 'ref.statuses'::regclass)
UNION ALL
SELECT indexdef FROM pg_indexes
WHERE schemaname = 'budget' AND tablename = 'transactions'
UNION ALL
SELECT table_name || '.' || column_name || ' ' || data_type || ' ' || is_nullable
       || ' ' || coalesce(generation_expression, '')
FROM information_schema.columns
WHERE table_schema = 'budget' AND table_name = 'transactions'
UNION ALL
SELECT tgrelid::regclass || ' ' || pg_get_triggerdef(oid)
FROM pg_trigger
WHERE NOT tgisinternal
UNION ALL
SELECT pg_get_functiondef(p.oid)
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'budget' AND p.prokind = 'f'
"""


class Made(NamedTuple):
    """The ids of one item of each kind, and the day each was paid or closed."""

    bill: int
    from_savings: int
    ticked: int
    envelope: int
    at_nothing: int
    open: int
    day: object
    balance: int


def _bill(seed_user, name):
    """An open $120.00 *name* bill on Checking."""
    return generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="120.00", name=name, category_key="Rent",
        ),
        seed_user["bootstrap_period"],
    )


@pytest.fixture(name="made")
def _made(seed_user):
    """One of each: paid from Checking, from Savings and by a tick, two closed with no payment."""
    period = seed_user["bootstrap_period"]
    day = period.start_date + timedelta(days=2)
    savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
    bill, elsewhere, ticked, nothing, waiting = (
        _bill(seed_user, name)
        for name in ("Rent", "Insurance", "Water", "Gym", "Phone")
    )
    envelope = create_envelope_txn(
        seed_user, db.session, period, "Groceries", Decimal("80.00"),
    )
    bought(envelope, Decimal("48.98"), day)
    paid(bill, on=day)
    paid(elsewhere, on=day, account=savings)
    paid(envelope, on=day)
    paid(nothing, on=day, amount=Decimal("0.00"))
    balance = append_balance_assertion(
        db.session, seed_user["account"], Decimal("1000.00"), settle_instant_on(day),
    )
    in_balance(balance, ticked)
    db.session.commit()
    have_each_opening_state_itself(db.session)
    return Made(
        bill.id, elsewhere.id, ticked.id, envelope.id, nothing.id, waiting.id, day, balance.id,
    )


def _down():
    """Run the shipped downgrade."""
    run_migration_callable(_MIGRATION.downgrade, db.session)


def _up():
    """Run the shipped upgrade."""
    run_migration_callable(_MIGRATION.upgrade, db.session)


def _copies(row_id):
    """What the older columns say of one row: its day, how it is known, and its balance."""
    return tuple(db.session.execute(text(
        "SELECT t.settled_on, b.name, t.reconciled_by_id FROM budget.transactions t "
        "LEFT JOIN ref.settled_day_bases b ON b.id = t.settled_day_basis_id WHERE t.id = :id"
    ), {"id": row_id}).one())


def _closed_days():
    """``{row id: the day it says it was closed}``, for each row that says one."""
    return dict(db.session.execute(text(
        "SELECT id, closed_on FROM budget.transactions WHERE closed_on IS NOT NULL"
    )).all())


def _write(sql, **values):
    """Write around the app, in SQL, and commit."""
    db.session.execute(text(sql), values)
    db.session.commit()


class TestTheDowngradeWritesTheCopiesBack:
    """Each paid row's day, from its payment or from the day it was closed."""

    def test_a_payments_three_facts(self, made):
        """Paid from Checking; from Savings; and by a tick, whose balance it names."""
        _down()

        assert _copies(made.bill) == (made.day, "entered", None)
        assert _copies(made.from_savings) == (made.day, "entered", None)
        assert _copies(made.ticked) == (made.day, "asserted", made.balance)

    def test_a_closed_day_comes_back_as_entered(self, made):
        """An envelope closed on its purchases, and a bill closed at $0.00."""
        assert _closed_days() == {made.envelope: made.day, made.at_nothing: made.day}

        _down()

        assert _copies(made.envelope) == (made.day, "entered", None)
        assert _copies(made.at_nothing) == (made.day, "entered", None)

    def test_an_open_row_gets_none(self, made):
        """The Phone bill was never paid."""
        _down()

        assert _copies(made.open) == (None, None, None)

    def test_a_payments_balance_on_another_account_stays_off_the_row(self, made, seed_user):
        """The row's own key would refuse Savings' balance, so the payment alone keeps it.

        Nothing in the app makes this one: a balance's list offers the rows planned on its
        own account.
        """
        savings = db.session.query(AccountAnchorHistory).filter(
            AccountAnchorHistory.account_id != seed_user["account"].id,
        ).order_by(AccountAnchorHistory.id.desc()).first()
        _write(
            "UPDATE budget.transaction_entries SET reconciled_by_id = :balance "
            "WHERE transaction_id = :id",
            balance=savings.id, id=made.from_savings,
        )

        _down()

        assert _copies(made.from_savings) == (made.day, "entered", None)

    def test_it_refuses_a_row_closed_on_the_day_its_account_opened(self, made, seed_user):
        """This revision allows it, since no money moved; the older boundary refuses the day."""
        opened = db.session.execute(text(
            "SELECT budget.account_books_opened_on(:id)"
        ), {"id": seed_user["account"].id}).scalar()
        _write(
            "UPDATE budget.transactions SET closed_on = :day WHERE id = :id",
            day=opened, id=made.at_nothing,
        )

        with pytest.raises(RuntimeError, match=r"Gym \(\d+\) says .* books open on"):
            _down()
        db.session.rollback()

        assert _closed_days() == {made.envelope: made.day, made.at_nothing: opened}

    def test_it_refuses_a_payment_from_an_account_that_opened_first(self, made, seed_user):
        """Insurance, paid from Savings the day Checking opened: Savings' books reach it.

        This revision asks the account that paid (finding#3058); the older code asks the
        row's own too, so the row could not be saved there again.
        """
        opened = db.session.execute(text(
            "SELECT budget.account_books_opened_on(:id)"
        ), {"id": seed_user["account"].id}).scalar()
        savings = db.session.query(Account).filter_by(name="Savings").one()
        restate_account_opening(db.session, savings, opened - timedelta(days=5))
        _write(
            "UPDATE budget.transaction_entries SET settled_on = :day, purchased_on = :day "
            "WHERE transaction_id = :id",
            day=opened, id=made.from_savings,
        )

        with pytest.raises(RuntimeError, match=r"Insurance \(\d+\) says .* books open on"):
            _down()
        db.session.rollback()

        payment = payment_of(db.session.get(Transaction, made.from_savings))
        assert payment.happened_on == opened


class TestDownAndUpAgain:
    """Nothing is lost on the way, and the schema is head's."""

    def test_the_schema_and_the_closed_days_are_as_they_were(self, made):
        """Every constraint, index, column, trigger and function of the tables it changes."""
        schema = sorted(db.session.execute(text(_SCHEMA)).scalars())
        closed = _closed_days()

        _down()
        assert sorted(db.session.execute(text(_SCHEMA)).scalars()) != schema
        _up()

        assert sorted(db.session.execute(text(_SCHEMA)).scalars()) == schema
        assert _closed_days() == closed == {
            made.envelope: made.day, made.at_nothing: made.day,
        }


class TestTheUpgradeRefusesALostDay:
    """Each state is planted below the revision, around every door."""

    @staticmethod
    def _refused(match):
        """Expect the upgrade refused, and nothing of it written."""
        with pytest.raises(RuntimeError, match=match):
            _up()
        db.session.rollback()
        assert db.session.execute(text(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'budget' "
            "AND table_name = 'transactions' "
            "AND column_name IN ('closed_on', 'needs_settled', 'settled_on')"
        )).scalar() == 1, "the refusal left some of the upgrade behind"

    def test_a_row_and_its_payment_on_different_days(self, made):
        """Rent's own copy says a day later than its payment."""
        _down()
        _write(
            "UPDATE budget.transactions SET settled_on = settled_on + 1 WHERE id = :id",
            id=made.bill,
        )

        self._refused(r"1 row\(s\).*Rent.*it and its payment name different days")

    def test_a_settled_row_that_says_no_day(self, made):
        """The Gym, closed at $0.00, holds no payment to say it either."""
        _down()
        _write(
            "UPDATE budget.transactions SET settled_on = NULL, settled_day_basis_id = NULL "
            "WHERE id = :id",
            id=made.at_nothing,
        )

        self._refused(r"1 row\(s\).*Gym.*holds no payment and names no day")

    def test_a_day_on_a_row_that_is_not_settled(self, made):
        """The Phone bill says a day and is still Projected."""
        _down()
        _write(
            "UPDATE budget.transactions SET settled_on = :day, settled_day_basis_id = "
            "(SELECT id FROM ref.settled_day_bases WHERE name = 'entered') WHERE id = :id",
            day=made.day, id=made.open,
        )

        self._refused(r"1 row\(s\).*Phone.*names a day and is not settled")

    def test_only_the_day_is_asked(self, made, capsys):
        """CONTROL: a row that says otherwise how its day is known goes up; the payment's stays."""
        _down()
        _write(
            "UPDATE budget.transactions SET settled_day_basis_id = "
            "(SELECT id FROM ref.settled_day_bases WHERE name = 'observed') WHERE id = :id",
            id=made.bill,
        )
        capsys.readouterr()

        _up()

        assert (
            "2 row(s) closed with no payment keep the day; forgotten with the copies: 0 such "
            "day(s) known better than entered, 0 tick(s) in a balance; 1 row(s) whose payment "
            "says otherwise"
        ) in capsys.readouterr().out
        db.session.expire_all()
        assert db.session.execute(text(
            "SELECT b.name FROM budget.transaction_entries e "
            "JOIN ref.settled_day_bases b ON b.id = e.settled_day_basis_id "
            "WHERE e.transaction_id = :id"
        ), {"id": made.bill}).scalar() == "entered"


class TestOnlyASettledRowSaysWhenItWasClosed:
    """The key, asked of a row written around the seam."""

    @staticmethod
    def _refused(sql, **values):
        """Expect the key to refuse *sql* as it is written."""
        with pytest.raises(sa_exc.IntegrityError) as excinfo:
            db.session.execute(text(sql), values)
        db.session.rollback()
        assert constraint_name_from(excinfo.value) == _KEY

    def test_a_closed_day_on_an_open_row_is_refused(self, made):
        """The Phone bill is Projected."""
        self._refused(
            "UPDATE budget.transactions SET closed_on = :day WHERE id = :id",
            day=made.day, id=made.open,
        )

    @pytest.mark.parametrize("status", [StatusEnum.PROJECTED, StatusEnum.CANCELLED])
    def test_a_closed_row_leaving_paid_with_its_day_is_refused(self, made, status):
        """The row's side: its status moves and its closed day stays."""
        self._refused(
            "UPDATE budget.transactions SET status_id = :status WHERE id = :id",
            status=ref_cache.status_id(status), id=made.envelope,
        )

    @pytest.mark.usefixtures("made")
    def test_a_status_that_stops_meaning_settled_is_refused(self):
        """``ref.statuses`` cannot be edited out from under a closed row."""
        self._refused(
            "UPDATE ref.statuses SET is_settled = FALSE WHERE id = :id",
            id=ref_cache.status_id(StatusEnum.DONE),
        )

    def test_a_paid_bill_says_none_and_is_admitted(self, made):
        """CONTROL: the payment says its day, so the key asks nothing of the row."""
        assert payment_of(db.session.get(Transaction, made.bill)).happened_on == made.day
        assert made.bill not in _closed_days()
