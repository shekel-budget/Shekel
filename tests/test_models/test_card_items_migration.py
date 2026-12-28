"""
Shekel Budget App -- a card's own items, from the table of its cash back alone (step#1247)

Revision ``c4d8f1a6e925`` (task#6696, ruling#6719) renames
``budget.card_cash_back_items`` to ``budget.card_items`` and gives each row a
kind; ``b5c8e2d7f914`` (step#1038, task#5575) had made that table.  Graded here,
on this test's clone:

* up and down on a database holding a Cash back item, on two owners' cards: the
  row keeps its key, its card, its definition and its stamps, and down leaves
  every name, key and rule as it found them;
* the same on a database holding none;
* what each direction makes is what the other took away, by name: the rule that
  only a card holds one refuses on both sides of it, naming its own table;
* down refuses while a card holds an Interest or a Fees item, naming each, and
  changes nothing;
* ``b5c8e2d7f914``'s own round trip, below it, as it was.
"""

import pytest
from sqlalchemy import exc, text

from app import ref_cache
from app.enums import AcctTypeEnum, CardItemKindEnum
from app.extensions import db
from app.models.card_item import CardItem
from app.services.card_item import card_item_for
from tests._card_items import (
    cash_back_item_for,
    down_past_the_card_items,
    run_below_the_card_items,
    up_past_the_card_items,
)
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    run_migration_callable,
)

_MADE_THE_TABLE = load_migration_module(
    "b5c8e2d7f914_a_card_owns_one_cash_back_item.py",
)

#: What each table's rows are, but for the kind the older one has no place for.
_ROWS = (
    "SELECT id, card_account_id, transaction_template_id, user_id, created_at, "
    "updated_at FROM budget.{table} ORDER BY id"
)


def _named(prefix):
    """Every object of the two shapes whose name holds *prefix*, with its definition.

    The table's columns, constraints and sequence, its triggers and the
    accounts' and types' triggers the rule attaches, and the rule's functions.
    """
    return {
        "constraints": dict(db.session.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE contype <> 'n' AND conname LIKE :like"
        ), {"like": f"%{prefix}%"}).all()),
        "columns": db.session.execute(text(
            "SELECT column_name, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_schema = 'budget' AND table_name = :table "
            "ORDER BY column_name"
        ), {"table": prefix}).all(),
        "triggers": sorted(db.session.execute(text(
            "SELECT tgname FROM pg_trigger "
            "WHERE NOT tgisinternal AND tgname LIKE :like"
        ), {"like": f"audit_{prefix}"}).scalars()),
    }


def _rule(stem):
    """The names the card-only rule of *stem* has installed: functions and triggers."""
    return (
        sorted(db.session.execute(text(
            "SELECT p.proname FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'budget' AND p.proname LIKE :like"
        ), {"like": f"%{stem}_card_revolves"}).scalars()),
        sorted(db.session.execute(text(
            "SELECT tgname FROM pg_trigger "
            "WHERE NOT tgisinternal AND tgname LIKE :like"
        ), {"like": f"ck_{stem}_card_revolves%"}).scalars()),
    )


def _whole_rule(stem):
    """What :func:`_rule` answers while the rule of *stem* stands whole."""
    return (
        sorted((f"check_{stem}_card_revolves", f"{stem}_card_revolves")),
        [
            f"ck_{stem}_card_revolves_on_account",
            f"ck_{stem}_card_revolves_on_item",
            f"ck_{stem}_card_revolves_on_type",
        ],
    )


def _kinds_exist():
    """Whether ``ref.card_item_kinds`` is there."""
    return db.session.execute(
        text("SELECT to_regclass('ref.card_item_kinds') IS NOT NULL")
    ).scalar()


def _down():
    """Run the revision's downgrade, after the one newer that rests on it."""
    down_past_the_card_items(db.session)


def _up():
    """Run the revision's upgrade, and the one newer after it."""
    up_past_the_card_items(db.session)


def _card(bundle, name="Visa"):
    """A credit card of *bundle*'s owner."""
    return create_account_of_type(bundle, db.session, "Credit Card", name)


