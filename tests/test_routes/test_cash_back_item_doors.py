"""
Shekel Budget App -- the doors that would break a card's Cash back item (step#1038)

A card's Cash back item is the spending item every redemption on the card is
an entry under (ruling#5568, ruling#5812).  It stays on its card, stays
spending whose entries are money back, and never repeats, so each door that
could change one of those refuses with a sentence before the database's key or
rule would refuse the flush, and each refusal has its control: the same act on
an account, a definition or a row the item is not goes through.

* the account edit door re-typing a card holding its item
  (:data:`app.utils.account_validation.CARD_ITEM_KEEPS_ITS_CARD`);
* the definition's own edit form, its save, its archive and its delete
  (:data:`app.routes.templates._edit.CARD_ITEM_HAS_NO_FORM`);
* the grid's full-edit card offers no *Make this repeat* for one of its rows;
* the doors of a row holding a redemption: its Status stays Paid, it goes on
  tracking its entries, it takes no typed amount and no purchase added by hand,
  and its page offers none of the four.

The card's Interest and Fees items meet the same doors in
``test_a_cards_interest_and_fees_doors`` (step#1247).
"""

import re
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import (
    AcctCategoryEnum,
    StatusEnum,
    TxnTypeEnum,
)
from app.extensions import db
from app.models.account import Account
from app.models.ref import AccountType
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import template_amount_service, transaction_service
from app.services.card_item import NO_PRICE
from app.services.one_off import OneOffToPlace, place_one_off, place_row_of
from app.utils.dates import display_today
from tests._card_items import cash_back_item_for, redeemed_by_hand
from tests._empty import EMPTY_LIST
from tests._events import bought, event, event_of, events_of, purchases_of
from tests._test_helpers import (
    an_entered_day,
    create_account_of_type,
    derived_span,
    leftover_answer_for,
    is_an_envelope,
    row_to_place,
)
from tests.test_routes._undo_button import said, undo_button


def _visa(seed_user):
    """A Credit Card account of *seed_user*'s named Visa."""
    return create_account_of_type(seed_user, db.session, "Credit Card", "Visa")


def _item_of(card):
    """The card's Cash back item, made as its first redemption makes it, committed."""
    item = cash_back_item_for(card)
    db.session.commit()
    return item


def _one_off(seed_user, period, *, account=None, is_envelope=False):
    """A plain one-off in *period*, on checking or *account*, which no card names, committed."""
    row = place_one_off(
        OneOffToPlace(
            user_id=seed_user["user"].id,
            account_id=(account or seed_user["account"]).id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            name="Kindle",
            leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
            amount=Decimal("12.34"),
            category_id=seed_user["categories"]["Groceries"].id,
        ),
        derived_span(period), row_to_place(),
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
        self, app, auth_client, seed_user,
    ):
        """The edit names the card, and the type stands."""
        with app.app_context():
            card = _visa(seed_user)
            _item_of(card)
            store_credit = _store_credit_type(seed_user)
            card_type = card.account_type_id

            response = auth_client.post(
                f"/accounts/{card.id}",
                data={"account_type_id": str(store_credit.id)},
            )

            assert response.status_code == 302
            assert response.headers["Location"].endswith(f"/accounts/{card.id}/edit")
            assert _flashes(auth_client) == [
                "'Visa' holds the cash back it has redeemed, so it must stay a "
                "credit card. To use another type, create a new account of that "
                "type.",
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
            "'Cash back' is your card's Cash back item, which holds the cash "
            "back the card has redeemed, so it stays on its card, never "
            "repeats, and goes when its last row is deleted. Rename it or give "
            "it a category from one of its rows on the grid.",
        ]
        db.session.expire_all()
        stored = db.session.get(TransactionTemplate, item.id)
        assert stored is not None
        assert stored.is_active is True
        assert stored.recurs is False

    def test_the_edit_form_is_refused(
        self, app, auth_client, seed_user,
    ):
        """GET of the item's edit form: refused to the grid."""
        with app.app_context():
            item = _item_of(_visa(seed_user))
            self._refused(
                auth_client, auth_client.get(f"/templates/{item.id}/edit"), item,
            )

    def test_its_save_is_refused_before_the_form_is_read(
        self, app, auth_client, seed_user,
    ):
        """A save moving it to checking as income: refused, the item unchanged."""
        with app.app_context():
            card = _visa(seed_user)
            item = _item_of(card)
            response = auth_client.post(f"/templates/{item.id}", data={
                "name": "Cash back",
                "account_id": str(seed_user["account"].id),
                "transaction_type_id": str(ref_cache.txn_type_id(TxnTypeEnum.INCOME)),
                "version_id": str(item.version_id),
            })
            self._refused(auth_client, response, item)
            stored = db.session.get(TransactionTemplate, item.id)
            assert stored.newest_account_id == card.id
            assert stored.transaction_type_id == ref_cache.txn_type_id(
                TxnTypeEnum.EXPENSE,
            )

    def test_its_archive_is_refused(
        self, app, auth_client, seed_user,
    ):
        """Archive: refused, the item stays active."""
        with app.app_context():
            item = _item_of(_visa(seed_user))
            self._refused(
                auth_client, auth_client.post(f"/templates/{item.id}/archive"), item,
            )

    def test_its_delete_is_refused(
        self, app, auth_client, seed_user,
    ):
        """Delete: refused, the item stands."""
        with app.app_context():
            item = _item_of(_visa(seed_user))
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
            assert _flashes(auth_client) == EMPTY_LIST


