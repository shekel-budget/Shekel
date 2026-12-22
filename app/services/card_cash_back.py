"""
Shekel Budget App -- A card's one Cash back item, made where a write needs it

step#1038, ruling#5568: "The card owns one 'Cash back' item, and every
redemption is an entry under it".  The item is an INCOME definition on the
card with no repeat (:class:`~app.models.transaction_template
.TransactionTemplate`), and :class:`~app.models.card_cash_back_item
.CardCashBackItem` names it, one per card.  A row of it is a redemption by its
definition's id, never by its name or its category, so the owner may rename
it or file it under a category of their own and every reader still finds it.

**The ONE producer of the item, and only a write door calls it**
(:func:`cash_back_item_for`): it makes the item the first time a redemption
is recorded on the card, so a page load never writes.  What the item is when
it is made:

* named :data:`CASH_BACK_ITEM_NAME`, with **no category**: the app does not
  know which of the owner's categories a redemption belongs under, and saying
  so is what books its counter leg to the per-owner Uncategorized fallback
  until they give it one (ruling **R-FN**'s rule, which
  ``statement_match._uncategorized`` states for the row a bank line requires);
* priced **$0.00**, one version (:data:`_NO_PRICE`): every redemption row
  states its own figure, because a redemption is not a price the item repeats
  (each is whatever the card paid out that day), so the series is there
  only because a definition's price series is never empty (the one-off
  popover restates a row's figure on it, ``one_off.restate_price``) and
  prices no redemption;
* **not an envelope and not a companion's**: no purchase is filed into a
  redemption, and the companion sees what the owner shows them.

**It goes with its last row** (ruling **R-BAL27**: a rule-less definition with
no row defines nothing), and its link with it (``CASCADE``); the next
redemption makes it again.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, ORM rows out, no
Flask import, no clock read.  It MUTATES and FLUSHES -- the link's key needs
the definition's id -- and does NOT commit; the caller owns the unit of work.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction_template import TransactionTemplate
from app.services import template_amount_service
from app.services.account_projection import is_revolving

#: What a card's Cash back item is called when it is made.  The owner may
#: rename it; nothing reads the name to find it.
CASH_BACK_ITEM_NAME = "Cash back"

#: The item's one price, which prices no redemption: each row states its own
#: figure (the module docstring says why the series exists at all).
_NO_PRICE = Decimal("0.00")


def is_a_cash_back_item(template_id: int) -> bool:
    """Return whether a card names *template_id* as its Cash back item.

    The question every door asks that must treat the item as what it is: the
    definition's own edit form (which may not move it off its card, make it an
    expense or give it a repeat) and the grid popover (which offers no *Make
    this repeat* for one of its rows).  One indexed read
    (``uq_card_cash_back_items_transaction_template_id``).

    Args:
        template_id: A transaction definition's id, owner-checked by the
            caller.

    Returns:
        Whether a card's Cash back item is that definition.
    """
    return db.session.query(
        db.session.query(CardCashBackItem.id)
        .filter(CardCashBackItem.transaction_template_id == template_id)
        .exists()
    ).scalar()


def holds_a_cash_back_item(account_id: int) -> bool:
    """Return whether the account *account_id* holds a Cash back item.

    Asked by the account re-type door, which refuses to make such an account
    anything but a credit card (the rule
    :mod:`app.card_only_infrastructure` backstops).  One indexed read
    (``uq_card_cash_back_items_card_account_id``).

    Args:
        account_id: The account, owner-checked by the caller.

    Returns:
        Whether a Cash back item names it.
    """
    return db.session.query(
        db.session.query(CardCashBackItem.id)
        .filter(CardCashBackItem.card_account_id == account_id)
        .exists()
    ).scalar()


def cash_back_item_for(card: Account, *, priced_from: date) -> TransactionTemplate:
    """Return *card*'s Cash back item, making it the first time a write needs it.

    Write doors only: a page that reads redemptions reads the link and never
    calls this, so a page load writes nothing.

    **Two requests making a card's first item at once**: the second flush
    meets ``uq_card_cash_back_items_card_account_id`` and its request fails
    whole, writing nothing; its retry finds the first one's item.  No money
    is recorded twice or lost, so no lock is taken for it.

    Does NOT commit.  FLUSHES when it makes the item, so the caller reads a
    definition with an id.

    Args:
        card: The account the redemption is on, owner-checked by the caller.
        priced_from: The day the item's one $0.00 version is dated, when it is
            made: the day of the redemption the caller is recording.  The
            series is flat before its earliest version
            (``template_amount_service``), so the day decides no figure.

    Returns:
        The card's Cash back item.

    Raises:
        ValidationError: When *card* is not a credit card, before anything is
            written: only a card holds cash back, the rule the database also
            refuses at commit (:mod:`app.card_only_infrastructure`).
    """
    if not is_revolving(card):
        raise ValidationError(
            f"Only a credit card holds cash back, and {card.name} is not one. "
            f"Nothing was changed."
        )
    held = (
        db.session.query(CardCashBackItem.transaction_template_id)
        .filter(CardCashBackItem.card_account_id == card.id)
        .scalar()
    )
    if held is not None:
        return db.session.get(TransactionTemplate, held)
    item = TransactionTemplate(
        user_id=card.user_id,
        account_id=card.id,
        category_id=None,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        name=CASH_BACK_ITEM_NAME,
        is_envelope=False,
        companion_visible=False,
    )
    db.session.add(item)
    db.session.flush()
    template_amount_service.set_amount(item, _NO_PRICE, effective_on=priced_from)
    db.session.add(CardCashBackItem(
        card_account_id=card.id,
        transaction_template_id=item.id,
        user_id=card.user_id,
    ))
    db.session.flush()
    return item


__all__ = [
    "CASH_BACK_ITEM_NAME",
    "cash_back_item_for",
    "holds_a_cash_back_item",
    "is_a_cash_back_item",
]
