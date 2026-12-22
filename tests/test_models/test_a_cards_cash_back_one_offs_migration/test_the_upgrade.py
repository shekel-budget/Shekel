"""The upgrade: each cash-back one-off on a card becomes a redemption under its item.

What the package grades, and how its old shape is staged, is its ``__init__``'s.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy

from app import ref_cache
from app.enums import (
    AmountSourceEnum,
    MovementFigureSourceEnum,
    StatementSourceEnum,
    StatusEnum,
    TxnTypeEnum,
)
from app.exceptions import ValidationError
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transaction_template import TransactionTemplate
from app.services import statement_match, transaction_service
from app.services.card_cash_back import (
    CASH_BACK_ITEM_NAME,
    NO_PRICE,
    held_cash_back_item,
)
from app.services.one_off import place_row_of
from app.services.statement_match._rules import is_inflow
from tests._test_helpers import (
    create_account_of_type,
    make_cadence_rule,
    resolved_amount,
    run_migration_callable,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_scope,
    a_sighting,
    an_answers,
    an_import,
)

from ._helpers import (
    _CASH_BACK,
    _MIGRATION,
    _OWED,
    _STORE,
    _add_to_its_match,
    _as_before_the_ruling,
    _balance,
    _day,
    _filed_as_income,
    _kept,
    _line,
    _made_by,
    _match_of,
    _one_off_of,
    _payment_of,
    _redeemed,
    _versions,
    _whole,
    _written,
)


class TestTheOldShapeIsWhatTheFixtureBuilds:
    """The rows the migration starts from are one-offs, as the import made them."""

    def test_each_cash_back_row_is_a_one_off_of_its_own(
        self, app, db, seed_user, card, books,
    ):
        """No item yet; each row is derived from its own one-off's price."""
        with app.app_context():
            for row_id, figure in zip(
                books["cash_back"], (Decimal("15.00"), Decimal("25.00")),
            ):
                row = db.session.get(Transaction, row_id)
                definition = _one_off_of(row)
                assert definition.account_id == card.id
                assert row.amount_source_id == ref_cache.amount_source_id(
                    AmountSourceEnum.TEMPLATE,
                )
                assert resolved_amount(row) == figure
            assert held_cash_back_item(card.id) is None


