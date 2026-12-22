"""The migration's backfill and downgrade, run on rows the application wrote, and the keys it leaves.

Each case clones a fresh database, so running the head revision's own ``downgrade`` and
``upgrade`` against it (``run_migration_callable``) leaves nothing behind.  The rows are the
engine's (``generate_row_of``), which write no place before step#5216's next task, so every
place read here is the backfill's.  The owner is paid every 14 days from Friday Jan 2 2026
(``seed_periods``: Jan 2, 16, 30, Feb 13, 27, Mar 13, 27, Apr 10, 24, May 8), and an
every-paycheck rule's line starts at the opening payday (``make_every_period_rule``), so the
payday ``seed_periods[k]`` holds the line's place ``k + 1``.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from tests._test_helpers import (
    constraint_name_from,
    create_savings_account,
    create_transfer,
    generate_row_of,
    generate_transfer_of,
    make_expense_template,
    make_transfer_template,
    one_off_row_of,
    run_migration_callable,
)

from ._helpers import PLACES


def _places(table, ids):
    """Return each row's stored place, read by SQL.

    Args:
        table: ``transactions`` or ``transfers``.
        ids: The row ids.

    Returns:
        ``{id: place_in_line}``.
    """
    return dict(db.session.execute(
        sqlalchemy.text(
            f"SELECT id, place_in_line FROM budget.{table} WHERE id = ANY(:ids)"
        ),
        {"ids": list(ids)},
    ).all())


def _has_place_column():
    """Return whether ``budget.transactions.place_in_line`` exists right now."""
    return db.session.execute(sqlalchemy.text(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'budget' "
        "AND table_name = 'transactions' AND column_name = 'place_in_line'"
    )).scalar() is not None


def _set(table, row_id, **columns):
    """Write *columns* onto one row by SQL, past the ORM's own writers.

    Args:
        table: ``transactions`` or ``transfers``.
        row_id: The row.
        **columns: The values to write.
    """
    assignments = ", ".join(f"{name} = :{name}" for name in columns)
    db.session.execute(
        sqlalchemy.text(f"UPDATE budget.{table} SET {assignments} WHERE id = :row_id"),
        {**columns, "row_id": row_id},
    )


@pytest.mark.usefixtures("app")
class TestTheBackfill:
    """Each row takes the place its own date holds in its rule's line, or none."""

    def test_every_kind_of_row_takes_the_place_the_migration_names(
        self, seed_user, seed_periods,
    ):
        """Rows on named dates take theirs; the undated, the unnamed and a one-off's take none.

        Every paycheck from Jan 2: Jan 2 is the 1st place, Jan 30 the 3rd, Feb 27 the 5th,
        and Mar 27 the 7th, which a DELETED row takes too (every row is placed, live or
        not).  The Apr 24 row made undated, the Jan 16 row moved onto Jan 17 (a day the
        line does not name) and a one-off's Feb 13 row take none.  The transfer
        definition's line is its own: Jan 2 is its 1st place and Feb 13 its 4th.
        """
        expense = make_expense_template(db.session, seed_user)
        named = {
            generate_row_of(expense, seed_periods[k]).id: k + 1 for k in (0, 2, 4)
        }
        deleted = generate_row_of(expense, seed_periods[6])
        undated = generate_row_of(expense, seed_periods[8])
        unnamed = generate_row_of(expense, seed_periods[1])
        once = one_off_row_of(
            seed_periods[3], name="Gift", amount=Decimal("100.00"),
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        )
        savings = create_savings_account(
            seed_user, db.session, "Place Savings", Decimal("0.00"),
        )
        standing = make_transfer_template(db.session, seed_user, savings)
        transfers = {
            generate_transfer_of(standing, seed_periods[k]).id: k + 1 for k in (0, 3)
        }
        _set("transactions", deleted.id, is_deleted=True)
        # An undated row answers no place either (the table refuses one).
        _set("transactions", undated.id, occurs_on=None, place_in_line=None)
        _set(
            "transactions", unnamed.id,
            occurs_on=seed_periods[1].start_date + timedelta(days=1),
        )
        db.session.commit()

        run_migration_callable(PLACES.downgrade, db.session)
        assert not _has_place_column()
        run_migration_callable(PLACES.upgrade, db.session)

        assert _places("transactions", [*named, deleted.id, undated.id, unnamed.id, once.id]) == {
            **named, deleted.id: 7, undated.id: None, unnamed.id: None, once.id: None,
        }
        assert _places("transfers", transfers) == transfers
        assert set(db.session.execute(sqlalchemy.text(
            "SELECT starts_at_place FROM budget.recurrence_rules"
        )).scalars()) == {1}

    def test_a_rule_whose_line_it_cannot_start_refuses_and_changes_nothing(
        self, seed_user, seed_periods,
    ):
        """A paycheck rule started past the last saved payday, a row on that payday: refused.

        The last saved payday is May 8; the rule's start moved to May 11 by hand, its row on
        May 8.  The upgrade names the rule and leaves the schema as the downgrade left it.
        """
        expense = make_expense_template(db.session, seed_user)
        generate_row_of(expense, seed_periods[9])
        rule_id = expense.recurrence_rule.id
        db.session.execute(sqlalchemy.text(
            "UPDATE budget.recurrence_rules SET starts_on = :day WHERE id = :rule"
        ), {"day": date(2026, 5, 11), "rule": rule_id})
        db.session.commit()
        run_migration_callable(PLACES.downgrade, db.session)

        with pytest.raises(RuntimeError, match=f"recurrence rule {rule_id} starts 2026-05-11"):
            run_migration_callable(PLACES.upgrade, db.session)
        db.session.rollback()

        assert not _has_place_column()


