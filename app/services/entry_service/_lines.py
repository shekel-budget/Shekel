"""An envelope's purchase list: one whole line per purchase, and what stands around them.

The envelope's window (``item_window/_purchases.html``) and a phone's card
(``grid/_transaction_entries.html``) each draw it from ONE value, a :class:`PurchaseList`
(step#6232).  It was handed the table's rows and six maps keyed by purchase until then, and
each page that draws it named every one of them; the phone card once forgot the map of
posted purchases, and Jinja read the missing name as "no": every posted purchase said
"Still outstanding" while the forecast had let its budget go (9 of 9 of them, 2026-08-13).
A page holds the whole list or none of it now, so there is nothing to forget.

A line is built from the :class:`~app.services.money_moved.Share` the reader returns, so
the page reads no table.  The two figures differ in sign: a share's is what it moved the
account by, and a line's is in the plan's own direction, ``$40.00`` for a ``$40.00``
purchase and ``-$40.00`` for its refund, as the owner typed it.

No Flask import and no write.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_item import CardItemWords
from app.services.money_moved import NamedMatch, Share, movement_figure_for
from app.services.movement_account import (
    OwnerAccounts,
    PurchaseChoices,
    purchase_card,
    purchase_choices,
)
from app.services.pay_calendar import DerivedPeriod, FiledRow, PayCalendar
from app.services.plan_parts import PartKey, PlanPart
from app.services.planned_and_spent import PlannedAndSpent

from ._controls import PurchaseControls, purchase_controls
from ._sums import pct_complete


@dataclass(frozen=True)
class PurchaseLine:  # pylint: disable=too-many-instance-attributes
    """One purchase as its list draws it and its edit form posts it back.

    Attributes:
        id: What its edit and delete doors name it by.
        version: How many times it has been saved, posted back so that a change made
            meanwhile in another tab is refused and not written over.
        name: What the owner called it.
        amount: The figure in the plan's direction, below zero for a refund.
        bought_on: The day it was made.
        posted_on: The day the bank took the money, or ``None`` until it is recorded: the
            fact the forecast lets its budget go on (ruling **R-FM**), so the list's mark
            and the balance cannot disagree.
        account_id: The account it was paid from.
        account_name: What the owner calls that account.
        account_is_card: Whether that account is a credit card, which decides what the
            posted mark SAYS (ruling#5060): until it posts, a purchase on a card counts on
            top of the balance typed for the card, and holds no budget back.
        on_a_card: Whether it is on a card OTHER than its row's account
            (:func:`~app.services.movement_account.purchase_card`), which the card mark
            and the edit form's CC tick are drawn by.  Not ``account_is_card``, which is
            ``True`` for a purchase under a bill that itself lives on the card.
        out_of_period: Whether it was made outside the paycheck its row was planned for.
            Informational, and asked of the day it was BOUGHT: which paycheck it was
            budgeted to is not a question about when the bank took the money.
        match: The match it is in, or ``None`` for one no bank line is matched to.  Its
            amount, its posting day, its card and its being there at all are that line's
            until the match is undone (**ruling#563**).

    Pylint: ``too-many-instance-attributes`` (12/7) -- one row of one list, read flat by
    the one template that draws it; each is a mark or a field of that row, and any split
    would put a second name between the page and the fact.
    """

    id: int
    version: int
    name: str
    amount: Decimal
    bought_on: date
    posted_on: date | None
    account_id: int
    account_name: str
    account_is_card: bool
    on_a_card: bool
    out_of_period: bool
    match: NamedMatch | None


@dataclass(frozen=True)
class PayChoice:
    """One account a purchase form's "Paid with" offers.

    Attributes:
        account_id: The account a purchase paid with it is filed on.
        words: What the choice is called.
        is_card: Whether it is a credit card.
    """

    account_id: int
    words: str
    is_card: bool


@dataclass(frozen=True)
class PurchaseList:
    """Everything a page draws one envelope's purchases from.

    Attributes:
        lines: The purchases, by the day each was made and then the order recorded.
        money: What was planned and everything recorded under it in this paycheck, a payment
            as well as a purchase (**ruling#6878**).
        accounts: The accounts that hold cash a NEW purchase may be paid from, the row's
            own first (:func:`~app.services.movement_account.purchase_choices`).
        tick_cards: The cards a purchase could be on instead: two or more draw
            a "Which card" pick (ruling#2888).  A row of a card's own item
            (*card_item*) offers none whatever cards the owner has: its entries are money
            that card itself moved, so no other card can have charged them.
        owner_viewing: Whether whoever is looking owns the row, so its controls may name
            the owner's bank lines (rulings **R-CC130**, **R-CC132**).
        closed: Why the row takes no purchase added by hand, in the add door's own words,
            or ``None`` where it takes one (**ruling#4901**).
        card_item: The words of the card's own item the row is of, its Cash back, Interest
            or Fees, or ``None`` for any other row.  An item budgets nothing, so no
            Remaining is drawn (step#1038, step#1247).
    """

    lines: list[PurchaseLine]
    money: PlannedAndSpent
    accounts: tuple[Account, ...]
    tick_cards: tuple[Account, ...]
    owner_viewing: bool
    closed: str | None
    card_item: CardItemWords | None

    @property
    def remaining(self) -> Decimal:
        """What is left of the plan, below zero where more was spent than planned."""
        return -self.money.variance

    @property
    def used_pct(self) -> Decimal:
        """How much of the plan is used, from 0 to 100, for the bar under its figure."""
        return pct_complete(self.money.used, self.money.planned)

    @property
    def paid_with(self) -> tuple[PayChoice, ...]:
        """What a form asks of a new purchase at once: the row's own account, then each card.

        Empty where there is no card it could be on, and so nothing to ask (ruling
        **R-CC34**).  The one card is called "Credit card"; where there are more, or the row
        itself lives on a card, each is called by its name.
        """
        if not self.tick_cards:
            return ()
        own = self._own_choice()
        only = len(self.tick_cards) == 1 and not own.is_card
        return (own, *(
            PayChoice(card.id, "Credit card" if only else card.name, True)
            for card in self.tick_cards
        ))

    @property
    def paid_with_another(self) -> tuple[PayChoice, ...]:
        """The accounts behind "another account" (ruling#7345), A to Z; none for a companion.

        The row's own leads them where :attr:`paid_with` is empty, so that the account a
        purchase goes on when nothing is picked is there to be seen.
        """
        if not self.owner_viewing or len(self.accounts) == 1:
            return ()
        others = tuple(
            PayChoice(account.id, account.name, False)
            for account in sorted(self.accounts[1:], key=lambda account: account.name)
        )
        return others if self.tick_cards else (self._own_choice(), *others)

    def _own_choice(self) -> PayChoice:
        """Return the row's own account as a choice: what a form begins with."""
        own = self.accounts[0]
        return PayChoice(own.id, own.name, is_revolving(own))


def build_entry_lists_dict(
    parts: Iterable[PlanPart],
    money: dict[int | tuple[int, int], PlannedAndSpent],
    calendar: PayCalendar,
    owner: OwnerAccounts,
    viewer_id: int,
) -> dict[PartKey, PurchaseList]:
    """Return the :class:`PurchaseList` of every envelope a screen draws, by its part.

    Drawn with the page rather than fetched by each card: some 10 envelopes over 6
    paychecks was about 60 requests at once, over the entries endpoint's limit of 30 a
    minute, and the cards past it kept their spinner.

    **Rows that take no purchase are left out before any question is asked** (finding#2050),
    so a caller hands over everything it draws, transfer sides included.  Which match each
    purchase is in is one read for the whole screen
    (:func:`~app.services.entry_service._controls.purchase_controls`), never one an
    envelope.

    Args:
        parts: What a screen draws; an envelope's definition loaded or loadable.
        money: ``{row id: its figures}`` covering every envelope, from the caller's
            one :func:`~app.services.cash_ledger.money_by_key` call.
        calendar: The rows' owner's pay calendar.
        owner: The rows' OWNER's accounts, never a companion's own (ruling **R-CC11**).
        viewer_id: The SESSION's user, so only the owner's lists name bank lines.

    Returns:
        One list per envelope and paycheck; empty when there is none.

    Raises:
        KeyError: An envelope *money* does not cover: the caller built the map from other
            rows than it draws, and leaving the figure out would hide it.
    """
    envelopes = [part for part in parts if part.item.tracks_purchases]
    controls = purchase_controls([part.item for part in envelopes], viewer_id)
    return {
        part.key: entry_list_view(
            part,
            money[part.item.id],
            calendar,
            purchase_choices(part.item, owner),
            controls[part.item.id],
        )
        for part in envelopes
    }


def entry_list_view(
    part: PlanPart,
    money: PlannedAndSpent,
    calendar: PayCalendar,
    choices: PurchaseChoices,
    controls: PurchaseControls,
) -> PurchaseList:
    """Return one envelope's :class:`PurchaseList`: the one place a list is made.

    **The list is the part's**: what was bought that counts in its paycheck (step#6533).
    **The mark over a purchase made outside its paycheck is the envelope's**, asked of the
    one it was PLANNED for: moving the envelope or the purchase to another changes no day.

    Args:
        part: What the row has in the paycheck the list is opened in.
        money: What the row was to cost and what was used of it.
        calendar: The row's owner's pay calendar.
        choices: What the forms offer a purchase under this row, and the accounts its
            purchases were paid from.
        controls: What the list's controls may do and say, and to whom, read for the rows
            these purchases are under.

    Returns:
        The list.
    """
    planned_for = calendar.require_period(FiledRow.for_row(part.item))
    return PurchaseList(
        lines=[
            _line(
                share, choices.by_id[share.side.account_id], planned_for,
                controls.matches.get(share.side.id),
            )
            for share in part.purchases
        ],
        money=part.against(money),
        accounts=choices.accounts,
        tick_cards=choices.cards if controls.card_item is None else (),
        owner_viewing=controls.owner_viewing,
        closed=controls.closed,
        card_item=controls.card_item,
    )


def _line(
    share: Share, account: Account, planned_for: DerivedPeriod, match: NamedMatch | None,
) -> PurchaseLine:
    """Return one purchase as the line its list draws.

    Args:
        share: The purchase.
        account: The account it was paid from.
        planned_for: The paycheck its row was planned for.
        match: The match it is in, or ``None``.

    Returns:
        The line.
    """
    bank_day = share.side.bank_day
    return PurchaseLine(
        id=share.side.id,
        version=share.version,
        name=share.name,
        amount=movement_figure_for(share.plan, share.amount),
        bought_on=share.happened.day,
        posted_on=None if bank_day is None else bank_day.civil,
        account_id=account.id,
        account_name=account.name,
        account_is_card=is_revolving(account),
        on_a_card=purchase_card(share.plan, account) is not None,
        out_of_period=not planned_for.covers(share.happened.day),
        match=match,
    )