class TestTheUpgrade:
    """Both cash-back one-offs become redemptions under one item; nothing else moves."""

    def test_each_payment_is_a_redemption_in_the_items_row(
        self, app, db, seed_user, card, books,
    ):
        """One Paid spending row for the paycheck holding -$15.00 and -$25.00."""
        with app.app_context():
            before = [_kept(entry_id) for entry_id in books["payments"]]

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            entries = [
                db.session.get(TransactionEntry, entry_id)
                for entry_id in books["payments"]
            ]
            (row,) = {entry.transaction for entry in entries}
            assert row.template_id == held_cash_back_item(card.id).id
            assert row.name == CASH_BACK_ITEM_NAME
            assert row.category_id is None
            assert row.transaction_type_id == ref_cache.txn_type_id(
                TxnTypeEnum.EXPENSE,
            )
            assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
            # Due on the paycheck's first day, closed on its first redemption's.
            assert row.due_date == row.occurs_on == _day(seed_user, 0)
            assert row.settled_on == _day(seed_user, 5)
            assert [entry.amount for entry in entries] == [
                Decimal("-15.00"), Decimal("-25.00"),
            ]
            assert [entry.description for entry in entries] == list(_CASH_BACK)
            assert [entry.covers_settlement for entry in entries] == [False, False]
            assert {entry.figure_source_id for entry in entries} == {
                ref_cache.movement_figure_source_id(
                    MovementFigureSourceEnum.OBSERVED,
                ),
            }
            # The movement's own account, days and match are as they were.
            assert [_kept(entry_id) for entry_id in books["payments"]] == before

    def test_they_are_what_the_import_writes_now(
        self, app, db, seed_user, card, books,
    ):
        """The same two lines on a second card, through the door: equal, column for column."""
        with app.app_context():
            other = create_account_of_type(
                seed_user, db.session, "Credit Card", "Other Card",
                anchor_balance=_OWED,
            )
            db.session.commit()
            imported = [
                _redeemed(
                    seed_user, other, _line(seed_user, other, name, amount, offset),
                ).id
                for name, amount, offset in zip(
                    _CASH_BACK, ("15.00", "25.00"), (5, 7),
                )
            ]

            run_migration_callable(_MIGRATION.upgrade, db.session)

            assert [_written(entry_id) for entry_id in books["payments"]] == [
                _written(entry_id) for entry_id in imported
            ]

    def test_two_on_one_day_are_two_redemptions(self, app, db, seed_user, card):
        """$15.00 and $25.00 both on day 5: one row, two entries."""
        with app.app_context():
            payments = [
                _payment_of(_as_before_the_ruling(
                    seed_user, card, _line(seed_user, card, name, amount, 5),
                ).id)
                for name, amount in zip(_CASH_BACK, ("15.00", "25.00"))
            ]

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            (row,) = held_cash_back_item(card.id).transactions
            assert [(one.id, one.amount) for one in row.entries] == [
                (payments[0], Decimal("-15.00")), (payments[1], Decimal("-25.00")),
            ]

    def test_each_paycheck_has_a_row_of_its_own(self, app, db, seed_user, card, books):
        """A third redemption the next paycheck: two rows, the item priced from the first."""
        with app.app_context():
            later = a_later_period(seed_user)
            offset = (later.start_date - _day(seed_user, 0)).days + 1
            third = _payment_of(_as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "30.00", offset),
            ).id)

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            row = db.session.get(TransactionEntry, third).transaction
            assert row.due_date == later.start_date
            assert row.settled_on == _day(seed_user, offset)
            item = held_cash_back_item(card.id)
            assert sorted(
                len(one.entries) for one in item.transactions
            ) == [1, 2]
            assert _versions(item.id) == [(_day(seed_user, 0), NO_PRICE)]

    def test_a_category_the_owner_filed_it_under_does_not_stay(
        self, app, db, seed_user, card,
    ):
        """The owner's income answer filed it as Salary; the item has none."""
        with app.app_context():
            row = _filed_as_income(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
                _CASH_BACK[0],
            )
            assert row.category_id == seed_user["categories"]["Salary"].id
            payment = _payment_of(row.id)

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            row = db.session.get(TransactionEntry, payment).transaction
            assert row.template_id == held_cash_back_item(card.id).id
            assert row.category_id is None

    def test_the_item_is_the_one_the_producer_makes(
        self, app, db, seed_user, card, books,
    ):
        """No category, a spending envelope, $0.00 from the paycheck's first day, linked."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)

            item = held_cash_back_item(card.id)
            assert item.name == CASH_BACK_ITEM_NAME
            assert item.account_id == card.id
            assert item.user_id == seed_user["user"].id
            assert item.category_id is None
            assert item.transaction_type_id == ref_cache.txn_type_id(
                TxnTypeEnum.EXPENSE,
            )
            assert item.is_envelope is True
            assert item.companion_visible is False
            assert item.is_active is True
            assert item.recurs is False
            assert _versions(item.id) == [(_day(seed_user, 0), NO_PRICE)]
            assert db.session.query(CardCashBackItem).count() == 1

    def test_the_emptied_one_offs_are_gone(
        self, app, db, seed_user, card, books,
    ):
        """R-BAL27: a rule-less definition with no row defines nothing."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            for row_id in books["cash_back"]:
                assert db.session.get(Transaction, row_id) is None
            for template_id in books["one_offs"]:
                assert db.session.get(TransactionTemplate, template_id) is None
                assert _versions(template_id) == []

    def test_the_deposit_and_the_cash_back_on_checking_are_untouched(
        self, app, db, seed_user, card, books,
    ):
        """Not cash back on a card: every column, definition and price as it was."""
        with app.app_context():
            before = [_whole(books[key]) for key in ("deposit", "on_checking")]

            run_migration_callable(_MIGRATION.upgrade, db.session)

            assert [
                _whole(books[key]) for key in ("deposit", "on_checking")
            ] == before

    def test_no_balance_moves(self, app, db, seed_user, card, books):
        """The card holds -800.00 + 15.00 + 25.00 + 40.00 = -720.00 both sides."""
        with app.app_context():
            checking = seed_user["account"]
            held = (_balance(seed_user, card), _balance(seed_user, checking))
            assert held[0] == Decimal("-720.00")

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            assert (
                _balance(seed_user, card), _balance(seed_user, checking),
            ) == held

    def test_a_second_upgrade_moves_nothing(
        self, app, db, seed_user, card, books,
    ):
        """No income one-off is left matched to cash back, so the next pass finds none."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)

            assert _MIGRATION.cash_back_one_offs(db.session.connection()) == []


class TestTheUndoAfterTheUpgrade:
    """The act that made a one-off can take back the redemption it became."""

    def test_the_first_leaves_the_row_for_the_other(
        self, app, db, seed_user, card, books,
    ):
        """Undone, the $15.00 goes; the row stays holding the $25.00."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)
            (first, second) = books["payments"]

            statement_match.release_match(
                _match_of(first), seed_user["user"].id, card.id,
            )
            db.session.commit()

            db.session.expire_all()
            assert db.session.get(TransactionEntry, first) is None
            (row,) = held_cash_back_item(card.id).transactions
            assert [entry.id for entry in row.entries] == [second]
            # -800.00 + 25.00 + 40.00.
            assert _balance(seed_user, card) == Decimal("-735.00")

    def test_the_last_takes_the_row_and_the_item(
        self, app, db, seed_user, card, books,
    ):
        """The second undone, then the first, whose act made the row: nothing left."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)

            for entry_id in reversed(books["payments"]):
                statement_match.release_match(
                    _match_of(entry_id), seed_user["user"].id, card.id,
                )
                db.session.commit()

            db.session.expire_all()
            assert held_cash_back_item(card.id) is None
            assert db.session.query(CardCashBackItem).count() == 0
            # -800.00 + 40.00.
            assert _balance(seed_user, card) == Decimal("-760.00")

    @pytest.mark.parametrize("there_and_back", (False, True))
    def test_one_the_owner_had_edited_is_still_refused(
        self, app, db, seed_user, card, books, there_and_back,
    ):
        """A note on the one-off since its act: the undo refuses before, after, and back."""
        with app.app_context():
            (first, _second) = books["cash_back"]
            db.session.get(Transaction, first).notes = "From the summer trip"
            db.session.commit()
            match_id = _match_of(books["payments"][0])

            run_migration_callable(_MIGRATION.upgrade, db.session)
            if there_and_back:
                run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            with pytest.raises(ValidationError, match="edited"):
                statement_match.release_match(
                    match_id, seed_user["user"].id, card.id,
                )


class TestACardThatHoldsAnItemAlready:
    """A redemption the import placed since step#1038, beside an old one-off."""

    @pytest.mark.parametrize("old_day", (5, 7))
    def test_the_one_off_joins_the_row_the_item_holds(
        self, app, db, seed_user, card, old_day,
    ):
        """One item, one row, two redemptions, on the same day or another.

        The row's close and the item's price stand, and the old act is not
        recorded as having made a row it did not.
        """
        with app.app_context():
            placed = _redeemed(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[1], "25.00", 7),
            )
            row_id = placed.transaction_id
            payment = _payment_of(_as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", old_day),
            ).id)
            before = _whole(row_id)

            run_migration_callable(_MIGRATION.upgrade, db.session)

            joined = db.session.get(TransactionEntry, payment)
            assert joined.transaction_id == row_id
            assert joined.amount == Decimal("-15.00")
            assert _whole(row_id) == before
            assert db.session.query(CardCashBackItem).count() == 1
            assert _made_by(_match_of(payment)) == {
                (None, payment, joined.version_id),
            }