@pytest.mark.usefixtures("app")
class TestTheDowngrade:
    """The downgrade restores the date key over every dated row, or refuses first."""

    def test_two_live_rows_on_one_date_are_refused_before_any_change(
        self, seed_user, seed_periods,
    ):
        """Two rows of one line on one date, at its 1st and 3rd places: refused, nothing dropped.

        Both indexes hold them (each its own place; the date key only rows with none), and
        the date key the downgrade would restore cannot.
        """
        expense = make_expense_template(db.session, seed_user)
        first = generate_row_of(expense, seed_periods[0])
        third = generate_row_of(expense, seed_periods[2])
        _set("transactions", first.id, place_in_line=1)
        _set(
            "transactions", third.id, place_in_line=3,
            occurs_on=seed_periods[0].start_date,
        )
        db.session.commit()

        with pytest.raises(RuntimeError, match="1 date\\(s\\) hold more than one live row"):
            run_migration_callable(PLACES.downgrade, db.session)
        db.session.rollback()

        assert _has_place_column()
        assert _places("transactions", [first.id, third.id]) == {first.id: 1, third.id: 3}


    def test_two_transfers_with_no_place_on_one_date_are_refused_too(
        self, seed_user, seed_periods,
    ):
        """A cleared schedule's two transfers on Jan 2: storable now, refused going down.

        The upgrade leaves the transfer table no date key (ruling#5996), and the downgrade
        restores one.
        """
        savings = create_savings_account(
            seed_user, db.session, "Place Savings", Decimal("0.00"),
        )
        standing = make_transfer_template(db.session, seed_user, savings)
        pair = [generate_transfer_of(standing, seed_periods[k]).id for k in (0, 1)]
        for row_id in pair:
            _set(
                "transfers", row_id, place_in_line=None,
                occurs_on=seed_periods[0].start_date,
            )
        db.session.commit()

        with pytest.raises(
            RuntimeError, match="budget.transfers: 1 date\\(s\\) hold more than one live row",
        ):
            run_migration_callable(PLACES.downgrade, db.session)
        db.session.rollback()

        assert _has_place_column()
        assert _places("transfers", pair) == dict.fromkeys(pair)


