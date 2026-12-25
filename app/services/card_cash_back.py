"""
Shekel Budget App -- A card's one Cash back item, and the redemptions under it

step#1038, ruling#5568: "The card owns one 'Cash back' item, and every
redemption is an entry under it".  ruling#5812 says what kind of item: "the
Cash back item becomes a spending item whose entries are money back; every
imported, hand-entered or automatic redemption stays under it; all cash back
counts under one category he picks for the item, Uncategorized until he does."

So the item is an EXPENSE ENVELOPE on the card with no repeat
(:class:`~app.models.transaction_template.TransactionTemplate`), and
:class:`~app.models.card_cash_back_item.CardCashBackItem` names it, one per
card.  A redemption is a purchase below zero under one of its rows, exactly
as a refund is (ruling **bank_import:R-II**): it lowers what the card owes and
the spending the item's category counts, and it is income nowhere.  It is a
redemption by the item's id, never by a name, a type or a category, so the
owner may rename the item or file it under a category of their own and every
reader still finds it.

**The ONE producer of the item, and only a write door calls it**
(:func:`cash_back_item_for`): it makes the item the first time a redemption
is recorded on the card, so a page load never writes.  What the item is when
it is made:

* named :data:`CASH_BACK_ITEM_NAME`, with **no category**: the app does not
  know which of the owner's categories a redemption belongs under, and saying
  so is what books it to the per-owner Uncategorized fallback until they give
  it one (ruling **R-FN**'s rule, which ``statement_match._uncategorized``
  states for the row a bank line requires);
* budgeting **$0.00**, its first and only price (:data:`NO_PRICE`), which
  like every first price has no date (step#5313): nobody plans to be
  paid back, so its rows cost what their redemptions come to and hold
  nothing in reserve;
* **an envelope, and not a companion's**: its entries are its redemptions,
  and the companion sees what the owner shows them.

**It goes with its last row** (ruling **R-BAL27**: a rule-less definition with
no row defines nothing), and its link with it (``CASCADE``); the next
redemption makes it again.

**A redemption is an ENTRY under the item's row for its paycheck**
(:func:`place_redemption`), decided at step#1038 (R-BAL207: card accounts are
not in production):

* the item holds **one row a paycheck**, as every rule-less envelope does
  (ruling **R-BAL24**), and the row holds however many redemptions the card
  made in it, two on one day included;
* **the row is closed from birth**, recording what its entries come to.  An
  envelope still Projected holds back what is left of its budget, and money
  coming back raises what is left: $25.00 redeemed under a $0.00 row would
  hold $25.00 back again and the card would owe no less.  So the row's status
  is not the owner's to set back (``transaction_service``), and nothing it
  holds needs it to be;
* **cash back the card TOOK BACK is the same entry above zero** (task#5679):
  it undoes a redemption, so the card owes that much more, the item's
  category counts that much back and the cash back holds it again.  Only the
  statement import records one;
* **the entry carries the bank's day once a statement shows it.**  A
  redemption the statement brought in is born with it; one recorded by hand
  has none, so it is money in flight, which a card counts from the day it was
  made (ruling#2926), and the import offers it as the statement line's match.

**A redemption by hand is the card page's Redeem door's**
(:func:`redeem_by_hand`, task#5577): the same entry, dated the day the owner
redeemed it.

**One form records one redemption however often it is sent** (task#6169): the
form carries a one-time key, the entry keeps it, and a press whose key is
already on an entry records nothing more.  Two of one amount on one day are two
forms, so both are recorded.

**It is never refused for being more than the cash back covers**
(task#6168): the card company is the authority on what it paid out, and the
walk of the card's cash back (:func:`app.services.balance_at.card_rewards`)
knows only what this app has been told.  Nor could a door hold the two to each
other: a purchase deleted, an opening restated or a statement imported each
moves the cash back under a redemption already recorded.  So whichever door
wrote it, the walk says where it runs short (:func:`short_in_words`): on the
card's page for as long as it does, and in the answer to the press.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, ORM rows out, no
Flask import.  It reads the owner's today
(:func:`~app.utils.dates.display_today`), the clock the purchase door judges an
entry's date by.  It MUTATES and FLUSHES -- the link's key needs the
definition's id -- and does NOT commit; the caller owns the unit of work.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

import logging

from app import ref_cache
from app.enums import (
    LeftoverAnswerEnum,
    MovementFigureSourceEnum,
    SettledDayBasisEnum,
    TxnTypeEnum,
)
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_item import CardCashBackItem
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transaction_template import TransactionTemplate
from app.services import entry_service, template_amount_service, transaction_service
from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext, CardRewards, card_rewards
from app.services.card_statement_payment import DAY_IN_WORDS
from app.services.cash_ledger import movement_figure_for
from app.services.one_off import place_row_of
from app.services.pay_calendar import DerivedPeriod, no_period_refusal
from app.services.settle_day import SettleDay
from app.services.stated_figure import StatedFigure
from app.utils.books_boundary import books_hold
from app.utils.dates import display_today
from app.utils.log_events import BUSINESS, EVT_CASH_BACK_REDEEMED, log_event
from app.utils.money import ZERO

_logger = logging.getLogger(__name__)

#: What a card's Cash back item is called when it is made.  The owner may
#: rename it; nothing reads the name to find it.  Public with :data:`NO_PRICE`
#: because migration ``d98d419b349b`` makes the item, for a card whose
#: cash back it re-homes, as this module does.
CASH_BACK_ITEM_NAME = "Cash back"

#: What a row of the item budgets: nothing, so it costs what its redemptions
#: come to.  The item's one price.
NO_PRICE = Decimal("0.00")

#: What an entry the owner records on the card's page is called in the item's
#: list, where one the statement brought in carries the bank's own words.
REDEEMED_BY_HAND = "Redeemed by hand"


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
        item_id: The item's definition id, which is what tells one of its
            entries from any other row, or ``None`` before it is made.
    """

    item: str
    category: "str | None"
    item_id: "int | None"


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
        return RedeemedUnder(
            item=CASH_BACK_ITEM_NAME, category=None, item_id=None,
        )
    return RedeemedUnder(
        item=held.name,
        category=None if held.category is None else held.category.display_name,
        item_id=held.id,
    )