class TestTheUpgradeRefuses:
    """Rows it cannot move without guessing money or a day."""

    def test_a_row_set_back_to_projected(self, app, db, seed_user, card):
        """The owner says it has not come, its matched line says it has: named, unchanged."""
        with app.app_context():
            row = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            transaction_service.apply_requested_status(
                row, ref_cache.status_id(StatusEnum.PROJECTED),
            )
            db.session.commit()
            assert _match_of(_payment_of(row.id)) is not None
            before = _whole(row.id)

            with pytest.raises(
                RuntimeError,
                match=(
                    rf"transaction {row.id} on card {card.id} is matched to a "
                    rf"cash back line and set back to Projected"
                ),
            ):
                run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.rollback()

            assert _whole(row.id) == before
            assert held_cash_back_item(card.id) is None

    @pytest.mark.parametrize(
        ("merchant", "amount"),
        (
            (_STORE, "40.00"),
            # Cash back going OUT is no redemption, as the import routes it.
            (_CASH_BACK[0], "-5.00"),
        ),
    )
    def test_a_match_naming_cash_back_and_another_line(
        self, app, db, seed_user, card, merchant, amount,
    ):
        """Part of the row is something else: named, nothing changed."""
        with app.app_context():
            row = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            _add_to_its_match(
                _payment_of(row.id), _line(seed_user, card, merchant, amount, 6),
            )
            before = _whole(row.id)

            with pytest.raises(
                RuntimeError,
                match=(
                    rf"transaction {row.id} on card {card.id} is matched to a "
                    rf"cash back line together with another line or another row"
                ),
            ):
                run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.rollback()

            assert _whole(row.id) == before

    def test_a_match_naming_cash_back_and_another_row(
        self, app, db, seed_user, card,
    ):
        """The store's deposit row joins the cash back's match: named, nothing changed.

        Staged in SQL by moving the deposit's movement into the cash back
        row's match, the shape a hand-built group of two rows has.
        """
        with app.app_context():
            row = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            deposit = _filed_as_income(
                seed_user, card, _line(seed_user, card, _STORE, "40.00", 6),
                _STORE,
            )
            db.session.execute(sqlalchemy.text(
                "UPDATE budget.statement_match_members SET match_id = :match "
                "WHERE transaction_entry_id = ANY(:entries)"
            ), {
                "match": _match_of(_payment_of(row.id)),
                "entries": [_payment_of(deposit.id)],
            })
            db.session.commit()
            before = _whole(row.id)

            with pytest.raises(
                RuntimeError,
                match=(
                    rf"transaction {row.id} on card {card.id} is matched to a "
                    rf"cash back line together with another line or another row"
                ),
            ):
                run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.rollback()

            assert _whole(row.id) == before


