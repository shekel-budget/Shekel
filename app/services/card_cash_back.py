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
* budgeting **$0.00**, one version (:data:`NO_PRICE`): nobody plans to be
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
redeemed it, refused where the walk of the card's cash back
(:func:`app.services.balance_at.card_rewards`) says the cash back does not
cover it.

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

import logging

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, TxnTypeEnum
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
    """

    item: str
    category: "str | None"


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
    return RedeemedUnder(
        item=held.name,
        category=None if held.category is None else held.category.display_name,
    )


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
            made: the first day of the paycheck its first row is in.  The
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
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        name=CASH_BACK_ITEM_NAME,
        is_envelope=True,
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

    Returns:
        The :class:`PlacedRedemption`.

    Raises:
        ValidationError: When *card* is not a credit card
            (:func:`cash_back_item_for`), before anything is written; or when
            the redemption is dated after today, which both callers refuse
            first.
    """
    item = cash_back_item_for(card, priced_from=period.start_date)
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


def redeem_by_hand(
    card: Account, ctx: BalanceContext, *, on: date, amount: Decimal,
) -> TransactionEntry:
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

    **Every refusal fires before anything is written, each in a sentence the
    owner can act on**, in this order:

    * an amount at or below $0.00 (asked first, before any read);
    * a day after the owner's today: a redemption is recorded, like every
      entry, once it has happened (ruling **R-M**), and what the card will
      redeem by itself is worked out, never typed (ruling#5569);
    * a day no saved pay period covers, which no budget can hold;
    * a day on or before the books' opening, whose cash back the opening
      figure already holds (``books_hold``, the walk's own test);
    * a redemption the cash back does not cover: with it counted among the
      recorded ones (:meth:`~app.services.balance_at.CardRewards.short_after`),
      the cash back would end its day below zero, or the day of a redemption
      after it, which it would then leave too little for.  So redeeming more than
      the recorded ones leave is refused, and so is recording by hand, dated
      before it, a redemption the statement has already brought in.  One the card
      made by itself that no record shows is not taken off first, since it may be
      the one being recorded (task#6167), and the sentence says so.

    Does NOT commit: the door owns the unit of work.  FLUSHES, through
    :func:`place_redemption`.

    Args:
        card: The card, owner-checked and holding terms (the door's gate).
        ctx: The door's read pass for the card's owner: its calendar places
            the redemption and its baseline scenario holds it.
        on: The day the owner redeemed it.
        amount: What it redeems, as the owner typed it.

    Returns:
        The redemption: the entry written, flushed.

    Raises:
        ValidationError: On any refusal above, and for an account that holds
            no cash back (no card, or a card with no terms), which the door's
            gate answers first.  Nothing is written.
    """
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
    _reject_uncovered(card, rewards, on, amount)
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
    return placed.entry


def _reject_uncovered(
    card: Account, rewards: CardRewards, on: date, amount: Decimal,
) -> None:
    """Refuse a redemption the books cannot hold, or the cash back cannot cover.

    :func:`redeem_by_hand`'s two refusals the walk answers, in one read of it.

    Args:
        card: The card, for its name.
        rewards: Its cash back on the door's pass.
        on: The day the redemption was made.
        amount: What it redeems, above zero.

    Raises:
        ValidationError: When *on* is on or before the books' opening, or the
            cash back would end *on*, or a later redemption's day, below zero.
    """
    opened = rewards.opened_on.strftime(DAY_IN_WORDS)
    if not books_hold(rewards.opened_on, on):
        raise ValidationError(
            f"{card.name}'s books open on {opened}, and the cash back it held "
            f"that day already counts every redemption made by then.  Date "
            f"this redemption after {opened}.  Nothing was changed."
        )
    short = rewards.short_after(on, amount)
    if short is None:
        return
    redeeming = (
        f"Redeeming ${amount:,.2f} on {on.strftime(DAY_IN_WORDS)}"
    )
    if short.on == on:
        # The redemptions the card made by itself that no record shows are not
        # asked: the owner may be recording one of them.  So where there is one
        # the figure is above the page's, and the sentence says why.
        counted = (
            "purchases and the redemptions recorded here"
            if any(each.on <= on for each in rewards.automatic)
            else "purchases and redemptions"
        )
        refusal = (
            f"{redeeming} is ${-short.closes_at:,.2f} more cash back than "
            f"{card.name} holds at the end of that day, as this app works it "
            f"out from the card's {counted}."
        )
    else:
        refusal = (
            f"{redeeming} would leave {card.name}'s cash back "
            f"${-short.closes_at:,.2f} short of the redemption already there "
            f"on {short.on.strftime(DAY_IN_WORDS)}.  If that is this "
            f"redemption, it is recorded already."
        )
    unstated = (
        "" if rewards.opening is not None else
        f"  The cash back it held when its books opened on {opened} is not "
        f"stated, so this counts from $0.00: state it on the account's edit "
        f"page."
    )
    raise ValidationError(f"{refusal}{unstated}  Nothing was changed.")


__all__ = [
    "CASH_BACK_ITEM_NAME",
    "NO_PRICE",
    "REDEEMED_BY_HAND",
    "PlacedRedemption",
    "RedeemedUnder",
    "Redemption",
    "cash_back_item_for",
    "held_cash_back_item",
    "holds_a_cash_back_item",
    "place_redemption",
    "redeem_by_hand",
    "redeemed_under",
]
