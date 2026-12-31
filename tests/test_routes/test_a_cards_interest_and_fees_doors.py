"""
Shekel Budget App -- the doors that would break a card's Interest or Fees item (step#1247)

A card's Interest and Fees are items it owns as its Cash back is (ruling#6719),
and each door treats them the same way but one (the step's decision on it):

* the account stays a credit card, and the item has no edit form, save, archive
  or delete of its own;
* a row of it stays paid, goes on tracking its entries and takes no typed
  amount, its category files all of the card's money of that kind, and its list
  draws no Remaining;
* **a charge can be added to it by hand in its list**, where a row of cash back
  sends the owner to Redeem: no other door records one a statement never showed.

Each sentence names the item in hand, never cash back, and is written out here
as the owner reads it.  ``test_cash_back_item_doors`` holds the Cash back item's
own, and the controls: the same acts on an envelope no card names.
"""

from datetime import timedelta
from decimal import Decimal
from html import unescape
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import AcctCategoryEnum, CardItemKindEnum, StatusEnum
from app.extensions import db
from app.models.account import Account
from app.models.ref import AccountType
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.utils.dates import display_today
from tests._card_items import charged_under
from tests._cards import add_card
from tests._events import purchases_of
from tests._popups import bills_popup
from tests._statement_forms import form_fields
from tests._test_helpers import is_an_envelope, leftover_answer_for
from tests.test_routes._undo_button import said, undo_button


class _Kind(NamedTuple):
    """One of the two kinds and the words its doors say it in.

    Attributes:
        kind: Which item.
        name: What it is called.
        holds: What it holds, as the edit form's refusal says it.
        account_holds: What its card holds, as the re-type refusal says it.
        lists: What a row of it lists, with "your card has charged" after.
        files: What picking its category files.
    """

    kind: CardItemKindEnum
    name: str
    holds: str
    account_holds: str
    lists: str
    files: str


_INTEREST = _Kind(
    CardItemKindEnum.INTEREST, "Interest",
    "the interest the card has charged", "the interest it has charged",
    "interest", "this card's interest",
)
_FEES = _Kind(
    CardItemKindEnum.FEE, "Fees",
    "the fees the card has charged", "the fees it has charged",
    "fees", "this card's fees",
)

pytestmark = pytest.mark.parametrize(
    "item", (_INTEREST, _FEES), ids=("interest", "fees"),
)


def _charged(seed_user, periods, item, amount="29.00"):
    """A Paid row of the card's *item* in today's paycheck, holding *amount* charged today."""
    today = display_today()
    return charged_under(
        seed_user, periods, add_card(seed_user), item.kind, (amount, today, None),
    )


def _amounts(row):
    """Return what each charge under *row* came to, smallest first."""
    return sorted(charge.amount for charge in purchases_of(row))


def _days(row):
    """Return each charge's date and the day it posted."""
    return [
        (charge.happened_on, charge.sides[0].bank_day.day) for charge in purchases_of(row)
    ]


def _save(auth_client, row, **fields):
    """PATCH *fields* onto *row* as its full-edit card's Save does."""
    return auth_client.patch(f"/transactions/{row.id}", data={
        "version_id": str(row.version_id), **fields,
    })


def _flashes(auth_client):
    """Return the unconsumed flash messages left by an unfollowed redirect."""
    with auth_client.session_transaction() as sess:
        return [message for _category, message in sess.get("_flashes", [])]


def _page(auth_client, path):
    """Return the page at *path*, one space between words, its entities read."""
    response = auth_client.get(path)
    assert response.status_code == 200
    return " ".join(unescape(response.get_data(as_text=True)).split())


def test_its_card_stays_a_card(auth_client, seed_user, seed_periods_today, item):
    """Re-typed to a liability that is no card: refused, naming what it holds."""
    row = _charged(seed_user, seed_periods_today, item)
    store_credit = AccountType(
        user_id=seed_user["user"].id, name="Store credit",
        category_id=ref_cache.acct_category_id(AcctCategoryEnum.LIABILITY),
    )
    db.session.add(store_credit)
    db.session.commit()
    card_id, card_type = row.account_id, row.account.account_type_id

    response = auth_client.post(
        f"/accounts/{card_id}", data={"account_type_id": str(store_credit.id)},
    )

    assert response.status_code == 302
    assert _flashes(auth_client) == [
        f"'Visa' holds {item.account_holds}, so it must stay a credit card. To "
        "use another type, create a new account of that type.",
    ]
    db.session.expire_all()
    assert db.session.get(Account, card_id).account_type_id == card_type


@pytest.mark.parametrize(("method", "door"), (
    ("get", "/edit"), ("post", ""), ("post", "/archive"), ("post", "/hard-delete"),
))
def test_the_definitions_own_doors_refuse_it(
    auth_client, seed_user, seed_periods_today, item, method, door,
):
    """Its edit form, save, archive and delete: each to the grid, and it stands."""
    template_id = _charged(seed_user, seed_periods_today, item).template_id

    response = getattr(auth_client, method)(f"/templates/{template_id}{door}")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/grid")
    assert _flashes(auth_client) == [
        f"'{item.name}' is your card's {item.name} item, which holds "
        f"{item.holds}, so it stays on its card, never repeats, and goes when "
        "its last row is deleted. Rename it or give it a category from one of "
        "its rows on the grid.",
    ]
    db.session.expire_all()
    stored = db.session.get(TransactionTemplate, template_id)
    assert (stored.is_active, stored.recurs) == (True, False)


