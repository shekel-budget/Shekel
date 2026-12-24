"""
Shekel Budget App -- ``budget.card_cash_back_items`` (step#1038, task#5575)

The link naming a card's one Cash back item, the definition every redemption on
the card is an entry under (ruling#5568).  These tests pin the schema half:

* the card is named ONCE: a row naming a definition on another account is
  unstorable, and the definition cannot move off the card under it;
* one row per card; the owner is the card's by key;
* the row dies with its definition;
* only a credit card can hold one: :mod:`app.card_only_infrastructure`'s
  Cash back rule, one attachment at a time, each with the control that the
  legal write commits;
* the table is audited, and the revision round-trips on this test's clone,
  its downgrade refusing while a card holds an item.  Model-against-migration
  drift is the test-database builder's own refusal
  (``scripts.schema_parity.refuse_schema_drift``), not repeated here.

The rule's SQL is built by the one builder the card payment's rule is built
by, whose two race orders ``test_card_payment.test_the_card_is_a_card`` grades.
"""

import pytest
import sqlalchemy
from sqlalchemy import exc, text

from app import ref_cache
from app.audit_infrastructure import AUDITED_TABLES
from app.enums import AcctTypeEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction_template import TransactionTemplate
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    run_migration_callable,
    leftover_answer_for,
)

_MIGRATION = load_migration_module("b5c8e2d7f914_a_card_owns_one_cash_back_item.py")

#: The Cash back rule's refusal, as it words it.
_REFUSED = "only a credit card can hold a Cash back item"


def _account(seed_user, type_name="Credit Card", name="Visa"):
    """An account of *seed_user*'s of the built-in type *type_name*."""
    return create_account_of_type(seed_user, db.session, type_name, name)


def _spending_on(account, name="Cash back"):
    """A flushed rule-less spending envelope on *account*, no category (ruling#5812)."""
    template = TransactionTemplate(
        user_id=account.user_id,
        account_id=account.id,
        category_id=None,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        name=name,
        leftover_answer_id=leftover_answer_for(is_envelope=True),
    )
    db.session.add(template)
    db.session.flush()
    return template


def _item(card, template, **overrides):
    """An UNFLUSHED link naming *template* as *card*'s Cash back item."""
    row = CardCashBackItem(
        card_account_id=card.id,
        transaction_template_id=template.id,
        user_id=card.user_id,
    )
    for column, value in overrides.items():
        setattr(row, column, value)
    return row


def _retype(account_id, member):
    """Re-type *account_id* to the built-in *member* by SQL, as no door would."""
    db.session.execute(text(
        "UPDATE budget.accounts SET account_type_id = :t WHERE id = :a"
    ), {"t": ref_cache.acct_type_id(member), "a": account_id})


class TestTheCardIsNamedOnce:
    """``fk_card_cash_back_items_definition`` holds the item on its card."""

    def test_a_definition_on_another_account_is_unstorable(self, app, seed_user):
        """A link naming the card beside a definition on checking: refused at flush."""
        with app.app_context():
            card = _account(seed_user)
            on_checking = _spending_on(seed_user["account"])
            db.session.add(_item(card, on_checking))
            with pytest.raises(exc.IntegrityError, match="fk_card_cash_back_items_definition"):
                db.session.flush()
            db.session.rollback()

    def test_the_definition_cannot_move_off_the_card(self, app, seed_user):
        """Moving a linked definition to checking is refused; unlinked, it moves."""
        with app.app_context():
            card = _account(seed_user)
            linked = _spending_on(card)
            free = _spending_on(card, name="Statement credit")
            db.session.add(_item(card, linked))
            db.session.commit()
            move = text(
                "UPDATE budget.transaction_templates SET account_id = :a WHERE id = :t"
            )
            db.session.execute(move, {"a": seed_user["account"].id, "t": free.id})
            db.session.commit()
            with pytest.raises(exc.IntegrityError, match="fk_card_cash_back_items_definition"):
                db.session.execute(move, {"a": seed_user["account"].id, "t": linked.id})
            db.session.rollback()


class TestOnePerCard:
    """The card's unique key, the owner key, and what deletes the row.

    ``uq_card_cash_back_items_transaction_template_id`` is not graded here: a
    definition is on one account, so a second link naming it names the same
    card and the card's key answers first.  It is the index
    :func:`app.services.card_cash_back_item.is_a_cash_back_item` reads.
    """

    def test_a_card_holds_one_item(self, app, seed_user):
        """A second link on one card is refused by name."""
        with app.app_context():
            card = _account(seed_user)
            db.session.add(_item(card, _spending_on(card)))
            db.session.commit()
            db.session.add(_item(card, _spending_on(card, name="Cash back 2")))
            with pytest.raises(
                exc.IntegrityError, match="uq_card_cash_back_items_card_account_id",
            ):
                db.session.flush()
            db.session.rollback()

    def test_another_owner_is_unstorable(self, app, seed_user, seed_second_user):
        """A link stating another user as owner is refused by the owner key."""
        with app.app_context():
            card = _account(seed_user)
            db.session.add(_item(
                card, _spending_on(card), user_id=seed_second_user["user"].id,
            ))
            with pytest.raises(exc.IntegrityError, match="fk_card_cash_back_items_owner"):
                db.session.flush()
            db.session.rollback()

    def test_the_row_dies_with_its_definition(self, app, seed_user):
        """Deleting the definition through the session takes the link with it."""
        with app.app_context():
            card = _account(seed_user)
            template = _spending_on(card)
            db.session.add(_item(card, template))
            db.session.commit()
            db.session.delete(template)
            db.session.commit()
            assert db.session.query(CardCashBackItem).count() == 0


