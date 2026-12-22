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
* priced **$0.00**, one version (:data:`NO_PRICE`): every redemption row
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

**A redemption is a row of it** (:func:`place_redemption`), and what the row
is was decided at step#1038 (R-BAL207: card accounts are not in production):

* it **OWNS its figure**, with ``is_override`` beside it, which is ruling
  **R-BAL43**'s shape for one occurrence of a many-row definition: each
  redemption is whatever the card paid out that day, and an edit of the item's
  name or category never re-prices it;
* it is **due on the day the card credited it**, since a card's row counts
  from its date (**ruling#2926**);
* the item holds **any number of rows in a paycheck** (the issuer redeemed
  twice inside one in February), so ruling **R-BAL24**'s one row per paycheck
  is the envelope's and is not asked of it; **one row per day is still asked**
  (the occurrence index, ``idx_transactions_template_scenario_occurrence``),
  as a designed refusal before anything is written.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, ORM rows out, no
Flask import, no clock read.  It MUTATES and FLUSHES -- the link's key needs
the definition's id -- and does NOT commit; the caller owns the unit of work.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import template_amount_service
from app.services.account_projection import is_revolving
from app.services.amount_ownership import state_own_amount
from app.services.one_off import another_row_answers, place_row_of
from app.services.pay_calendar import DerivedPeriod

#: What a card's Cash back item is called when it is made.  The owner may
#: rename it; nothing reads the name to find it.  Public with :data:`NO_PRICE`
#: because migration ``d98d419b349b`` makes the item, for a card whose
#: cash back it re-homes, as this module does.
CASH_BACK_ITEM_NAME = "Cash back"

#: The item's one price, which prices no redemption: each row states its own
#: figure (the module docstring says why the series exists at all).
NO_PRICE = Decimal("0.00")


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


def held_cash_back_item(card_id: int) -> "TransactionTemplate | None":
    """Return the Cash back item the card *card_id* holds, or ``None``.

    The READ half of :func:`cash_back_item_for`, which makes nothing: a page
    that names the item it would record a redemption under reads it here, so a
    page load writes nothing.  One indexed read
    (``uq_card_cash_back_items_card_account_id``) and the definition by its
    key.

    Args:
        card_id: The card, owner-checked by the caller.

    Returns:
        The item, or ``None`` before the card's first redemption made one (or
        after its last row went, and the item with it).
    """
    held = (
        db.session.query(CardCashBackItem.transaction_template_id)
        .filter(CardCashBackItem.card_account_id == card_id)
        .scalar()
    )
    return None if held is None else db.session.get(TransactionTemplate, held)


@dataclass(frozen=True)
class RedeemedUnder:
    """What a page says a redemption on a card is recorded under.

    Read, never made (:func:`redeemed_under`), so the page that says it writes
    nothing.

    Attributes:
        item: The item's name: the owner's, once a redemption made it and they
            renamed it, else :data:`CASH_BACK_ITEM_NAME`, the name the first
            redemption gives it.
        category: What its rows are filed under, the item's category's display
            name, or ``None`` while it has none (and before it is made).
    """

    item: str
    category: "str | None"


def under(item: TransactionTemplate) -> RedeemedUnder:
    """Return what a redemption of the Cash back item *item* is recorded under.

    The one reading of an item as a :class:`RedeemedUnder`, for a page that
    reads the card's item (:func:`redeemed_under`) and for a door that has just
    written a row of it (the statement import's receipt, step#1038), so the
    two cannot name it differently.

    Args:
        item: A card's Cash back item.

    Returns:
        Its name, and its category's display name or ``None`` while it has
        none.
    """
    return RedeemedUnder(
        item=item.name,
        category=None if item.category is None else item.category.display_name,
    )


def redeemed_under(card_id: int) -> RedeemedUnder:
    """Return what a redemption on the card *card_id* would be recorded under.

    Args:
        card_id: The card, owner-checked by the caller.

    Returns:
        The :class:`RedeemedUnder`: the held item's name and category, or the
        ones the first redemption makes it with.
    """
    held = held_cash_back_item(card_id)
    if held is None:
        return RedeemedUnder(item=CASH_BACK_ITEM_NAME, category=None)
    return under(held)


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
    held = held_cash_back_item(card.id)
    if held is not None:
        return held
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
    template_amount_service.set_amount(item, NO_PRICE, effective_on=priced_from)
    db.session.add(CardCashBackItem(
        card_account_id=card.id,
        transaction_template_id=item.id,
        user_id=card.user_id,
    ))
    db.session.flush()
    return item


def place_redemption(
    card: Account,
    period: DerivedPeriod,
    *,
    on: date,
    amount: Decimal,
    scenario_id: int,
) -> Transaction:
    """Place a redemption of *amount* on *card*, a row of its Cash back item.

    The one writer of a redemption row (the module docstring says what the row
    is).  It places the row PROJECTED, the way every placed row is born
    (:func:`~app.services.one_off.place_row_of`); a caller recording one the
    card has already credited settles it through the app's own verb.

    **Its refusal fires before anything is written, and the ORDER is why.**
    The item is made, where none is held, BEFORE the same-day question is
    asked, because the question needs the item's id.  That is safe exactly
    because the two cannot both happen: an item made here has no row at all,
    so nothing answers *on* and the refusal cannot fire; and where the
    refusal can fire, the item was already held and
    :func:`cash_back_item_for` wrote nothing.

    Does NOT commit.  FLUSHES, through the producers it calls.

    Args:
        card: The card the redemption is on, owner-checked by the caller.
        period: The paycheck holding *on*, as the owner's calendar derived it.
        on: The day the card credits it: the row's due date and the
            occurrence it answers.
        amount: What the card paid out, positive.  The row owns it.
        scenario_id: The scenario the row is placed in.

    Returns:
        The placed, flushed row.

    Raises:
        ValidationError: When *card* is not a credit card
            (:func:`cash_back_item_for`), or when the item already holds a
            redemption on *on*: one day answers one row of a definition, and
            the occurrence index refuses a second at flush.  Neither writes.
    """
    item = cash_back_item_for(card, priced_from=on)
    if another_row_answers(item.id, scenario_id, on):
        raise ValidationError(
            f"{card.name} already holds a cash back redemption on {on} under "
            f"its {item.name} item, which holds one a day.  If this is that "
            f"redemption, match it to that row; if the card redeemed twice "
            f"that day, state the two together on that row.  Nothing was "
            f"changed."
        )
    row = place_row_of(item, period, scenario_id=scenario_id, due_date=on)
    state_own_amount(row, amount)
    row.is_override = True
    return row


__all__ = [
    "CASH_BACK_ITEM_NAME",
    "NO_PRICE",
    "RedeemedUnder",
    "cash_back_item_for",
    "held_cash_back_item",
    "holds_a_cash_back_item",
    "is_a_cash_back_item",
    "place_redemption",
    "redeemed_under",
    "under",
]