class TestTheFullEditCard:
    """*Make this repeat* is not offered on a row of the item."""

    def test_a_row_of_the_item_offers_no_repeat(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A placed row of the item: no link; a plain one-off's row: the link."""
        with app.app_context():
            period = seed_periods_today[0]
            item = _item_of(_visa(seed_user))
            row = place_row_of(
                item, derived_span(period),
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()
            assert row.is_placed is True

            html = _full_edit(auth_client, row)
            assert "Make this repeat" not in html
            assert f"/templates/{item.id}/edit" not in html

            plain = _one_off(seed_user, period)
            html = _full_edit(auth_client, plain)
            assert "Make this repeat" in html


def _paid_rows(seed_user, periods):
    """Two Paid envelopes on a card, each holding one entry: ``(cash back, kindle)``.

    The first is the Cash back item's, holding $25.00 redeemed today; the
    second a one-off envelope of $12.34 with a $12.34 purchase, the control.
    """
    card = _visa(seed_user)
    today = display_today()
    (share,) = event(redeemed_by_hand(seed_user, card, "25.00", on=today).side.id).shares
    kindle = _one_off(
        seed_user, [one for one in periods if one.start_date <= today][-1],
        account=card, is_envelope=True,
    )
    bought(kindle, Decimal("12.34"), today)
    transaction_service.settle_from_entries(
        kindle, settle_day=an_entered_day(today),
    )
    db.session.commit()
    return db.session.get(Transaction, share.plan.id), kindle


def _save(auth_client, row, **fields):
    """PATCH *fields* onto *row* as its full-edit card's Save does."""
    return auth_client.patch(f"/transactions/{row.id}", data={
        "version_id": str(row.version_id), **fields,
    })


def _offered(html, name):
    """Return the ``<option>`` values of the select *name* in *html* that can be picked."""
    select = re.search(rf'<select[^>]*name="{name}".*?</select>', html, re.S)
    return [
        value for value, rest in re.findall(
            r'<option value="(\d+)"([^>]*)>', select.group(0),
        ) if "disabled" not in rest
    ]


class TestARowHoldingARedemption:
    """The row is the cash back redeemed under it, Paid, and nothing besides."""

    def test_its_status_stays_paid(self, auth_client, seed_user, seed_periods_today):
        """Set back to Projected: refused in words; the Kindle beside it goes back."""
        cash_back, kindle = _paid_rows(seed_user, seed_periods_today)
        projected = str(ref_cache.status_id(StatusEnum.PROJECTED))

        refused = _save(auth_client, cash_back, status_id=projected)
        taken = _save(auth_client, kindle, status_id=projected)

        assert refused.status_code == 400
        assert (
            "is cash back your card has already redeemed, so it stays paid. To "
            "correct or remove a redemption, edit or delete it in the list under "
            "the row."
        ) in unescape(refused.get_data(as_text=True))
        assert taken.status_code == 200
        db.session.expire_all()
        assert db.session.get(Transaction, cash_back.id).status.is_settled is True
        assert db.session.get(Transaction, kindle.id).status.is_settled is False

    @pytest.mark.parametrize("fields", (
        lambda: {"leftover_answer_id": leftover_answer_for()},
        lambda: {"settled_amount": "30.00"},
    ), ids=("a bill's answer", "a typed Actual"))
    def test_it_stays_its_redemptions(
        self, auth_client, seed_user, seed_periods_today, fields,
    ):
        """Made unpaid until paid, or an Actual typed over it: refused, -$25.00 as it was."""
        cash_back, _kindle = _paid_rows(seed_user, seed_periods_today)

        refused = _save(auth_client, cash_back, **fields())

        assert refused.status_code == 400
        assert (
            "Correct or delete one there, or record one with Redeem on the "
            "card's page."
        ) in unescape(refused.get_data(as_text=True))
        db.session.expire_all()
        row = db.session.get(Transaction, cash_back.id)
        assert is_an_envelope(row.template) is True
        assert [one.amount for one in events_of(row)] == [Decimal("-25.00")]

    def test_a_figure_typed_for_it_re_prices_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """finding#5745: $30.00 typed as its amount is refused, and the item is still $0.00.

        The popover's amount on a definition's only row restates the
        definition's price (R-BAL21), which this item's prices nothing.  Its
        rows are Paid from birth and stay so, and a Paid row's amount is not
        edited, so the write has no way in.
        """
        cash_back, _kindle = _paid_rows(seed_user, seed_periods_today)

        refused = _save(
            auth_client, cash_back,
            estimated_amount="30.00", estimated_amount_as_rendered="0.00",
        )

        assert refused.status_code == 400
        db.session.expire_all()
        row = db.session.get(Transaction, cash_back.id)
        assert row.is_override is False
        assert row.amount_source_id is not None
        assert [
            version.amount
            for version in template_amount_service.amount_versions(row.template)
        ] == [NO_PRICE]

    def test_it_takes_no_purchase_by_hand(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """An add posted to its list: refused, naming Redeem; the Kindle takes one."""
        cash_back, kindle = _paid_rows(seed_user, seed_periods_today)
        purchase = {
            "amount": "5.00", "description": "Coffee",
            "purchased_on": display_today().isoformat(),
        }

        refused = auth_client.post(
            f"/transactions/{cash_back.id}/entries", data=purchase,
        )
        taken = auth_client.post(
            f"/transactions/{kindle.id}/entries", data=purchase,
        )

        assert refused.status_code == 400
        assert (
            "lists the cash back your card has redeemed.  Record a redemption "
            "with Redeem on the card's page."
        ) in unescape(refused.get_data(as_text=True))
        assert taken.status_code == 200
        db.session.expire_all()
        assert len(events_of(db.session.get(Transaction, cash_back.id))) == 1
        assert len(purchases_of(db.session.get(Transaction, kindle.id))) == 2

    def test_its_card_offers_its_category_and_none_of_those(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The category open, as any paid one-off's is (step#6229), and no Reopen.

        No tracking box, no amount, no Remaining.  Where the Kindle's page draws
        Reopen, this one says why the row stays paid (ruling#6495), and names
        redemptions, not purchases (task#6162).
        """
        cash_back, kindle = _paid_rows(seed_user, seed_periods_today)

        html = _full_edit(auth_client, cash_back)
        control = _full_edit(auth_client, kindle)

        category = re.search(r'<select[^>]*name="category_id"[^>]*>', html).group(0)
        assert "disabled" not in category
        assert "Files all of this card's cash back, past and to come." in html
        assert "Files all of this card's cash back" not in control
        assert "disabled" not in re.search(
            r'<select[^>]*name="category_id"[^>]*>', control,
        ).group(0)
        assert undo_button(html) is None
        assert undo_button(control).words == "Reopen"
        assert 'name="leftover_answer_id"' not in html
        assert 'name="leftover_answer_id"' in control
        assert 'name="settled_amount"' not in html
        assert (
            f"{cash_back.name} is cash back your card has already redeemed, so it "
            "stays paid. To correct or remove a redemption, edit or delete it in "
            "the list under the row."
        ) in said(html)
        assert "reopen the envelope first" not in said(html)
        assert "To change these, reopen the envelope first." in said(control)
        assert "without reopening" not in said(html)
        assert "add or correct a purchase here without reopening" in said(control)
        assert "Redemptions" in html
        assert "Purchases" not in html
        assert "Purchases" in control

    def test_its_list_draws_the_redemption_and_no_remaining(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """-$25.00 and where to record another, no add form; emptied, it says so.

        Remaining is a budget's, and this row has none: $0.00 less -$25.00 would
        read as $25.00 left to spend.
        """
        cash_back, kindle = _paid_rows(seed_user, seed_periods_today)

        def drawn(row):
            page = auth_client.get(f"/transactions/{row.id}/entries")
            assert page.status_code == 200
            return " ".join(unescape(page.get_data(as_text=True)).split())

        listed, control = drawn(cash_back), drawn(kindle)

        assert "-$25.00" in listed
        assert "Record a redemption with Redeem on the card's page." in listed
        assert f'hx-post="/transactions/{cash_back.id}/entries' not in listed
        assert "Remaining" not in listed
        assert f'hx-post="/transactions/{kindle.id}/entries' in control
        assert "Remaining" in control

        deleted = auth_client.delete(
            f"/transactions/{cash_back.id}/entries/{event_of(cash_back).ref}",
        )
        assert deleted.status_code == 200
        assert "No redemptions recorded" in drawn(cash_back)