class TestOnlyACardHoldsOne:
    """The Cash back rule, one attachment at a time, each with its control."""

    def test_a_card_is_accepted(self, app, seed_user):
        """The control: a link on a credit card commits."""
        with app.app_context():
            card = _account(seed_user)
            db.session.add(_item(card, _spending_on(card)))
            db.session.commit()
            assert db.session.query(CardCashBackItem).count() == 1

    def test_a_non_card_is_refused_at_commit(self, app, seed_user):
        """A link on a savings account: the flush passes, the commit refuses."""
        with app.app_context():
            savings = _account(seed_user, "Savings", "Rainy day")
            db.session.add(_item(savings, _spending_on(savings)))
            db.session.flush()
            with pytest.raises(exc.ProgrammingError, match=_REFUSED):
                db.session.commit()
            db.session.rollback()
            assert db.session.query(CardCashBackItem).count() == 0

    def test_re_typing_the_card_is_refused_at_commit(self, app, seed_user):
        """A card holding an item re-typed to savings: refused, the type stands."""
        with app.app_context():
            card = _account(seed_user)
            db.session.add(_item(card, _spending_on(card)))
            db.session.commit()
            card_type = card.account_type_id
            _retype(card.id, AcctTypeEnum.SAVINGS)
            with pytest.raises(exc.ProgrammingError, match=_REFUSED):
                db.session.commit()
            db.session.rollback()
            db.session.expire_all()
            assert db.session.get(Account, card.id).account_type_id == card_type

    def test_re_typing_and_back_in_one_transaction_commits(self, app, seed_user):
        """The control: what the transaction LEAVES is a card, so nothing refuses."""
        with app.app_context():
            card = _account(seed_user)
            db.session.add(_item(card, _spending_on(card)))
            db.session.commit()
            _retype(card.id, AcctTypeEnum.SAVINGS)
            _retype(card.id, AcctTypeEnum.CREDIT_CARD)
            db.session.commit()
            db.session.expire_all()
            assert db.session.get(Account, card.id).account_type_id == (
                ref_cache.acct_type_id(AcctTypeEnum.CREDIT_CARD)
            )

    def test_turning_the_types_flag_off_is_refused(self, app, seed_user):
        """The type arm: the statement itself refuses while a card of it holds one."""
        with app.app_context():
            card = _account(seed_user)
            db.session.add(_item(card, _spending_on(card)))
            db.session.commit()
            with pytest.raises(exc.ProgrammingError, match=_REFUSED):
                db.session.execute(text(
                    "UPDATE ref.account_types SET has_revolving_credit = FALSE "
                    "WHERE id = :t"
                ), {"t": card.account_type_id})
            db.session.rollback()


class TestAuditAndMigration:
    """The audit trigger, and the revision's round trip on this test's clone."""

    #: Everything the revision makes, by name: the table, the superkey, the
    #: rule's two functions and three attachments, and the audit trigger.
    _CENSUS = sqlalchemy.text(
        "SELECT "
        "to_regclass('budget.card_cash_back_items') IS NOT NULL, "
        "(SELECT count(*) FROM pg_constraint "
        " WHERE conname = 'uq_transaction_templates_id_account'), "
        "(SELECT count(*) FROM pg_proc p "
        " JOIN pg_namespace n ON n.oid = p.pronamespace "
        " WHERE n.nspname = 'budget' AND p.proname IN "
        " ('check_cash_back_card_revolves', 'cash_back_card_revolves')), "
        "(SELECT count(*) FROM pg_trigger "
        " WHERE tgname LIKE 'ck\\_cash\\_back\\_card\\_revolves%' "
        " AND NOT tgisinternal), "
        "(SELECT count(*) FROM pg_trigger "
        " WHERE tgname = 'audit_card_cash_back_items')"
    )

    def test_the_table_is_audited(self, app):
        """``AUDITED_TABLES`` names it and its trigger is attached."""
        with app.app_context():
            assert ("budget", "card_cash_back_items") in AUDITED_TABLES
            assert db.session.execute(self._CENSUS).one()[4] == 1

    def test_the_revision_round_trips(self, app):
        """Down drops all it made; up restores it, rule and audit trigger included."""
        with app.app_context():
            assert tuple(db.session.execute(self._CENSUS).one()) == (True, 1, 2, 3, 1)
            run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.commit()
            assert tuple(db.session.execute(self._CENSUS).one()) == (False, 0, 0, 0, 0)
            run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.commit()
            assert tuple(db.session.execute(self._CENSUS).one()) == (True, 1, 2, 3, 1)

    def test_the_downgrade_refuses_while_a_card_holds_an_item(self, app, seed_user):
        """It names the card and the definition, and drops nothing."""
        with app.app_context():
            card = _account(seed_user)
            template = _spending_on(card)
            db.session.add(_item(card, template))
            db.session.commit()
            with pytest.raises(
                RuntimeError,
                match=(
                    rf"1 card\(s\) hold a Cash back item "
                    rf"\(card {card.id} \(definition {template.id}\)\)"
                ),
            ):
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()
            assert tuple(db.session.execute(self._CENSUS).one()) == (True, 1, 2, 3, 1)
            assert db.session.query(CardCashBackItem).count() == 1