def test_its_leftover_money_is_not_set_on_the_recurring_page(
    auth_client, seed_user, seed_periods_today, item,
):
    """"Unpaid until paid" posted to that page's menu: refused, and it holds charges still."""
    template_id = _charged(seed_user, seed_periods_today, item).template_id

    refused = auth_client.post(
        f"/templates/{template_id}/leftover-answer",
        data={"leftover_answer_id": str(leftover_answer_for())},
        headers={"HX-Request": "true"},
    )

    assert refused.status_code == 422
    assert f"is your card's {item.name} item, which holds {item.holds}" in unescape(
        refused.get_data(as_text=True)
    )
    db.session.expire_all()
    assert is_an_envelope(db.session.get(TransactionTemplate, template_id)) is True


def test_its_row_stays_paid(auth_client, seed_user, seed_periods_today, item):
    """Set back to Projected: refused in the item's own words, and still paid."""
    row = _charged(seed_user, seed_periods_today, item)

    refused = _save(
        auth_client, row, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
    )

    assert refused.status_code == 400
    assert (
        f"{item.name} lists {item.lists} your card has already charged, so it "
        "stays paid. To correct or remove a charge, edit or delete it in the "
        "list under the row."
    ) in unescape(refused.get_data(as_text=True))
    db.session.expire_all()
    assert db.session.get(Transaction, row.id).status.is_settled is True


@pytest.mark.parametrize("fields", (
    lambda: {"leftover_answer_id": leftover_answer_for()},
    lambda: {"settled_amount": "30.00"},
), ids=("unpaid_until_paid", "a_typed_actual"))
def test_it_stays_its_charges(
    auth_client, seed_user, seed_periods_today, item, fields,
):
    """Set to "Unpaid until paid", or an Actual typed over it: refused, $29.00 as it was."""
    row = _charged(seed_user, seed_periods_today, item)

    refused = _save(auth_client, row, **fields())

    assert refused.status_code == 400
    assert (
        f"{item.name} lists the {item.lists} your card has charged, so its "
        "figure is the charges listed under it. Correct, delete or add one there."
    ) in unescape(refused.get_data(as_text=True))
    db.session.expire_all()
    stored = db.session.get(Transaction, row.id)
    assert is_an_envelope(stored.template) is True
    assert _amounts(stored) == [Decimal("29.00")]


def test_its_page_offers_its_category_and_no_way_to_remake_it(
    auth_client, seed_user, seed_periods_today, item,
):
    """No say on money left over, no amount, no repeat, no Reopen; charges, not purchases."""
    row = _charged(seed_user, seed_periods_today, item)

    html = _page(auth_client, f"/transactions/{row.id}/full-edit")

    assert f"Files all of {item.files}, past and to come." in html
    assert "cash back" not in html.lower()
    assert undo_button(html) is None
    assert f"{item.name} lists {item.lists} your card has already charged" in said(html)
    assert 'name="leftover_answer_id"' not in html
    assert 'name="settled_amount"' not in html
    assert "Make it repeat" not in html
    assert "Charges" in html
    assert "Purchases" not in html


def test_a_charge_is_added_to_it_by_hand(
    auth_client, seed_user, seed_periods_today, item,
):
    """The window draws its add form and nothing left to spend; $5.00 more posted is taken."""
    row = _charged(seed_user, seed_periods_today, item)
    drawn = bills_popup(auth_client, row)
    assert "$29.00" in drawn
    assert f'hx-post="/transactions/{row.id}/entries"' in drawn
    assert "Add charge" in said(drawn)
    assert "left of" not in drawn
    assert "Redeem" not in drawn

    taken = auth_client.post(f"/transactions/{row.id}/entries", data={
        "amount": "5.00", "description": "Late fee",
        "purchased_on": display_today().isoformat(),
    })

    assert taken.status_code == 200
    db.session.expire_all()
    stored = db.session.get(Transaction, row.id)
    assert _amounts(stored) == [Decimal("5.00"), Decimal("29.00")]
    assert stored.status.is_settled is True
    # Posted on the day it was given (the step's decision): a card charges it itself.
    assert _days(stored) == [(display_today(), display_today())] * 2


def test_putting_its_date_right_moves_its_posted_day(
    auth_client, seed_user, seed_periods_today, item,
):
    """Its edit form saved with an earlier Bought and Posted as drawn: posted that day too."""
    row = _charged(seed_user, seed_periods_today, item)
    (charge,) = purchases_of(row)
    action = f"/transactions/{row.id}/entries/{charge.ref}"
    listed = _page(auth_client, f"/transactions/{row.id}/entries?editing={charge.ref}")
    drawn = dict(form_fields(listed, action, attribute="hx-patch"))
    assert drawn["settled_on"] == display_today().isoformat()
    yesterday = display_today() - timedelta(days=1)

    saved = auth_client.patch(
        action, data={**drawn, "purchased_on": yesterday.isoformat()},
    )

    assert saved.status_code == 200
    db.session.expire_all()
    assert _days(db.session.get(Transaction, row.id)) == [(yesterday, yesterday)]


def test_an_emptied_list_says_so(auth_client, seed_user, seed_periods_today, item):
    """Its one charge deleted: "No charges recorded"."""
    row = _charged(seed_user, seed_periods_today, item)
    (charge,) = purchases_of(row)

    deleted = auth_client.delete(f"/transactions/{row.id}/entries/{charge.ref}")

    assert deleted.status_code == 200
    assert "No charges recorded" in _page(
        auth_client, f"/transactions/{row.id}/entries",
    )