class TestBothDirections:
    """The table of cash back items is the card items' again, and back."""

    @pytest.mark.parametrize("holding", (True, False), ids=("an_item", "none"))
    def test_the_round_trip_leaves_what_it_found(
        self, app, seed_user, seed_second_user, holding,
    ):
        """Every row, name, key and rule, with an item on each of two cards and with none."""
        with app.app_context():
            if holding:
                for bundle in (seed_user, seed_second_user):
                    cash_back_item_for(_card(bundle))
            db.session.commit()
            at_head = (_named("card_items"), _rule("card_item"))
            rows = db.session.execute(text(_ROWS.format(table="card_items"))).all()
            assert len(rows) == (2 if holding else 0)
            assert at_head[1] == _whole_rule("card_item")

            _down()

            assert db.session.execute(
                text(_ROWS.format(table="card_cash_back_items"))
            ).all() == rows
            below = _named("card_cash_back_items")
            assert {name for name, *_ in below["columns"]} == {
                "id", "card_account_id", "transaction_template_id", "user_id",
                "created_at", "updated_at",
            }
            assert set(below["constraints"]) == {
                "card_cash_back_items_pkey",
                "card_cash_back_items_user_id_fkey",
                "fk_card_cash_back_items_definition",
                "fk_card_cash_back_items_owner",
                "uq_card_cash_back_items_card_account_id",
                "uq_card_cash_back_items_transaction_template_id",
            }
            assert below["triggers"] == ["audit_card_cash_back_items"]
            assert _rule("cash_back") == _whole_rule("cash_back")
            assert _rule("card_item") == ([], [])
            assert _named("card_items") == {
                "constraints": {}, "columns": [], "triggers": [],
            }
            assert not _kinds_exist()

            _up()

            assert (_named("card_items"), _rule("card_item")) == at_head
            assert db.session.execute(
                text(_ROWS.format(table="card_items"))
            ).all() == rows
            assert _rule("cash_back") == ([], [])
            assert _named("card_cash_back_items")["columns"] == EMPTY_LIST

    def test_every_row_there_is_becomes_a_cash_back_item(self, app, seed_user):
        """The table held nothing else, so the kind of each is exact."""
        with app.app_context():
            cash_back_item_for(_card(seed_user))
            cash_back_item_for(_card(seed_user, name="Amex"))
            db.session.commit()

            _down()
            _up()

            assert [
                ref_cache.card_item_kind_member(item.kind_id)
                for item in db.session.query(CardItem)
            ] == [CardItemKindEnum.CASH_BACK] * 2

    def test_only_a_card_holds_one_below_it_too(self, app, seed_user):
        """The older rule is back over its own table: a card re-typed is refused at commit."""
        with app.app_context():
            card = _card(seed_user)
            cash_back_item_for(card)
            db.session.commit()
            card_id = card.id

            _down()

            db.session.execute(text(
                "UPDATE budget.accounts SET account_type_id = :t WHERE id = :a"
            ), {"t": ref_cache.acct_type_id(AcctTypeEnum.SAVINGS), "a": card_id})
            with pytest.raises(
                exc.ProgrammingError,
                match="only a credit card can hold a Cash back item",
            ):
                db.session.commit()
            db.session.rollback()


class TestTheDowngradeRefuses:
    """The older table has no place for a second kind of item."""

    def test_while_a_card_holds_its_interest_and_its_fees(self, app, seed_user):
        """It names the card, each kind and each definition, and changes nothing."""
        with app.app_context():
            card = _card(seed_user)
            cash_back_item_for(card)
            interest = card_item_for(card, CardItemKindEnum.INTEREST)
            fees = card_item_for(card, CardItemKindEnum.FEE)
            db.session.commit()
            before = (_named("card_items"), _rule("card_item"))

            with pytest.raises(RuntimeError, match=(
                rf"2 item\(s\) hold a card's interest or fees "
                rf"\(card {card.id} \(fee, definition {fees.id}\), "
                rf"card {card.id} \(interest, definition {interest.id}\)\)"
            )):
                _down()
            db.session.rollback()

            assert (_named("card_items"), _rule("card_item")) == before
            assert db.session.query(CardItem).count() == 3


class TestTheRevisionThatMadeTheTable:
    """``b5c8e2d7f914`` below the rename, as step#1038 graded it at head."""

    @staticmethod
    def _made():
        """Everything that revision makes: the table, its superkey, its rule, its audit."""
        superkeys = db.session.execute(text(
            "SELECT count(*) FROM pg_constraint "
            "WHERE conname = 'uq_transaction_templates_id_account'"
        )).scalar()
        named = _named("card_cash_back_items")
        return (
            bool(named["columns"]), superkeys, _rule("cash_back"),
            named["triggers"],
        )

    def test_the_revision_round_trips(self, app):
        """Down drops all it made; up restores it, rule and audit trigger included."""
        with app.app_context():
            whole = (
                True, 1, _whole_rule("cash_back"), ["audit_card_cash_back_items"],
            )
            _down()
            assert self._made() == whole
            run_migration_callable(_MADE_THE_TABLE.downgrade, db.session)
            assert self._made() == (False, 0, ([], []), [])
            run_migration_callable(_MADE_THE_TABLE.upgrade, db.session)
            assert self._made() == whole

    def test_the_downgrade_refuses_while_a_card_holds_an_item(self, app, seed_user):
        """It names the card and the definition, and drops nothing."""
        with app.app_context():
            card = _card(seed_user)
            item = cash_back_item_for(card)
            db.session.commit()
            with pytest.raises(
                RuntimeError,
                match=(
                    rf"1 card\(s\) hold a Cash back item "
                    rf"\(card {card.id} \(definition {item.id}\)\)"
                ),
            ):
                run_below_the_card_items(_MADE_THE_TABLE.downgrade, db.session)
            assert db.session.query(CardItem).count() == 1
