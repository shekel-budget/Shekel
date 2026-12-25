"""The migration's backfill and downgrade, run on rows the app wrote, and the keys it leaves.

Each case clones a fresh database, so running the head revision's own ``downgrade`` and
``upgrade`` against it (``run_migration_callable``) leaves nothing behind.  The rows are the
engine's (``generate_row_of``), which writes each one's place; the downgrade a backfill case
runs first drops them all, so a place it reads after the upgrade is the backfill's.  The owner
is paid every 14 days from Friday Jan 2 2026 (``seed_periods``: Jan 2, 16, 30, Feb 13, 27,
Mar 13, 27, Apr 10, 24, May 8), and an every-paycheck rule's line starts at the opening payday
(``make_every_period_rule``), so the payday ``seed_periods[k]`` holds the line's place
``k + 1``.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.models.pay_schedule import PaySchedule
from app.models.recurrence_rule import RecurrenceRule
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.card_terms import load_card_term_versions, set_terms
from app.services.generation_schedule import GenerationSchedule
from app.services.pay_history_write import set_history_opening
from app.services.transfer_recurrence import generate_for_template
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
from tests.test_services.test_due_date_repeat_read_pass import _card, _payment, _terms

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

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_payments_rows_are_placed_by_every_version_of_its_terms(
        self, seed_user,
    ):
        """Starting terms with no date, due the 27th; from Mar 1 due the 20th, 15 days.

        The starting terms close Jan 5 and Feb 5, due Jan 27 (1st) and Feb 27 (2nd); then
        Mar 5, Apr 5 and May 5 close, due Mar 20 (3rd), Apr 20 (4th) and May 20 (5th).
        """
        card = _card(seed_user)
        [starting] = load_card_term_versions(card.id)
        starting.effective_date = None
        set_terms(card.id, card.user_id, date(2026, 3, 1), _terms(20, 15))
        standing = _payment(seed_user, card)
        db.session.commit()
        generate_for_template(
            standing,
            GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id)),
            seed_user["scenario"].id,
        )
        db.session.commit()
        named = {
            row.id: row.occurs_on for row in db.session.query(Transfer).filter_by(
                transfer_template_id=standing.id,
            )
        }

        run_migration_callable(PLACES.downgrade, db.session)
        run_migration_callable(PLACES.upgrade, db.session)

        placed = _places("transfers", named)
        assert {day: placed[row_id] for row_id, day in named.items()} == {
            date(2026, 1, 27): 1, date(2026, 2, 27): 2, date(2026, 3, 20): 3,
            date(2026, 4, 20): 4, date(2026, 5, 20): 5,
        }

    def test_a_placed_row_that_says_no_first_day_takes_the_day_it_is_due(
        self, seed_user, seed_periods,
    ):
        """Jan 2's bill and transfer, their first day never saved: each takes its due date.

        Both are due Jan 5 here, so the date written is ``due_date``'s, not the Jan 2 they
        answer.  A one-off's row takes no place and keeps none, and a row holding a first
        day keeps it.
        """
        expense = make_expense_template(db.session, seed_user)
        bill = generate_row_of(expense, seed_periods[0])
        said = generate_row_of(expense, seed_periods[1])
        once = one_off_row_of(
            seed_periods[3], name="Gift", amount=Decimal("100.00"),
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        )
        savings = create_savings_account(
            seed_user, db.session, "Place Savings", Decimal("0.00"),
        )
        transfer = generate_transfer_of(
            make_transfer_template(db.session, seed_user, savings), seed_periods[0],
        )
        due = seed_periods[0].start_date + timedelta(days=3)
        expected = {
            ("transactions", bill.id): due, ("transfers", transfer.id): due,
            ("transactions", said.id): said.first_due_on, ("transactions", once.id): None,
        }
        unsaid = [row for row, day in expected.items() if day == due]
        db.session.commit()

        run_migration_callable(PLACES.downgrade, db.session)
        for table, row_id in unsaid:
            _set(table, row_id, due_date=due, first_due_on=None)
        db.session.commit()
        run_migration_callable(PLACES.upgrade, db.session)

        assert {
            (table, row_id): db.session.execute(
                sqlalchemy.text(f"SELECT first_due_on FROM budget.{table} WHERE id = :id"),
                {"id": row_id},
            ).scalar()
            for table, row_id in expected
        } == expected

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

    @pytest.mark.parametrize("with_a_row", [True, False])
    def test_a_weekly_limit_refuses_until_it_is_cleared(
        self, seed_user, seed_periods, with_a_row,
    ):
        """Every week, at most 2 a month: named, whether it has a bill or not.

        With the limit cleared by hand it goes through, and its bill of Jan 2 is the 1st.
        """
        expense = make_expense_template(db.session, seed_user, name="Groceries")
        rows = [generate_row_of(expense, seed_periods[0]).id] if with_a_row else []
        rule_id = expense.recurrence_rule.id
        week = ref_cache.recurrence_unit_id(RecurrenceUnitEnum.WEEK)
        db.session.execute(sqlalchemy.text(
            "UPDATE budget.recurrence_rules SET unit_id = :week, max_per_month = 2 "
            "WHERE id = :rule"
        ), {"week": week, "rule": rule_id})
        db.session.commit()
        run_migration_callable(PLACES.downgrade, db.session)

        with pytest.raises(RuntimeError, match=(
            rf"nothing was changed:\n'Groceries' \(recurrence rule {rule_id}\) repeats by "
            rf"the week, at most 2 a month\."
        )):
            run_migration_callable(PLACES.upgrade, db.session)
        db.session.rollback()
        assert not _has_place_column()

        db.session.execute(sqlalchemy.text(
            "UPDATE budget.recurrence_rules SET max_per_month = NULL WHERE id = :rule"
        ), {"rule": rule_id})
        db.session.commit()
        run_migration_callable(PLACES.upgrade, db.session)

        assert _places("transactions", rows) == {row: 1 for row in rows}

    def test_a_limit_it_cannot_count_refuses_until_the_day_said_is_cleared(
        self, seed_user, seed_periods,
    ):
        """At most 1 a month, the paychecks said to have begun Jun 1, 2025: refused by name.

        January's first saved payday is Jan 2, and the app counts back to the day said.  With
        that day cleared the saved paydays are all there are: Jan 2 is 1st and Feb 13 2nd.
        """
        user_id = seed_user["user"].id
        expense = make_expense_template(db.session, seed_user)
        first, third = (generate_row_of(expense, seed_periods[k]).id for k in (0, 3))
        rule_id = expense.recurrence_rule.id
        expense.recurrence_rule.max_per_month = 1
        schedule = db.session.query(PaySchedule).filter_by(user_id=user_id).one()
        schedule.history_opens_on = date(2025, 6, 1)
        db.session.commit()
        run_migration_callable(PLACES.downgrade, db.session)

        with pytest.raises(
            RuntimeError, match=f"recurrence rule {rule_id} .* begun 2025-06-01",
        ):
            run_migration_callable(PLACES.upgrade, db.session)
        db.session.rollback()
        assert not _has_place_column()

        db.session.execute(sqlalchemy.text(
            "UPDATE budget.pay_schedule SET history_opens_on = NULL WHERE user_id = :owner"
        ), {"owner": user_id})
        db.session.commit()
        run_migration_callable(PLACES.upgrade, db.session)

        assert _places("transactions", [first, third]) == {first: 1, third: 2}


    def test_a_start_before_the_first_paycheck_refuses_until_the_day_said_is_cleared(
        self, seed_user, seed_periods,
    ):
        """Starts Dec 19, the paychecks said to have begun Jun 1, 2025: Jan 2's place is unknown.

        With the day cleared the line opens on Jan 2, its 1st.  Said again in Settings, the app
        starts the line there, so both bills keep the place they were given.
        """
        user_id = seed_user["user"].id
        expense = make_expense_template(db.session, seed_user)
        rows = [generate_row_of(expense, seed_periods[k]).id for k in (0, 1)]
        rule_id = expense.recurrence_rule.id
        expense.recurrence_rule.starts_on = date(2025, 12, 19)
        schedule = db.session.query(PaySchedule).filter_by(user_id=user_id).one()
        schedule.history_opens_on = date(2025, 6, 1)
        db.session.commit()
        run_migration_callable(PLACES.downgrade, db.session)

        with pytest.raises(
            RuntimeError, match=f"recurrence rule {rule_id} starts 2025-12-19",
        ):
            run_migration_callable(PLACES.upgrade, db.session)
        db.session.rollback()
        assert not _has_place_column()

        db.session.execute(sqlalchemy.text(
            "UPDATE budget.pay_schedule SET history_opens_on = NULL WHERE user_id = :owner"
        ), {"owner": user_id})
        db.session.commit()
        run_migration_callable(PLACES.upgrade, db.session)
        assert _places("transactions", rows) == dict(zip(rows, (1, 2)))

        db.session.expire_all()
        set_history_opening(user_id, date(2025, 6, 1))
        db.session.commit()
        rule = db.session.get(RecurrenceRule, rule_id)
        assert (rule.starts_on, rule.starts_at_place) == (date(2026, 1, 2), 1)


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

        with pytest.raises(
            RuntimeError,
            match="1 date\\(s\\) hold more than one live row.*restore the backup",
        ):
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
    """What the place and date keys and the CHECKs refuse, each on the table it names."""

    def test_each_table_keeps_the_date_keys_its_rows_need(self):
        """Down and up again: only ``transactions`` keeps a date key, over one-off rows alone."""
        def _date_keys():
            return dict(db.session.execute(sqlalchemy.text(
                "SELECT tablename, indexdef LIKE '%place_in_line IS NULL%' "
                "AND indexdef LIKE '%first_due_on IS NULL%' FROM pg_indexes "
                "WHERE schemaname = 'budget' "
                "AND indexname LIKE '%\\_template\\_scenario\\_occurrence'"
            )).all())

        assert _date_keys() == {"transactions": True}
        run_migration_callable(PLACES.downgrade, db.session)
        assert _date_keys() == {"transactions": False, "transfers": False}
        run_migration_callable(PLACES.upgrade, db.session)
        assert _date_keys() == {"transactions": True}

    def test_two_live_one_off_rows_cannot_share_a_date(self, seed_user, seed_periods):
        """The transaction table's date key, which the transfer table does not have.

        A one-off's row holds no place and was written by no repeat.
        """
        expense = make_expense_template(db.session, seed_user)
        held = generate_row_of(expense, seed_periods[0])
        other = generate_row_of(expense, seed_periods[1])
        _set("transactions", held.id, place_in_line=None, first_due_on=None)
        db.session.flush()

        with pytest.raises(IntegrityError) as refused:
            _set(
                "transactions", other.id, place_in_line=None, first_due_on=None,
                occurs_on=seed_periods[0].start_date,
            )
        assert constraint_name_from(refused.value) == (
            "idx_transactions_template_scenario_occurrence"
        )
        db.session.rollback()

    def test_two_live_bills_off_their_schedule_can_share_a_date(
        self, seed_user, seed_periods,
    ):
        """Two a schedule wrote and no longer holds, both on Jan 2: each is a bill (task#6406)."""
        expense = make_expense_template(db.session, seed_user)
        pair = [generate_row_of(expense, seed_periods[k]).id for k in (0, 1)]
        for row_id in pair:
            _set(
                "transactions", row_id, place_in_line=None,
                occurs_on=seed_periods[0].start_date,
            )
        db.session.commit()

        assert _places("transactions", pair) == dict.fromkeys(pair)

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
            (
                "transactions", {"first_due_on": None},
                "ck_transactions_place_has_a_first_day",
            ),
            ("transfers", {"place_in_line": 0}, "ck_transfers_positive_place_in_line"),
            (
                "transfers", {"place_in_line": 1, "occurs_on": None},
                "ck_transfers_place_is_a_dated_occurrence",
            ),
            ("transfers", {"first_due_on": None}, "ck_transfers_place_has_a_first_day"),
        ],
        ids=[
            "txn-below-first", "txn-undated", "txn-no-first-day",
            "xfer-below-first", "xfer-undated", "xfer-no-first-day",
        ],
    )
    def test_a_row_check_refuses_its_shape(
        self, seed_user, seed_periods, table, columns, constraint,
    ):
        """A place below the first, or on a row with no date, or on one no day first gave."""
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
                first_due_on=seed_periods[0].start_date,
            )
        assert constraint_name_from(refused.value) == (
            "ck_transfers_place_is_a_dated_occurrence"
        )
        db.session.rollback()