class TestItMovesWhatTheImportCallsCashBack:
    """The rows it moves are the ones the import's own rule calls redemptions."""

    def test_the_rows_moved_are_the_import_rules_answer(
        self, app, db, seed_user, card,
    ):
        """Graded against ``redeems_cash_back`` itself, over five deposits.

        Day 1: Capital One's ``CASH BACK``.  Day 2: SECU's download naming
        ``CREDIT-CASH BACK REWARD``, which SECU's own words never call cash
        back.  Day 3: the store's deposit, which a later Capital One download
        calls ``CASH BACK``; the line's merchant is still the store, the
        earliest naming sighting's (R-BI16), and the store is now a merchant
        the card's words call cash back.  Day 4: another of the store's
        deposits, cash back by its merchant.  Day 6: a bakery's.
        """
        with app.app_context():
            staged = {
                1: _line(seed_user, card, _CASH_BACK[0], "1.00", 1),
                3: _line(seed_user, card, _STORE, "3.00", 3),
                4: _line(seed_user, card, _STORE, "4.00", 4),
                6: _line(seed_user, card, "Bakery", "6.00", 6),
            }
            staged[2] = a_bank_line(
                seed_user,
                an_import(
                    seed_user, card, source=StatementSourceEnum.SECU_CHECKING_CSV,
                ),
                amount="2.00", posted_on=_day(seed_user, 2),
                description=_CASH_BACK[1], merchant=_CASH_BACK[1],
            )
            a_sighting(
                seed_user,
                an_import(
                    seed_user, card,
                    source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
                    created_at=datetime.now(timezone.utc) + timedelta(hours=1),
                ),
                staged[3], description=_CASH_BACK[0], merchant=_CASH_BACK[0],
            )
            db.session.commit()
            payments = {
                day: _payment_of(_as_before_the_ruling(seed_user, card, line).id)
                for day, line in staged.items()
            }
            bars = an_answers(seed_user, card).bars
            expected = {
                payments[day] for day, line in staged.items()
                if bars.redeems_cash_back(line.merchant_id)
                and is_inflow(line.amount)
            }
            # The oracle is not vacuous: three of the five, by hand.
            assert expected == {payments[day] for day in (1, 3, 4)}

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            (row,) = held_cash_back_item(card.id).transactions
            assert {entry.id for entry in row.entries} == expected