@pytest.mark.usefixtures("app")
class TestTheKeysAndChecks:
    """What the place and date keys and the five CHECKs refuse, each on the table it names."""

    def test_each_table_keeps_the_date_keys_its_rows_need(self):
        """Down and up again: only ``transactions`` keeps a date key, over rows with no place."""
        def _date_keys():
            return dict(db.session.execute(sqlalchemy.text(
                "SELECT tablename, indexdef LIKE '%place_in_line IS NULL%' FROM pg_indexes "
                "WHERE schemaname = 'budget' "
                "AND indexname LIKE '%\\_template\\_scenario\\_occurrence'"
            )).all())

        assert _date_keys() == {"transactions": True}
        run_migration_callable(PLACES.downgrade, db.session)
        assert _date_keys() == {"transactions": False, "transfers": False}
        run_migration_callable(PLACES.upgrade, db.session)
        assert _date_keys() == {"transactions": True}

    def test_two_live_bills_with_no_place_cannot_share_a_date(
        self, seed_user, seed_periods,
    ):
        """The transaction table's date key, which the transfer table does not have."""
        expense = make_expense_template(db.session, seed_user)
        held = generate_row_of(expense, seed_periods[0])
        other = generate_row_of(expense, seed_periods[1])
        _set("transactions", held.id, place_in_line=None)
        db.session.flush()

        with pytest.raises(IntegrityError) as refused:
            _set(
                "transactions", other.id, place_in_line=None,
                occurs_on=seed_periods[0].start_date,
            )
        assert constraint_name_from(refused.value) == (
            "idx_transactions_template_scenario_occurrence"
        )
        db.session.rollback()

    def test_two_live_rows_cannot_hold_one_place(self, seed_user, seed_periods):
        """A second live row at a held place is refused; a deleted one may sit beside it."""
        expense = make_expense_template(db.session, seed_user)
        held = generate_row_of(expense, seed_periods[0])
        other = generate_row_of(expense, seed_periods[1])
        gone = generate_row_of(expense, seed_periods[2])
        _set("transactions", held.id, place_in_line=1)
        _set("transactions", gone.id, place_in_line=1, is_deleted=True)
        db.session.flush()

        with pytest.raises(IntegrityError) as refused:
            _set("transactions", other.id, place_in_line=1)
        assert constraint_name_from(refused.value) == (
            "idx_transactions_template_scenario_place"
        )
        db.session.rollback()

    def test_two_live_transfers_cannot_hold_one_place(self, seed_user, seed_periods):
        """The transfer table's place key, on the twin of the case above."""
        savings = create_savings_account(
            seed_user, db.session, "Place Savings", Decimal("0.00"),
        )
        standing = make_transfer_template(db.session, seed_user, savings)
        held = generate_transfer_of(standing, seed_periods[0])
        other = generate_transfer_of(standing, seed_periods[1])
        _set("transfers", held.id, place_in_line=1)
        db.session.flush()

        with pytest.raises(IntegrityError) as refused:
            _set("transfers", other.id, place_in_line=1)
        assert constraint_name_from(refused.value) == (
            "idx_transfers_template_scenario_place"
        )
        db.session.rollback()

    @pytest.mark.parametrize(
        ("table", "columns", "constraint"),
        [
            ("transactions", {"place_in_line": 0}, "ck_transactions_positive_place_in_line"),
            (
                "transactions", {"place_in_line": 1, "occurs_on": None},
                "ck_transactions_place_is_a_dated_occurrence",
            ),
            ("transfers", {"place_in_line": 0}, "ck_transfers_positive_place_in_line"),
            (
                "transfers", {"place_in_line": 1, "occurs_on": None},
                "ck_transfers_place_is_a_dated_occurrence",
            ),
        ],
        ids=["txn-below-first", "txn-undated", "xfer-below-first", "xfer-undated"],
    )
    def test_a_row_check_refuses_its_shape(
        self, seed_user, seed_periods, table, columns, constraint,
    ):
        """A place below the first, or a place on a row that falls due on no day."""
        if table == "transactions":
            row = generate_row_of(make_expense_template(db.session, seed_user), seed_periods[0])
        else:
            savings = create_savings_account(
                seed_user, db.session, "Place Savings", Decimal("0.00"),
            )
            row = generate_transfer_of(
                make_transfer_template(db.session, seed_user, savings), seed_periods[0],
            )
        db.session.flush()

        with pytest.raises(IntegrityError) as refused:
            _set(table, row.id, **columns)
        assert constraint_name_from(refused.value) == constraint
        db.session.rollback()

    def test_a_row_of_no_definition_takes_no_place(self, seed_user, seed_periods):
        """An ad-hoc transfer, dated, given a place: refused, for it answers no line."""
        savings = create_savings_account(
            seed_user, db.session, "Place Savings", Decimal("0.00"),
        )
        adhoc = create_transfer(
            seed_user, seed_user["account"], savings, seed_periods[0],
        )
        db.session.flush()

        with pytest.raises(IntegrityError) as refused:
            _set(
                "transfers", adhoc.id, place_in_line=1,
                occurs_on=seed_periods[0].start_date,
            )
        assert constraint_name_from(refused.value) == (
            "ck_transfers_place_is_a_dated_occurrence"
        )
        db.session.rollback()
