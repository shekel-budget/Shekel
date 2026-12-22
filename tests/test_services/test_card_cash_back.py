"""
Shekel Budget App -- a card's one Cash back item, made where a write needs it (step#1038)

:func:`app.services.card_cash_back.cash_back_item_for` is the one producer of
the item every redemption on a card is an entry under (ruling#5568):

* the first call makes the item, a spending envelope on the card with no
  repeat, no category, named "Cash back", priced $0.00 from the day given
  (ruling#5812: its entries are money back, never income), and the link
  naming it;
* every later call answers the same definition and writes nothing;
* an account that is not a card is refused before anything is written;
* the two questions the doors ask answer for the item and only for it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction_template import TransactionTemplate
from app.services import template_amount_service
from app.services.card_cash_back import (
    CASH_BACK_ITEM_NAME,
    cash_back_item_for,
    holds_a_cash_back_item,
)
from app.services.card_cash_back_item import is_a_cash_back_item
from tests._test_helpers import create_account_of_type

#: The day the item's price is dated from in these tests; the series is flat,
#: so any day reads the same.
_DAY = date(2026, 3, 12)


def _card(seed_user, name="Visa"):
    """A Credit Card account of *seed_user*'s."""
    return create_account_of_type(seed_user, db.session, "Credit Card", name)


def _definitions_on(account_id):
    """Every transaction definition on *account_id*."""
    return db.session.query(TransactionTemplate).filter(
        TransactionTemplate.account_id == account_id,
    ).all()


class TestTheFirstCallMakesTheItem:
    """What the item is when it is made."""

    def test_the_item_and_its_link(self, app, seed_user):
        """A spending envelope on the card, uncategorized, $0.00, and its link."""
        with app.app_context():
            card = _card(seed_user)
            db.session.commit()

            item = cash_back_item_for(card, priced_from=_DAY)
            db.session.commit()

            assert item.account_id == card.id
            assert item.user_id == card.user_id
            assert item.name == CASH_BACK_ITEM_NAME == "Cash back"
            assert item.category_id is None
            assert item.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
            assert item.recurs is False
            assert item.is_envelope is True
            assert item.companion_visible is False
            versions = template_amount_service.amount_versions(item)
            assert [(v.effective_date, v.amount) for v in versions] == [
                (_DAY, Decimal("0.00")),
            ]
            link = db.session.query(CardCashBackItem).one()
            assert (link.card_account_id, link.transaction_template_id, link.user_id) == (
                card.id, item.id, card.user_id,
            )


class TestLaterCallsAnswerTheSameItem:
    """The item is made once."""

    def test_a_second_call_writes_nothing(self, app, seed_user):
        """The same definition, one link, one definition on the card."""
        with app.app_context():
            card = _card(seed_user)
            first = cash_back_item_for(card, priced_from=_DAY)
            db.session.commit()

            again = cash_back_item_for(card, priced_from=date(2026, 9, 4))
            db.session.commit()

            assert again.id == first.id
            assert db.session.query(CardCashBackItem).count() == 1
            assert [t.id for t in _definitions_on(card.id)] == [first.id]
            # The later day dated nothing: the one version stands.
            assert [v.effective_date for v in template_amount_service.amount_versions(again)] == [
                _DAY,
            ]

    def test_a_renamed_item_is_still_found(self, app, seed_user):
        """The item is found by its link, never by its name."""
        with app.app_context():
            card = _card(seed_user)
            first = cash_back_item_for(card, priced_from=_DAY)
            first.name = "Venture rewards"
            db.session.commit()

            assert cash_back_item_for(card, priced_from=_DAY).id == first.id


class TestOnlyACardHoldsOne:
    """Refused before anything is written."""

    def test_checking_is_refused(self, app, seed_user):
        """The checking account: refused by name, no definition, no link."""
        with app.app_context():
            checking = seed_user["account"]
            before = len(_definitions_on(checking.id))
            with pytest.raises(ValidationError, match=(
                f"Only a credit card holds cash back, and {checking.name} is not one"
            )):
                cash_back_item_for(checking, priced_from=_DAY)
            assert len(_definitions_on(checking.id)) == before
            assert db.session.query(CardCashBackItem).count() == 0


class TestTheDoorsQuestions:
    """``is_a_cash_back_item`` and ``holds_a_cash_back_item``."""

    def test_each_answers_for_the_item_alone(self, app, seed_user):
        """True for the item and its card; false for another definition and account."""
        with app.app_context():
            card = _card(seed_user)
            other_card = _card(seed_user, name="Amex")
            item = cash_back_item_for(card, priced_from=_DAY)
            other = TransactionTemplate(
                user_id=card.user_id, account_id=card.id, category_id=None,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
                name="Statement credit",
            )
            db.session.add(other)
            db.session.commit()

            assert is_a_cash_back_item(item.id) is True
            assert is_a_cash_back_item(other.id) is False
            assert holds_a_cash_back_item(card.id) is True
            assert holds_a_cash_back_item(other_card.id) is False
