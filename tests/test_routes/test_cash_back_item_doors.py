"""
Shekel Budget App -- the doors that would break a card's Cash back item (step#1038)

A card's Cash back item is the income definition every redemption on the card
is a row of (ruling#5568).  It stays on its card, stays income and never
repeats, so each door that could change one of those refuses with a sentence
before the database's key or rule would refuse the flush, and each refusal has
its control: the same act on an account or a definition the item is not goes
through.

* the account edit door re-typing a card holding its item
  (:data:`app.utils.account_validation.CASH_BACK_ITEM_KEEPS_ITS_CARD`);
* the definition's own edit form, its save, its archive and its delete
  (:data:`app.routes.templates.crud.CASH_BACK_ITEM_HAS_NO_FORM`);
* the grid's full-edit card offers no *Make this repeat* for one of its rows.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import AcctCategoryEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.ref import AccountType
from app.models.transaction_template import TransactionTemplate
from app.routes.templates.crud import CASH_BACK_ITEM_HAS_NO_FORM
from app.services.card_cash_back import cash_back_item_for
from app.services.one_off import OneOffToPlace, place_one_off, place_row_of
from app.utils.account_validation import CASH_BACK_ITEM_KEEPS_ITS_CARD
from tests._test_helpers import create_account_of_type, derived_span


def _visa(seed_user):
    """A Credit Card account of *seed_user*'s named Visa."""
    return create_account_of_type(seed_user, db.session, "Credit Card", "Visa")


def _item_of(card, period):
    """The card's Cash back item, made with its price dated *period*'s start, committed."""
    item = cash_back_item_for(card, priced_from=period.start_date)
    db.session.commit()
    return item


def _one_off(seed_user, period):
    """A plain one-off on checking in *period*, which no card names, committed."""
    row = place_one_off(
        OneOffToPlace(
            user_id=seed_user["user"].id,
            account_id=seed_user["account"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            name="Kindle",
            amount=Decimal("12.34"),
            category_id=seed_user["categories"]["Groceries"].id,
        ),
        derived_span(period),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return row


def _full_edit(auth_client, row):
    """Return the grid's full-edit card for *row*, rendered."""
    response = auth_client.get(f"/transactions/{row.id}/full-edit")
    assert response.status_code == 200
    return response.data.decode()


def _flashes(auth_client):
    """Return the unconsumed flash messages left by an unfollowed redirect."""
    with auth_client.session_transaction() as sess:
        return [message for _category, message in sess.get("_flashes", [])]


def _store_credit_type(seed_user):
    """A custom Liability type that is not revolving, committed.

    A card re-typed to it crosses neither posting boundary (the amortizing
    flag and the ledger class both stay), so no refusal but the item's can
    answer the re-type.
    """
    store_credit = AccountType(
        user_id=seed_user["user"].id, name="Store credit",
        category_id=ref_cache.acct_category_id(AcctCategoryEnum.LIABILITY),
    )
    db.session.add(store_credit)
    db.session.commit()
    return store_credit


class TestTheAccountEditDoor:
    """A card holding its Cash back item stays a card."""

    def test_re_typing_a_card_holding_its_item_is_refused(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The edit names the card, and the type stands."""
        with app.app_context():
            card = _visa(seed_user)
            _item_of(card, seed_periods_today[0])
            store_credit = _store_credit_type(seed_user)
            card_type = card.account_type_id

            response = auth_client.post(
                f"/accounts/{card.id}",
                data={"account_type_id": str(store_credit.id)},
            )

            assert response.status_code == 302
            assert response.headers["Location"].endswith(f"/accounts/{card.id}/edit")
            assert _flashes(auth_client) == [
                CASH_BACK_ITEM_KEEPS_ITS_CARD.format(card="Visa"),
            ]
            db.session.expire_all()
            assert db.session.get(Account, card.id).account_type_id == card_type

    def test_re_typing_a_card_holding_no_item_goes_through(
        self, app, auth_client, seed_user,
    ):
        """The control: the same re-type of a card with no Cash back item."""
        with app.app_context():
            card = _visa(seed_user)
            db.session.commit()
            store_credit = _store_credit_type(seed_user)

            response = auth_client.post(
                f"/accounts/{card.id}",
                data={"account_type_id": str(store_credit.id)},
            )

            assert response.status_code == 302
            assert not any("cash back" in m for m in _flashes(auth_client))
            db.session.expire_all()
            assert db.session.get(Account, card.id).account_type_id == store_credit.id


class TestTheDefinitionsDoors:
    """The item's edit form, save, archive and delete each refuse it."""

    def _refused(self, auth_client, response, item):
        """Assert *response* is the item's refusal: to the grid, named, nothing changed."""
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/grid")
        assert _flashes(auth_client) == [
            CASH_BACK_ITEM_HAS_NO_FORM.format(name="Cash back"),
        ]
        db.session.expire_all()
        stored = db.session.get(TransactionTemplate, item.id)
        assert stored is not None
        assert stored.is_active is True
        assert stored.recurs is False

    def test_the_edit_form_is_refused(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """GET of the item's edit form: refused to the grid."""
        with app.app_context():
            item = _item_of(_visa(seed_user), seed_periods_today[0])
            self._refused(
                auth_client, auth_client.get(f"/templates/{item.id}/edit"), item,
            )

    def test_its_save_is_refused_before_the_form_is_read(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A save moving it to checking as an expense: refused, the item unchanged."""
        with app.app_context():
            card = _visa(seed_user)
            item = _item_of(card, seed_periods_today[0])
            response = auth_client.post(f"/templates/{item.id}", data={
                "name": "Cash back",
                "account_id": str(seed_user["account"].id),
                "transaction_type_id": str(ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)),
                "version_id": str(item.version_id),
            })
            self._refused(auth_client, response, item)
            assert db.session.get(TransactionTemplate, item.id).account_id == card.id

    def test_its_archive_is_refused(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Archive: refused, the item stays active."""
        with app.app_context():
            item = _item_of(_visa(seed_user), seed_periods_today[0])
            self._refused(
                auth_client, auth_client.post(f"/templates/{item.id}/archive"), item,
            )

    def test_its_delete_is_refused(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Delete: refused, the item stands."""
        with app.app_context():
            item = _item_of(_visa(seed_user), seed_periods_today[0])
            self._refused(
                auth_client, auth_client.post(f"/templates/{item.id}/hard-delete"), item,
            )

    def test_another_one_offs_edit_form_opens(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The control: a one-off no card names opens its edit form."""
        with app.app_context():
            row = _one_off(seed_user, seed_periods_today[0])
            response = auth_client.get(f"/templates/{row.template_id}/edit")
            assert response.status_code == 200
            assert _flashes(auth_client) == []


class TestTheFullEditCard:
    """*Make this repeat* is not offered on a row of the item."""

    def test_a_row_of_the_item_offers_no_repeat(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A placed row of the item: no link; a plain one-off's row: the link."""
        with app.app_context():
            period = seed_periods_today[0]
            item = _item_of(_visa(seed_user), period)
            row = place_row_of(
                item, derived_span(period), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()
            assert row.is_placed is True

            html = _full_edit(auth_client, row)
            assert "Make this repeat" not in html
            assert f"/templates/{item.id}/edit" not in html

            plain = _one_off(seed_user, period)
            html = _full_edit(auth_client, plain)
            assert "Make this repeat" in html