def cash_back_item_for(card: Account) -> TransactionTemplate:
    """Return *card*'s Cash back item, making it the first time a write needs it.

    Write doors only: a page that reads redemptions reads the link and never
    calls this, so a page load writes nothing.

    **Two requests at once make one item**: every write a signed-in request
    makes waits for its owner's write lock before it reads any of their data
    (:mod:`app.db_transaction`), so the second, a press of Redeem or an
    import alike, finds the item the first committed and records under it.
    ``uq_card_cash_back_items_card_account_id`` is the backstop for a writer
    that takes no lock.

    Does NOT commit.  FLUSHES when it makes the item, so the caller reads a
    definition with an id.

    Args:
        card: The account the redemption is on, owner-checked by the caller.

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
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        name=CASH_BACK_ITEM_NAME,
        # What every envelope but two starts as (ruling#6448).
        leftover_answer_id=ref_cache.leftover_answer_id(
            LeftoverAnswerEnum.CARRIES_OVER,
        ),
        companion_visible=False,
    )
    db.session.add(item)
    db.session.flush()
    template_amount_service.open_series(item, NO_PRICE)
    db.session.add(CardCashBackItem(
        card_account_id=card.id,
        transaction_template_id=item.id,
        user_id=card.user_id,
    ))
    db.session.flush()
    return item


@dataclass(frozen=True)
class Redemption:
    """One redemption of a card's cash back, as the door recording it states it.

    Or one the card took back (task#5679), which is the same facts with
    :attr:`paid_out` below zero.

    Attributes:
        on: The day it was made, which the card counts it from: the day the
            statement line posted, or the day the owner says they redeemed it.
        paid_out: What the card paid out, positive, or below zero for what it
            took back, and who wrote the figure: ``observed`` off a statement
            line, ``typed`` by the owner.
        description: What its entry is called in the item's list.
        posted: The day a bank statement showed it, or ``None`` until one has.
    """

    on: date
    paid_out: StatedFigure
    description: str
    posted: "SettleDay | None" = None


@dataclass(frozen=True)
class PlacedRedemption:
    """What :func:`place_redemption` wrote.

    Attributes:
        entry: The redemption: a purchase below zero on the card, or above
            zero for one it took back.
        row: The item's row it is under, for the paycheck holding its day.
        row_placed: Whether this redemption placed that row, being the
            paycheck's first, so an undo of the act that wrote it can take
            the emptied row back too.
    """

    entry: TransactionEntry
    row: Transaction
    row_placed: bool


def place_redemption(
    card: Account,
    period: DerivedPeriod,
    redemption: Redemption,
    *,
    scenario_id: int,
    form_key: "UUID | None" = None,
) -> PlacedRedemption:
    """Record *redemption* on *card*: an entry under its Cash back item.

    The one writer of a redemption (the module docstring says what it is),
    for the statement import and the Redeem door alike.  The item's row for
    *period* takes it, placed and closed here where the paycheck holds none
    yet: closed on the day the statement showed the redemption, or on the day
    the owner gave for one no statement has.  A row already there keeps its
    own close day, as every envelope a later purchase joins does.

    The entry goes through the purchase door
    (``entry_service.create_entry``), the refund's own: its refusals are the
    ones every purchase answers.

    Does NOT commit.  FLUSHES, through the producers it calls.

    Args:
        card: The card the redemption is on, owner-checked by the caller.
        period: The paycheck holding its day, as the owner's calendar derived
            it.
        redemption: What was redeemed, and when.
        scenario_id: The scenario the item's row is in.
        form_key: The one-time key of the form that records it, or ``None``
            for one no form does: a statement line's.

    Returns:
        The :class:`PlacedRedemption`.

    Raises:
        ValidationError: When *card* is not a credit card
            (:func:`cash_back_item_for`), before anything is written; or when
            the redemption is dated after today, which both callers refuse
            first.
    """
    item = cash_back_item_for(card)
    row = _row_in(item, period, scenario_id)
    row_placed = row is None
    if row_placed:
        row = place_row_of(item, period, scenario_id=scenario_id)
    entry = entry_service.create_entry(
        transaction_id=row.id,
        user_id=card.user_id,
        details=entry_service.EntryDetails(
            # Money INTO the card, stored in its row's own direction: below
            # zero under an expense, by the sign rule a refund is stored by,
            # and above zero for what the card took back.
            figure=StatedFigure(
                amount=movement_figure_for(row, redemption.paid_out.amount),
                source=redemption.paid_out.source,
            ),
            description=redemption.description,
            purchased_on=redemption.on,
            settle_day=redemption.posted,
        ),
        form_key=form_key,
    )
    if row_placed:
        transaction_service.settle_from_entries(
            row,
            settle_day=redemption.posted or SettleDay(
                day=redemption.on, basis=SettledDayBasisEnum.ENTERED,
            ),
        )
        # The close's own revision, which an undo of this act compares the
        # row against, reaches the instance only at a flush.
        db.session.flush()
    return PlacedRedemption(entry=entry, row=row, row_placed=row_placed)


def _row_in(
    item: TransactionTemplate, period: DerivedPeriod, scenario_id: int,
) -> "Transaction | None":
    """Return the item's live row in *period*, or ``None`` before its first redemption there.

    Args:
        item: The card's Cash back item.
        period: The paycheck.
        scenario_id: The scenario.

    Returns:
        The row: a paycheck holds one (ruling **R-BAL24**).
    """
    return (
        db.session.query(Transaction)
        .filter(
            Transaction.template_id == item.id,
            Transaction.scenario_id == scenario_id,
            Transaction.pay_period_id == period.period_id,
            Transaction.is_deleted.is_(False),
        )
        .one_or_none()
    )


@dataclass(frozen=True)
class RedeemedByHand:
    """What a press of Redeem comes to: the redemption its form records.

    Attributes:
        entry: The redemption: the entry this press wrote, or the one an
            earlier press of the same form did.
        already_recorded: Whether an earlier press of the form wrote it, so
            this one wrote nothing.
    """

    entry: TransactionEntry
    already_recorded: bool


def _recorded_from(owner_id: int, form_key: UUID) -> "TransactionEntry | None":
    """Return the entry the form keyed *form_key* recorded, or ``None`` before it has.

    One indexed read (``uq_transaction_entries_owner_form_key``).  Asked after
    the request's owner lock (:mod:`app.db_transaction`), so of two presses at
    once the second reads the entry the first committed.

    Args:
        owner_id: The owner whose forms are asked about.
        form_key: The form's key.

    Returns:
        The entry, at most one.
    """
    return (
        db.session.query(TransactionEntry)
        .filter(
            TransactionEntry.owner_id == owner_id,
            TransactionEntry.form_key == form_key,
        )
        .one_or_none()
    )


def redeem_by_hand(
    card: Account, ctx: BalanceContext, *,
    on: date, amount: Decimal, form_key: UUID,
) -> RedeemedByHand:
    """Record that the owner redeemed *amount* of *card*'s cash back on *on*.

    The card page's Redeem door (step#1038, task#5577, ruling#5568: "a Redeem
    button adds one by hand").  The owner redeems on the card company's site
    and says so here: an entry under the card's Cash back item
    (:func:`place_redemption`), a credit on the card that lowers what it owes
    from that day, so its payment from checking drops by it.  No bank day is
    on it until the statement's cash-back line is matched to it: the import
    offers it as the line's match rather than recording a second (the
    double-count guard of ``statement_match._already_held`` and its pairing
    window).  The same with or without an automatic threshold in force (the
    owner's note on ruling#5569): the automatic redemptions are worked out
    over it.

    **A form already recorded records nothing more** (task#6169), whatever it
    now says: asked first, so it is answered with what stands and never with a
    refusal, which would read as though nothing had been recorded.

    **Every refusal fires before anything is written, each in a sentence the
    owner can act on**, in this order:

    * an amount at or below $0.00;
    * a day after the owner's today: a redemption is recorded, like every
      entry, once it has happened (ruling **R-M**), and what the card will
      redeem by itself is worked out, never typed (ruling#5569);
    * a day no saved pay period covers, which no budget can hold;
    * a day on or before the books' opening, whose cash back the opening
      figure already holds (``books_hold``, the walk's own test).

    One the cash back does not cover is recorded, and the door says so
    (:func:`short_after_the_press`; the module docstring says why).

    Does NOT commit: the door owns the unit of work.  FLUSHES, through
    :func:`place_redemption`.

    Args:
        card: The card, owner-checked and holding terms (the door's gate).
        ctx: The door's read pass for the card's owner: its calendar places
            the redemption and its baseline scenario holds it.
        on: The day the owner redeemed it.
        amount: What it redeems, as the owner typed it.
        form_key: The one-time key the form was drawn with.

    Returns:
        The :class:`RedeemedByHand`: the entry written, flushed, or the one
        this form had already recorded.

    Raises:
        ValidationError: On any refusal above, and for an account that holds
            no cash back (no card, or a card with no terms), which the door's
            gate answers first.  Nothing is written.
    """
    recorded = _recorded_from(card.user_id, form_key)
    if recorded is not None:
        return RedeemedByHand(entry=recorded, already_recorded=True)
    if amount <= ZERO:
        raise ValidationError(
            f"A redemption is cash back the card pays out, so its amount must "
            f"be more than $0.00, and {amount} is not.  Nothing was changed."
        )
    today = display_today()
    if on > today:
        raise ValidationError(
            f"{on.strftime(DAY_IN_WORDS)} has not come yet, and a redemption "
            f"is recorded once you have made it.  Record it here that day, or "
            f"date it {today.strftime(DAY_IN_WORDS)} or before.  Nothing was "
            f"changed."
        )
    period = ctx.calendar().period_containing(on)
    if period is None:
        raise ValidationError(
            f"{no_period_refusal(on, 'this redemption')}  Nothing was changed."
        )
    rewards = card_rewards(card, ctx)
    if rewards is None:
        raise ValidationError(
            f"{card.name} has no card terms, so it earns no cash back to "
            f"redeem.  State its terms on its page first.  Nothing was changed."
        )
    _reject_before_the_books(card, rewards.opened_on, on)
    placed = place_redemption(
        card, period,
        Redemption(
            on=on,
            paid_out=StatedFigure(
                amount=amount, source=MovementFigureSourceEnum.TYPED,
            ),
            description=REDEEMED_BY_HAND,
        ),
        scenario_id=ctx.scenario_id,
        form_key=form_key,
    )
    log_event(
        _logger, logging.INFO, EVT_CASH_BACK_REDEEMED, BUSINESS,
        "A redemption of a card's cash back was recorded by hand.",
        user_id=card.user_id,
        account_id=card.id,
        transaction_id=placed.row.id,
        entry_id=placed.entry.id,
        amount=str(amount),
        redeemed_on=on.isoformat(),
        pay_period_id=period.period_id,
    )
    return RedeemedByHand(entry=placed.entry, already_recorded=False)


def _reject_before_the_books(card: Account, opened_on: date, on: date) -> None:
    """Refuse a redemption on a day the books' opening already holds.

    Args:
        card: The card, for its name.
        opened_on: The day its books open.
        on: The day the redemption was made.

    Raises:
        ValidationError: When *on* is on or before *opened_on*
            (:func:`~app.utils.books_boundary.books_hold`).
    """
    if books_hold(opened_on, on):
        return
    opened = opened_on.strftime(DAY_IN_WORDS)
    raise ValidationError(
        f"{card.name}'s books open on {opened}, and the cash back it held "
        f"that day already counts every redemption made by then.  Date "
        f"this redemption after {opened}.  Nothing was changed."
    )


def short_in_words(card: Account, rewards: CardRewards) -> "str | None":
    """Say where *card*'s recorded redemptions leave its cash back short, or ``None``.

    The one sentence for it (task#6168), which the Cash back card draws above
    what can cause it, and which each door that writes a redemption by hand
    answers with (:func:`short_after_the_press`).

    Args:
        card: The card, for its name.
        rewards: Its cash back, whose
            :attr:`~app.services.balance_at.CardRewards.short` this words.

    Returns:
        The sentence, naming the day and how far below zero it ends, or
        ``None`` while every redemption is covered.
    """
    short = rewards.short
    if short is None:
        return None
    return (
        f"{card.name}'s cash back ends {short.on.strftime(DAY_IN_WORDS)} "
        f"${-short.closes_at:,.2f} below zero, as this app works it out."
    )


def short_after_the_press(card: Account, ctx: BalanceContext) -> "str | None":
    """Answer a redemption recorded, edited or deleted by hand, where one is left short.

    task#6168: Redeem and the edit of a redemption take what the owner says the
    card paid out, and say so where this app's figure does not cover it.  So a
    mistyped amount, or one redemption recorded from two forms, shows here only
    where it comes to more than the cash back covers.

    Args:
        card: The card, owner-checked by the caller.
        ctx: A read pass built AFTER the write, for the card's owner.

    Returns:
        :func:`short_in_words`' sentence and where its causes are listed, or
        ``None`` while every redemption is covered, and for an account that
        works out no cash back.
    """
    rewards = card_rewards(card, ctx)
    said = None if rewards is None else short_in_words(card, rewards)
    if said is None:
        return None
    return (
        f"{said}  The Cash back card on {card.name}'s page lists what can "
        f"cause that."
    )


__all__ = [
    "CASH_BACK_ITEM_NAME",
    "NO_PRICE",
    "REDEEMED_BY_HAND",
    "PlacedRedemption",
    "RedeemedByHand",
    "RedeemedUnder",
    "Redemption",
    "cash_back_item_for",
    "held_cash_back_item",
    "holds_a_cash_back_item",
    "place_redemption",
    "redeem_by_hand",
    "redeemed_under",
    "short_after_the_press",
    "short_in_words",
]