class TestWhatTheUpgradeLeaves:
    """A row the import never filed as cash back is not one of its redemptions."""

    def test_an_expense_row_matched_to_cash_back_is_left(
        self, app, db, seed_user, card,
    ):
        """The import made only income one-offs: the row and its definition as they were.

        Staged in SQL by making the cash back one-off an expense, row and
        definition both, a state no door writes beside such a line.
        """
        with app.app_context():
            row = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            expense = ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
            for table, key in (
                ("transactions", row.id), ("transaction_templates", row.template_id),
            ):
                db.session.execute(sqlalchemy.text(
                    f"UPDATE budget.{table} SET transaction_type_id = :expense "
                    f"WHERE id = :id"
                ), {"expense": expense, "id": key})
            db.session.commit()
            before = _whole(row.id)

            run_migration_callable(_MIGRATION.upgrade, db.session)

            assert _whole(row.id) == before
            assert held_cash_back_item(card.id) is None

    def test_a_row_of_a_definition_that_repeats_is_left(
        self, app, db, seed_user, card,
    ):
        """Not a one-off: the row, its definition and its repeat stay."""
        with app.app_context():
            row = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            make_cadence_rule(
                db.session.get(TransactionTemplate, row.template_id), MONTHLY,
                fires_on_day=_day(seed_user, 5).day,
            )
            db.session.commit()
            before = _whole(row.id)

            run_migration_callable(_MIGRATION.upgrade, db.session)

            assert _whole(row.id) == before
            assert db.session.get(
                TransactionTemplate, row.template_id,
            ).recurs is True
            assert held_cash_back_item(card.id) is None

    def test_a_row_of_a_definition_holding_another_row_is_left(
        self, app, db, seed_user, card,
    ):
        """Not a one-off: neither of its rows moves, and no item is made."""
        with app.app_context():
            row = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            day = _day(seed_user, 8)
            sibling = place_row_of(
                db.session.get(TransactionTemplate, row.template_id),
                a_scope(seed_user, card).period_holding(day, "it"),
                scenario_id=seed_user["scenario"].id, due_date=day,
            )
            db.session.commit()
            before = [_whole(row.id), _whole(sibling.id)]

            run_migration_callable(_MIGRATION.upgrade, db.session)

            assert [_whole(row.id), _whole(sibling.id)] == before
            assert held_cash_back_item(card.id) is None
