"""The downgrade: each redemption becomes a one-off of its own, and the item goes.

What the package grades, and how its old shape is staged, is its ``__init__``'s.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy

from app import ref_cache
from app.enums import StatementSourceEnum, StatusEnum, TxnTypeEnum
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transaction_template import TransactionTemplate
from app.services import statement_match
from app.services.card_cash_back import held_cash_back_item
from tests._test_helpers import resolved_amount, run_migration_callable
from tests.test_services.test_statement_match._builders import (
    a_sighting,
    an_import,
    redeemed_by_hand,
)

from ._helpers import (
    _CASH_BACK,
    _MIGRATION,
    _add_to_its_match,
    _balance,
    _day,
    _kept,
    _line,
    _match_of,
    _one_off_of,
    _redeemed,
    _versions,
    _whole,
    _written,
)


class TestTheDowngrade:
    """Each redemption back to a one-off of its own; the item gone."""

    def test_up_and_down_leaves_each_one_off_as_it_was(
        self, app, db, seed_user, card, books,
    ):
        """Row, movement, definition, price and the act's record: every column but keys."""
        with app.app_context():
            before = [_written(entry_id) for entry_id in books["payments"]]
            kept = [_kept(entry_id) for entry_id in books["payments"]]

            run_migration_callable(_MIGRATION.upgrade, db.session)
            run_migration_callable(_MIGRATION.downgrade, db.session)

            assert [_written(entry_id) for entry_id in books["payments"]] == before
            assert [_kept(entry_id) for entry_id in books["payments"]] == kept

    def test_each_redemption_is_a_one_off_named_for_its_line(
        self, app, db, seed_user, card,
    ):
        """Two the import recorded in one row: two Received income rows, each its own figure."""
        with app.app_context():
            entries = [
                _redeemed(
                    seed_user, card, _line(seed_user, card, name, amount, 5),
                ).id
                for name, amount in zip(_CASH_BACK, ("15.00", "25.00"))
            ]

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            for entry_id, name, figure in zip(
                entries, _CASH_BACK, (Decimal("15.00"), Decimal("25.00")),
            ):
                entry = db.session.get(TransactionEntry, entry_id)
                row = entry.transaction
                definition = _one_off_of(row)
                assert definition.name == row.name == name
                assert definition.transaction_type_id == ref_cache.txn_type_id(
                    TxnTypeEnum.INCOME,
                )
                assert definition.is_envelope is False
                assert _versions(definition.id) == [(_day(seed_user, 5), figure)]
                assert resolved_amount(row) == figure
                assert row.status_id == ref_cache.status_id(StatusEnum.RECEIVED)
                assert row.due_date == row.settled_on == _day(seed_user, 5)
                assert (entry.amount, entry.covers_settlement) == (figure, True)

    def test_its_undo_takes_a_restored_one_off_back(
        self, app, db, seed_user, card, books,
    ):
        """Up and down, the first act still removes its row: -800.00 + 25.00 + 40.00."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)
            run_migration_callable(_MIGRATION.downgrade, db.session)
            first = books["payments"][0]

            statement_match.release_match(
                _match_of(first), seed_user["user"].id, card.id,
            )
            db.session.commit()

            db.session.expire_all()
            assert db.session.get(TransactionEntry, first) is None
            assert _balance(seed_user, card) == Decimal("-735.00")

    def test_the_item_its_rows_and_its_link_are_gone(
        self, app, db, seed_user, card, books,
    ):
        """No item, so the revision below may drop its table."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)
            item = held_cash_back_item(card.id)
            item_id, (row_id,) = item.id, [row.id for row in item.transactions]

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            assert db.session.query(CardCashBackItem).count() == 0
            assert db.session.get(TransactionTemplate, item_id) is None
            assert db.session.get(Transaction, row_id) is None
            assert _versions(item_id) == []

    def test_no_balance_moves_and_the_rest_is_untouched(
        self, app, db, seed_user, card, books,
    ):
        """-720.00 on the card throughout; the deposit and checking as they were."""
        with app.app_context():
            untouched = [_whole(books[key]) for key in ("deposit", "on_checking")]
            checking = seed_user["account"]
            held = (_balance(seed_user, card), _balance(seed_user, checking))

            run_migration_callable(_MIGRATION.upgrade, db.session)
            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            assert (
                _balance(seed_user, card), _balance(seed_user, checking),
            ) == held
            assert held[0] == Decimal("-720.00")
            assert [
                _whole(books[key]) for key in ("deposit", "on_checking")
            ] == untouched

    def test_the_items_category_is_each_one_offs(self, app, db, seed_user, card):
        """Filed under Salary's group by the owner: the one-off is filed there too."""
        with app.app_context():
            entry = _redeemed(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            category = seed_user["categories"]["Salary"].id
            entry.transaction.category_id = category
            entry.transaction.template.category_id = category
            db.session.commit()

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            row = db.session.get(TransactionEntry, entry.id).transaction
            assert row.category_id == category
            assert _one_off_of(row).category_id == category

    def test_a_figure_the_owner_edited_prices_its_one_off(
        self, app, db, seed_user, card,
    ):
        """$15.00 the bank showed, made $20.00 on the entry: the one-off is $20.00."""
        with app.app_context():
            entry = _redeemed(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            entry.amount = Decimal("-20.00")
            db.session.commit()

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            row = db.session.get(TransactionEntry, entry.id).transaction
            assert _versions(_one_off_of(row).id) == [
                (_day(seed_user, 5), Decimal("20.00")),
            ]
            assert resolved_amount(row) == Decimal("20.00")

    def test_one_made_before_it_posted_is_paid_the_day_it_posted(
        self, app, db, seed_user, card,
    ):
        """Redeemed day 3, on the statement day 5: due, received and paid on day 5.

        A row's payment has no day but the day it settled (ruling R-BAL39).
        """
        with app.app_context():
            entry = _redeemed(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            entry.purchased_on = _day(seed_user, 3)
            db.session.commit()

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            entry = db.session.get(TransactionEntry, entry.id)
            assert entry.purchased_on == entry.settled_on == _day(seed_user, 5)
            assert entry.transaction.due_date == _day(seed_user, 5)

    def test_a_redemption_is_named_for_its_earliest_posted_line(
        self, app, db, seed_user, card,
    ):
        """A group of two cash back lines: the day-3 line names the one-off."""
        with app.app_context():
            entry = _redeemed(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            _add_to_its_match(
                entry.id, _line(seed_user, card, _CASH_BACK[1], "1.00", 3),
            )

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            row = db.session.get(TransactionEntry, entry.id).transaction
            assert _one_off_of(row).name == _CASH_BACK[1]

    def test_a_line_naming_no_merchant_names_it_by_its_description(
        self, app, db, seed_user, card,
    ):
        """``merchant_label``'s fallback: what the bank calls the line NOW.

        A later download shows the line in other words, and those name it.
        """
        with app.app_context():
            line = _line(seed_user, card, _CASH_BACK[0], "15.00", 5)
            entry = _redeemed(seed_user, card, line)
            a_sighting(
                seed_user,
                an_import(
                    seed_user, card,
                    source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
                    created_at=datetime.now(timezone.utc) + timedelta(hours=1),
                ),
                line, description="CASH BACK STATEMENT CREDIT",
                merchant=_CASH_BACK[0],
            )
            db.session.commit()
            db.session.execute(sqlalchemy.text(
                "UPDATE budget.statement_line_sightings SET merchant_id = NULL "
                "WHERE line_id = :line"
            ), {"line": line.id})
            db.session.commit()

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            row = db.session.get(TransactionEntry, entry.id).transaction
            assert _one_off_of(row).name == "CASH BACK STATEMENT CREDIT"


class TestTheDowngradeRefuses:
    """Redemptions the shape it restores has no place for: named, nothing changed."""

    def test_one_matching_no_line(self, app, db, seed_user, card):
        """A redemption added by hand (task#5577) has no line to be named for."""
        with app.app_context():
            entry = redeemed_by_hand(
                seed_user, card, "15.00", on=_day(seed_user, 5),
            )
            before = _whole(entry.transaction_id)

            with pytest.raises(
                RuntimeError,
                match=(
                    rf"1 cash back redemption\(s\) have no place .* entry "
                    rf"{entry.id} of transaction {entry.transaction_id} on card "
                    rf"{card.id} matches no bank line"
                ),
            ):
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()

            assert _whole(entry.transaction_id) == before
            assert db.session.query(CardCashBackItem).count() == 1

    @pytest.mark.parametrize(
        ("column", "value", "why"),
        (
            ("amount", Decimal("15.00"), "is not money back"),
            ("settled_on", None, "carries no bank day"),
        ),
    )
    def test_one_no_received_income_row_can_state(
        self, app, db, seed_user, card, column, value, why,
    ):
        """Matched, but edited above zero, or its bank day taken off it."""
        with app.app_context():
            entry = _redeemed(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            setattr(entry, column, value)
            if column == "settled_on":
                entry.settled_day_basis_id = None
            db.session.commit()

            with pytest.raises(
                RuntimeError, match=rf"entry {entry.id} of .* {why}",
            ):
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()

            assert held_cash_back_item(card.id) is not None
