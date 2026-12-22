"""
Shekel Budget App -- a card's cash-back one-offs become its redemptions (step#1038, task#5677)

Migration ``d98d419b349b`` moves every live income one-off on a card that is
matched to a cash-back line under the card's Cash back item (ruling#5568), and
its downgrade moves each row of an item back to a one-off of its own.

**The one-offs are what the import wrote before step#1038**, and production's
import still writes: money coming in on a card from a merchant the card's
words call cash back was the income door's whatever nobody had answered
(``CreationBars.unclaimed_money_in`` answered INCOME for it), and the door
minted a one-off of its own (``mint_uncategorized``).  Since step#1038 the
door records such a line as a redemption, so :func:`_as_before_the_ruling`
restates the old routing for the one call: no line redeems cash back, and
money nobody answered for is income.  An ordinary deposit on a card reached
the income door, then as now, only through the owner's income answer for its
merchant (ruling R-HT(a)), so the store's deposit is staged that way.

Graded both ways on that, beside the deposit and a cash back one-off on
checking, which neither direction touches: each moved row keeps its figure,
day, status and match, and no balance moves.  Each refusal is fired, and
each names its rows and leaves the books as they were.

The migration's steps are driven through ``run_migration_callable`` on the
session's own connection, the idiom the chain's other migration tests use.
The figures and the store are made up; the cash back names are the bank's own
words.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
import sqlalchemy

from app import ref_cache
from app.enums import AmountSourceEnum, StatementSourceEnum, TxnTypeEnum
from app.extensions import db
from app.models.card_cash_back_item import CardCashBackItem
from app.models.statement_match import StatementMatchCreation
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import balance_at, statement_match
from app.services.balance_at import BalanceContext
from app.services.card_cash_back import (
    CASH_BACK_ITEM_NAME,
    NO_PRICE,
    held_cash_back_item,
    place_redemption,
)
from app.services.one_off import place_row_of, restate_price
from app.services.statement_match import (
    CreationBars,
    IncomeCreation,
    LinePipeline,
)
from app.services.statement_match._rules import is_inflow
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    make_cadence_rule,
    resolved_amount,
    run_migration_callable,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_scope,
    a_sighting,
    an_answers,
    add_income,
    an_import,
)

_MIGRATION = load_migration_module(
    "d98d419b349b_a_cards_cash_back_one_offs_are_its_redemptions.py",
)

#: Capital One's two names for cash back, off the real files.
_CASH_BACK = ("CASH BACK", "CREDIT-CASH BACK REWARD")
_STORE = "Corner Market"

#: What the card is opened owing.
_OWED = Decimal("-800.00")


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $800.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    db.session.commit()
    return card


def _day(seed_user, offset):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _line(seed_user, account, merchant, amount, offset):
    """Stage and commit one line on *account*'s card download, *offset* days in.

    The bank's description is the merchant's name with a reference after it,
    so a reader that took one for the other names the wrong words.
    """
    line = a_bank_line(
        seed_user,
        an_import(
            seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        ),
        amount=amount, posted_on=_day(seed_user, offset),
        description=f"{merchant} REF{offset:04d}", merchant=merchant,
    )
    db.session.commit()
    return line


def _add_to_its_match(row_id, line):
    """Add *line* to the match that made row *row_id*, as a hand-built group does.

    Staged in SQL: the shape a group of several lines has, beside the
    import's one-line match.
    """
    db.session.execute(sqlalchemy.text(
        "INSERT INTO budget.statement_match_members "
        "(match_id, account_id, bank_statement_line_id) "
        "VALUES (:match, :account, :line)"
    ), {
        "match": _held(row_id)["creation"][0], "account": line.account_id,
        "line": line.id,
    })
    db.session.commit()


def _as_before_the_ruling(seed_user, account, line):
    """Record *line* as the import did before step#1038; return the row.

    The old routing for this one call (the module docstring says why it is
    production's): no line redeems cash back, and money nobody answered for
    is income, so the income door mints a one-off of its own.
    """
    with patch.object(CreationBars, "redeems_cash_back", return_value=False), \
            patch.object(CreationBars, "unclaimed_money_in", LinePipeline.INCOME):
        recorded = add_income(
            seed_user, IncomeCreation(line_id=line.id), account=account,
        )
    db.session.commit()
    return db.session.get(Transaction, recorded.transaction_id)


def _filed_as_income(seed_user, account, line, merchant):
    """Answer *merchant*'s deposits as Salary income, then record *line*; return the row.

    The owner's income answer for a merchant (ruling R-HT(a)), which files a
    deposit as a one-off under that category, on a card as anywhere.
    """
    a_rule(
        seed_user, merchant, account=account,
        income_category_id=seed_user["categories"]["Salary"].id,
    )
    db.session.commit()
    return _as_before_the_ruling(seed_user, account, line)


def _redemption(seed_user, card, line):
    """Record *line* as the import does now, a row of the card's item."""
    recorded = add_income(seed_user, IncomeCreation(line_id=line.id), account=card)
    db.session.commit()
    return db.session.get(Transaction, recorded.transaction_id)


def _balance(seed_user, account):
    """Return what the books say *account* holds, two days after the last line."""
    day = _day(seed_user, 9)
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _held(row_id):
    """Return what row *row_id* holds that no direction may move, read fresh."""
    db.session.expire_all()
    row = db.session.get(Transaction, row_id)
    creation = db.session.query(StatementMatchCreation).filter_by(
        transaction_id=row_id,
    ).one()
    return {
        "figure": resolved_amount(row),
        "due": row.due_date,
        "occurs": row.occurs_on,
        "period": row.pay_period_id,
        "status": row.status_id,
        "settled": (row.settled_on, row.settled_day_basis_id),
        "version": row.version_id,
        "entries": sorted(
            (entry.id, entry.amount, entry.settled_on) for entry in row.entries
        ),
        "creation": (creation.match_id, creation.created_version_id),
    }


def _whole(row_id):
    """Return every column of row *row_id* and of its definition, read fresh."""
    db.session.expire_all()
    row = db.session.execute(sqlalchemy.text(
        "SELECT * FROM budget.transactions WHERE id = :id"
    ), {"id": row_id}).mappings().one()
    definition = db.session.execute(sqlalchemy.text(
        "SELECT * FROM budget.transaction_templates WHERE id = :id"
    ), {"id": row["template_id"]}).mappings().one()
    versions = db.session.execute(sqlalchemy.text(
        "SELECT effective_date, amount FROM budget.template_amount_versions "
        "WHERE transaction_template_id = :id ORDER BY effective_date"
    ), {"id": row["template_id"]}).all()
    return dict(row), dict(definition), versions


def _versions(template_id):
    """Return a definition's price series as ``(day, amount)``, oldest first."""
    return db.session.execute(sqlalchemy.text(
        "SELECT effective_date, amount FROM budget.template_amount_versions "
        "WHERE transaction_template_id = :id ORDER BY effective_date"
    ), {"id": template_id}).all()


def _one_off_of(row):
    """Return *row*'s definition, asserting it is a one-off holding only it."""
    definition = db.session.get(TransactionTemplate, row.template_id)
    assert definition.recurs is False
    assert [one.id for one in definition.transactions] == [row.id]
    return definition


@pytest.fixture(name="books")
def _books(app, db, seed_user, card):  # pylint: disable=unused-argument
    """The old shape: two cash-back one-offs and a deposit on the card, one on checking.

    $15.00 of cash back on day 5 and $25.00 on day 7, under both of Capital
    One's names; a $40.00 deposit from a store on day 5, which the card's
    statement does not call cash back, filed as Salary by the owner's answer;
    and $10.00 under the cash back name on checking's import, which is no
    card.
    """
    checking = seed_user["account"]
    first = _as_before_the_ruling(
        seed_user, card, _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
    )
    second = _as_before_the_ruling(
        seed_user, card, _line(seed_user, card, _CASH_BACK[1], "25.00", 7),
    )
    deposit = _filed_as_income(
        seed_user, card, _line(seed_user, card, _STORE, "40.00", 5), _STORE,
    )
    on_checking = _as_before_the_ruling(
        seed_user, checking,
        _line(seed_user, checking, _CASH_BACK[0], "10.00", 5),
    )
    return {
        "cash_back": (first.id, second.id),
        "one_offs": (first.template_id, second.template_id),
        "deposit": deposit.id,
        "on_checking": on_checking.id,
    }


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
    """Both cash-back one-offs move under one item; nothing else moves."""

    def test_the_rows_are_the_cards_items_and_own_their_figures(
        self, app, db, seed_user, card, books,
    ):
        """Each row: the item's, named and filed as it is, owning its figure."""
        with app.app_context():
            before = [_held(row_id) for row_id in books["cash_back"]]

            run_migration_callable(_MIGRATION.upgrade, db.session)

            item = held_cash_back_item(card.id)
            for row_id, held in zip(books["cash_back"], before):
                row = db.session.get(Transaction, row_id)
                assert row.template_id == item.id
                assert row.name == CASH_BACK_ITEM_NAME
                assert row.category_id is None
                # R-BAL43's shape for one occurrence of a many-row definition.
                assert row.amount_source_id is None
                assert row.is_override is True
                # Figure, day, occurrence, paycheck, status, settle day,
                # movements and the match's record of having made the row,
                # its version included, are all as they were.
                assert _held(row_id) == held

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

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            assert row.template_id == held_cash_back_item(card.id).id
            assert row.category_id is None

    def test_the_item_is_the_one_the_producer_makes(
        self, app, db, seed_user, card, books,
    ):
        """No category, income, $0.00 from the earliest moved row's day, linked."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)

            item = held_cash_back_item(card.id)
            assert item.name == CASH_BACK_ITEM_NAME
            assert item.account_id == card.id
            assert item.user_id == seed_user["user"].id
            assert item.category_id is None
            assert item.transaction_type_id == ref_cache.txn_type_id(
                TxnTypeEnum.INCOME,
            )
            assert item.is_envelope is False
            assert item.companion_visible is False
            assert item.is_active is True
            assert item.recurs is False
            assert _versions(item.id) == [(_day(seed_user, 5), NO_PRICE)]
            assert db.session.query(CardCashBackItem).count() == 1

    def test_the_emptied_one_offs_are_gone(
        self, app, db, seed_user, card, books,
    ):
        """R-BAL27: a rule-less definition with no row defines nothing."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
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
        """The moved rows are an item's, so the next pass finds none."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)

            assert _MIGRATION.cash_back_one_offs(db.session.connection()) == []

    def test_its_undo_takes_a_moved_row_back_whole(
        self, app, db, seed_user, card, books,
    ):
        """The version the act recorded still holds, so the undo removes the row."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)
            (first_id, second_id) = books["cash_back"]
            match_id = _held(first_id)["creation"][0]

            statement_match.release_match(
                match_id, seed_user["user"].id, card.id,
            )
            db.session.commit()

            db.session.expire_all()
            assert db.session.get(Transaction, first_id) is None
            # The item stays for its other row: -800.00 + 25.00 + 40.00.
            assert db.session.get(Transaction, second_id).template_id == (
                held_cash_back_item(card.id).id
            )
            assert _balance(seed_user, card) == Decimal("-735.00")


class TestACardThatHoldsAnItemAlready:
    """A redemption the import placed since step#1038, beside an old one-off."""

    def test_the_one_off_joins_the_item_the_card_holds(
        self, app, db, seed_user, card,
    ):
        """One item, two rows; the item's own price is not restated."""
        with app.app_context():
            placed = _redemption(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[1], "25.00", 7),
            )
            old = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            item_id = placed.template_id
            series = _versions(item_id)

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            assert db.session.get(Transaction, old.id).template_id == item_id
            assert db.session.query(CardCashBackItem).count() == 1
            assert _versions(item_id) == series

    def test_a_one_off_on_a_day_the_item_answers_is_refused(
        self, app, db, seed_user, card,
    ):
        """The item holds one row a day: both rows named, nothing changed."""
        with app.app_context():
            placed = _redemption(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[1], "25.00", 5),
            )
            old = _as_before_the_ruling(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            before = _whole(old.id)

            with pytest.raises(
                RuntimeError,
                match=(
                    rf"transactions {placed.id}, {old.id} are cash back on "
                    rf"card {card.id} on {_day(seed_user, 5)}"
                ),
            ):
                run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.rollback()

            assert _whole(old.id) == before


class TestTheUpgradeRefuses:
    """Rows it cannot move without merging or guessing money."""

    def test_two_on_one_card_and_day(self, app, db, seed_user, card):
        """Both named; no item made; both still one-offs."""
        with app.app_context():
            rows = [
                _as_before_the_ruling(
                    seed_user, card,
                    _line(seed_user, card, name, amount, 5),
                )
                for name, amount in zip(_CASH_BACK, ("15.00", "25.00"))
            ]
            before = [_whole(row.id) for row in rows]

            with pytest.raises(
                RuntimeError,
                match=rf"transactions {rows[0].id}, {rows[1].id} are cash back",
            ):
                run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.rollback()

            assert [_whole(row.id) for row in rows] == before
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
                row.id, _line(seed_user, card, merchant, amount, 6),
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
                "match": _held(row.id)["creation"][0],
                "entries": [entry[0] for entry in _held(deposit.id)["entries"]],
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
            rows = {
                day: _as_before_the_ruling(seed_user, card, line)
                for day, line in staged.items()
            }
            bars = an_answers(seed_user, card).bars
            expected = {
                rows[day].id for day, line in staged.items()
                if bars.redeems_cash_back(line.merchant_id)
                and is_inflow(line.amount)
            }
            # The oracle is not vacuous: three of the five, by hand.
            assert expected == {rows[day].id for day in (1, 3, 4)}

            run_migration_callable(_MIGRATION.upgrade, db.session)

            db.session.expire_all()
            item = held_cash_back_item(card.id)
            assert {
                row.id for row in rows.values()
                if db.session.get(Transaction, row.id).template_id == item.id
            } == expected


class TestWhatTheUpgradeLeaves:
    """A row the import never filed as cash back is not one of its redemptions."""

    def test_an_expense_row_matched_to_cash_back_is_left(
        self, app, db, seed_user, card,
    ):
        """Never under the INCOME item: the row and its definition as they were.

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


class TestTheDowngrade:
    """Each item row back to a one-off of its own; the item gone."""

    def test_each_row_is_a_one_off_named_for_its_line(
        self, app, db, seed_user, card, books,
    ):
        """Named as the bank names the merchant, priced by its own figure."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)
            moved = [_held(row_id) for row_id in books["cash_back"]]

            run_migration_callable(_MIGRATION.downgrade, db.session)

            for row_id, held, name in zip(books["cash_back"], moved, _CASH_BACK):
                row = db.session.get(Transaction, row_id)
                definition = _one_off_of(row)
                assert definition.name == name
                assert row.name == name
                assert definition.category_id is None
                assert row.category_id is None
                assert definition.transaction_type_id == ref_cache.txn_type_id(
                    TxnTypeEnum.INCOME,
                )
                assert definition.is_envelope is False
                assert definition.companion_visible is False
                assert _versions(definition.id) == [(row.due_date, held["figure"])]
                assert row.amount_source_id == ref_cache.amount_source_id(
                    AmountSourceEnum.TEMPLATE,
                )
                assert row.is_override is False
                assert _held(row_id) == held

    def test_the_item_and_its_link_are_gone(
        self, app, db, seed_user, card, books,
    ):
        """No item, so the revision below may drop its table."""
        with app.app_context():
            run_migration_callable(_MIGRATION.upgrade, db.session)
            item_id = held_cash_back_item(card.id).id

            run_migration_callable(_MIGRATION.downgrade, db.session)

            db.session.expire_all()
            assert db.session.query(CardCashBackItem).count() == 0
            assert db.session.get(TransactionTemplate, item_id) is None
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

    def test_a_row_the_grid_priced_through_the_item_keeps_its_figure(
        self, app, db, seed_user, card,
    ):
        """The item's only row, re-priced on the grid, reads the item's series.

        ``one_off.restate_price`` is what the popover does with a figure typed
        on a definition's only row: the item's version becomes $20.00 and the
        row reads it, so the downgrade prices the one-off from the series.
        """
        with app.app_context():
            placed = _redemption(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            restate_price(placed, Decimal("20.00"))
            db.session.commit()
            assert placed.amount_source_id is not None
            held = _held(placed.id)
            assert held["figure"] == Decimal("20.00")

            run_migration_callable(_MIGRATION.downgrade, db.session)

            row = db.session.get(Transaction, placed.id)
            assert _versions(_one_off_of(row).id) == [
                (row.due_date, Decimal("20.00")),
            ]
            assert _held(placed.id) == held

    def test_a_row_is_named_for_its_earliest_posted_line(
        self, app, db, seed_user, card,
    ):
        """A group of two cash back lines: the day-3 line names the one-off."""
        with app.app_context():
            placed = _redemption(
                seed_user, card,
                _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
            )
            _add_to_its_match(
                placed.id, _line(seed_user, card, _CASH_BACK[1], "1.00", 3),
            )

            run_migration_callable(_MIGRATION.downgrade, db.session)

            row = db.session.get(Transaction, placed.id)
            assert _one_off_of(row).name == _CASH_BACK[1]

    def test_a_line_naming_no_merchant_names_it_by_its_description(
        self, app, db, seed_user, card,
    ):
        """``merchant_label``'s fallback: what the bank calls the line NOW.

        A later download shows the line in other words, and those name it.
        """
        with app.app_context():
            line = _line(seed_user, card, _CASH_BACK[0], "15.00", 5)
            placed = _redemption(seed_user, card, line)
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

            row = db.session.get(Transaction, placed.id)
            assert _one_off_of(row).name == "CASH BACK STATEMENT CREDIT"

    def test_a_row_matching_no_line_is_refused(self, app, db, seed_user, card):
        """A redemption added by hand (task#5577) has no line to be named for."""
        with app.app_context():
            day = _day(seed_user, 5)
            placed = place_redemption(
                card, a_scope(seed_user, card).period_holding(day, "it"),
                on=day, amount=Decimal("15.00"),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()
            before = _whole(placed.id)

            with pytest.raises(
                RuntimeError,
                match=(
                    rf"1 cash back row\(s\) match no bank line \(transaction "
                    rf"{placed.id} on card {card.id}\)"
                ),
            ):
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()

            assert _whole(placed.id) == before
            assert db.session.query(CardCashBackItem).count() == 1
