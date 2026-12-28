"""An envelope's purchase list: one whole line per purchase, and what stands around them.

``grid/_transaction_entries.html`` draws the list on the grid's phone card, on the
companion's page and in the popover, and is handed ONE value, a :class:`PurchaseList`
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

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_item import CardItemWords
from app.services.match_withdrawal import MatchWithdrawal
from app.services.money_moved import Share, movement_figure_for, purchases_of
from app.services.movement_account import (
    OwnerAccounts,
    PurchaseChoices,
    purchase_card,
    purchase_choices,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.planned_and_spent import PlannedAndSpent, planned_and_spent
from app.services.transfer_legs import PlanItem

from ._removals import PurchaseControls, purchase_controls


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
        out_of_period: Whether it was made outside the paycheck its row is filed in.
            Informational, and asked of the day it was BOUGHT: which paycheck it was
            budgeted to is not a question about when the bank took the money.
        removal: What taking it out of its matches would leave unexplained on the
            statement screen, by its X or by its CC tick's move, which the list says
            before the press and posts back with it (rulings **R-CC80**, **R-CC127**).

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
    removal: MatchWithdrawal


@dataclass(frozen=True)
class PurchaseList:
    """Everything ``grid/_transaction_entries.html`` draws one envelope's purchases from.

    Attributes:
        lines: The purchases, by the day each was made and then the order recorded.
        remaining: What was planned less everything recorded under it, a payment as well
            as a purchase (**ruling#6878**), below zero where more was spent than planned.
        accounts: The accounts "Paid from" offers a NEW purchase, the row's own first
            (:func:`~app.services.movement_account.purchase_choices`).  With
            *tick_cards*, all the purchase door admits.  The popup's form draws its
            picker for two or more; a phone's offers the first beside the cards, and the
            owner the rest behind a link (ruling#7345).
        tick_cards: The cards the CC tick offers: none draws no tick, and two or more draw
            a "Which card" pick beside it (ruling#2888).  A row of a card's own item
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
    remaining: Decimal
    accounts: tuple[Account, ...]
    tick_cards: tuple[Account, ...]
    owner_viewing: bool
    closed: str | None
    card_item: CardItemWords | None

    @property
    def own_is_card(self) -> bool:
        """Whether the row's own account is itself a credit card.

        A phone's form names each card there, where it otherwise says "Credit card".
        """
        return is_revolving(self.accounts[0])


def build_entry_lists_dict(
    transactions: list[PlanItem],
    budgets: dict[int, Decimal],
    periods: dict[int, DerivedPeriod],
    owner: OwnerAccounts,
    viewer_id: int,
) -> dict[int, PurchaseList]:
    """Return the :class:`PurchaseList` of every envelope a screen draws, by its row's id.

    Drawn with the page rather than fetched by each card: some 10 envelopes over 6
    paychecks was about 60 requests at once, over the entries endpoint's limit of 30 a
    minute, and the cards past it kept their spinner.

    **Rows that take no purchase are left out before any question is asked** (finding#2050),
    so a caller hands over everything it draws, transfer legs included.  What each
    purchase's X would free is one read for the whole screen
    (:func:`~app.services.entry_service._removals.purchase_controls`), never one an
    envelope.

    Args:
        transactions: The plan items a screen draws; an envelope's purchases and
            definition loaded or loadable.
        budgets: ``{row id: resolved amount}`` covering every envelope, from the caller's
            one :func:`~app.services.cash_ledger.amounts_by_key` call.
        periods: ``{pay period id: DerivedPeriod}`` covering every envelope's paycheck, as
            the owner's calendar derives it.
        owner: The rows' OWNER's accounts, never a companion's own (ruling **R-CC11**).
        viewer_id: The SESSION's user, so only the owner's lists name bank lines.

    Returns:
        One list per envelope; empty when there is none.

    Raises:
        KeyError: An envelope *budgets* or *periods* does not cover: the caller built the
            map from other rows than it draws, and leaving the warning or the figure out
            would hide it.  The two are read on separate lines so a traceback says which.
    """
    envelopes = [txn for txn in transactions if txn.tracks_purchases]
    controls = purchase_controls(envelopes, viewer_id)
    return {
        txn.id: entry_list_view(
            purchases_of(txn),
            planned_and_spent(txn, budgets[txn.id]),
            periods[txn.pay_period_id],
            purchase_choices(txn, owner),
            controls[txn.id],
        )
        for txn in envelopes
    }


def entry_list_view(
    purchases: list[Share],
    money: PlannedAndSpent,
    period: DerivedPeriod,
    choices: PurchaseChoices,
    controls: PurchaseControls,
) -> PurchaseList:
    """Return one envelope's :class:`PurchaseList`: the one place a list is made.

    Args:
        purchases: The row's purchases in the order the list shows.  An argument because
            its two callers load them differently: the refreshed list through the
            owner-checked :func:`~app.services.entry_service.get_entries_for_transaction`,
            a page's off the rows it already loaded.
        money: The row's resolved amount beside everything recorded for it, which is more
            than *purchases* where one payment closed the envelope.
        period: The paycheck the row is filed in, as the owner's calendar derives it.
        choices: What the forms offer a purchase under this row, and the accounts its
            purchases were paid from.
        controls: What the list's controls may do and say, and to whom, covering at least
            *purchases*: one missing from it raises, since an X that says nothing over a
            matched purchase is the silent withdrawal ruling **R-CC80** forbids.

    Returns:
        The list.
    """
    return PurchaseList(
        lines=[
            _line(
                share, choices.by_id[share.side.account_id], period,
                controls.removals[share.side.id],
            )
            for share in purchases
        ],
        remaining=-money.variance,
        accounts=choices.accounts,
        tick_cards=choices.cards if controls.card_item is None else (),
        owner_viewing=controls.owner_viewing,
        closed=controls.closed,
        card_item=controls.card_item,
    )


def _line(
    share: Share, account: Account, period: DerivedPeriod, removal: MatchWithdrawal,
) -> PurchaseLine:
    """Return one purchase as the line its list draws.

    Args:
        share: The purchase.
        account: The account it was paid from.
        period: The paycheck its row is filed in.
        removal: What taking it out of its matches would leave unexplained.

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
        out_of_period=not period.covers(share.happened.day),
        removal=removal,
    )
