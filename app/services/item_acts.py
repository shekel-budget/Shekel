"""
Shekel Budget App -- What can be done with a grid item now: each act once, and why not

A bill, an envelope, a deposit or a transfer is paid, moved, skipped or deleted from its
window, which the grid opens on a computer and on a phone.  Until step#7758 five templates
spelled the acts for themselves, by conditions of their own, so paying a bill had five names
and a purchase on the card was "CC" in one place and "Credit card" in another.  This module
is the one list the window draws.  A companion's row unfolds in place, and what it offers is
that page's own (``grid/_mobile_card_actions.html``): a companion pays, closes and reopens.

**An act is its name, its place, what it does and why it cannot be used now**
(:class:`ItemAct`).  One that cannot be used stands where it always does and says why
when it is pressed, with the way out; it is never missing without a word.  An act that
means nothing in the item's state is not in the list: a paid bill cannot be moved, and
one that is cancelled cannot be paid.

**The page's reads come in, and nothing here asks them again**
(:class:`RowReads`, :class:`TransferReads`).  Each reason is the sentence the door itself
refuses with, so what a page says and what a press meets are one rule.

**Which door an act posts to is not here**: that is a URL, which a service holds none of.
The templates name the door by :attr:`ItemAct.key`.

Architecture: no Flask imports; ids, ORM rows and read figures in, frozen dataclasses
out; writes nothing.
"""

from dataclasses import dataclass
from enum import Enum, StrEnum

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.entry_service import PurchaseList
from app.services.money_moved import NamedMatch
from app.services.planned_and_spent import PlannedAndSpent
from app.services.status_seam import UndoAct, cancel_refusal, undo_act
from app.services.transaction_service import credit_offered
from app.services.unplanned_paycheck import UnplannedPaycheck
from app.utils.balance_predicates import is_cancelled, is_projected
from app.utils.money import money_text


class ActKey(StrEnum):
    """Which act it is, for a template to name its door and its icon by."""

    PAY = "pay"
    CREDIT = "credit"
    BUY = "buy"
    CLOSE = "close"
    PUT_BACK = "put_back"
    UNDO = "undo"
    EDIT = "edit"
    MOVE = "move"
    SKIP = "skip"
    REPEAT = "repeat"
    RECURRING = "recurring"
    DELETE = "delete"


class ActPlace(Enum):
    """Where the window shows an act.

    ``MAIN`` is what the item was opened for, at most one an item; ``SECOND`` stands
    under it; ``FOOT`` is the row at the window's bottom; ``MENU`` is behind its three
    dots.
    """

    MAIN = "main"
    SECOND = "second"
    FOOT = "foot"
    MENU = "menu"


@dataclass(frozen=True)
class WhyNot:
    """Why an act cannot be used now, and what stands between it and being used.

    Attributes:
        says: The reason, with the way out where there is one.
        matches: The bank matches to undo first, each once.  A page that may show them
            leads to each.
        needs_a_card: Whether a credit card has to be added to the app first.
    """

    says: str
    matches: tuple[NamedMatch, ...] = ()
    needs_a_card: bool = False


@dataclass(frozen=True)
class ItemAct:
    """One thing that can be done with an item, or the reason it cannot be now.

    Attributes:
        key: Which act it is.
        place: Where the window shows it.
        says: Its name, on its button.
        account: The account its name ends in, "Checking" after "Paid from", or ``None``.
            Apart from :attr:`says` because the page changes it as another is picked.
        does: One line saying what it does, or ``None`` where the name is enough.
        why_not: Why it cannot be used now, or ``None`` when it can.
    """

    key: ActKey
    place: ActPlace
    says: str
    account: str | None = None
    does: str | None = None
    why_not: WhyNot | None = None

    @property
    def words(self) -> str:
        """The act's whole name: "Paid from Checking"."""
        return self.says if self.account is None else f"{self.says} {self.account}"


@dataclass(frozen=True)
class ItemActs:
    """Every act of one item, in the order each place shows them.

    Attributes:
        all: The acts.
    """

    all: tuple[ItemAct, ...]

    @property
    def main(self) -> ItemAct | None:
        """The act the item was opened for, or ``None`` where there is none to offer."""
        return next(iter(self._at(ActPlace.MAIN)), None)

    @property
    def second(self) -> tuple[ItemAct, ...]:
        """What stands under the main act."""
        return self._at(ActPlace.SECOND)

    @property
    def foot(self) -> tuple[ItemAct, ...]:
        """The row at the window's bottom."""
        return self._at(ActPlace.FOOT)

    @property
    def menu(self) -> tuple[ItemAct, ...]:
        """What stands behind the three dots."""
        return self._at(ActPlace.MENU)

    def find(self, key: str) -> ItemAct | None:
        """Return the act *key* names, or ``None`` where the item has no such act.

        Args:
            key: An :class:`ActKey`, or its value as a template spells it.
        """
        return next((act for act in self.all if act.key == key), None)

    def _at(self, place: ActPlace) -> tuple[ItemAct, ...]:
        """Return the acts standing in *place*, in their order."""
        return tuple(act for act in self.all if act.place is place)


@dataclass(frozen=True)
class PaidReads:
    """What a page has read of a paid item's payment.

    Attributes:
        undo_refusal: Why the item itself refuses its undo (``status_seam.undo_refusal``),
            or ``None``.
        matches: The bank matches its payment is in, each once.
    """

    undo_refusal: str | None
    matches: tuple[NamedMatch, ...]


@dataclass(frozen=True)
class PurchaseMatches:
    """Which of an item's purchases a bank line is matched to.

    Attributes:
        count: How many are.
        held: How many purchases the item holds.
        matches: The matches they are in, each once.
    """

    count: int
    held: int
    matches: tuple[NamedMatch, ...]


@dataclass(frozen=True)
class DeleteReads:
    """What a page has read of deleting an item.

    Attributes:
        refusal: Why the item itself may not be (``transaction_service.deletion_refusal``),
            or ``None``.
        matched: Which of its purchases are matched, or ``None`` for none.
    """

    refusal: str | None = None
    matched: PurchaseMatches | None = None


@dataclass(frozen=True)
class RowReads:
    """What a page has read of a bill, an envelope or a deposit.

    Attributes:
        money: What it was to cost and what was used of it.
        credit_cards: The cards "Put on credit card" could mean
            (``movement_account.credit_cards``).
        purchases: Its purchase list, or ``None`` for an item that tracks none.
        unplanned: Where the money set aside for one-time expenses went, or ``None`` for
            any other item.
        paid: Its payment's reads, or ``None`` where it is not paid.
        set_back_refusal: Why a cancelled one may not be planned again, or ``None``.
        delete: What stands in the way of deleting it.
    """

    money: PlannedAndSpent
    credit_cards: tuple[Account, ...]
    purchases: PurchaseList | None
    unplanned: UnplannedPaycheck | None
    paid: PaidReads | None
    set_back_refusal: str | None
    delete: DeleteReads


@dataclass(frozen=True)
class TransferReads:
    """What a page has read of a transfer.

    Attributes:
        paid: Its payment's reads, or ``None`` where it is not paid.
        set_back_refusal: Why a cancelled one may not be planned again, or ``None``.
    """

    paid: PaidReads | None
    set_back_refusal: str | None


def noun_of(item: Transaction | Transfer) -> str:
    """Return what a page calls *item* inside a sentence: "bill", "envelope", and so on.

    Args:
        item: The row or transfer.
    """
    if isinstance(item, Transfer):
        return "transfer"
    if item.is_income:
        return "deposit"
    return "envelope" if item.tracks_purchases else "bill"


def row_acts(txn: Transaction, reads: RowReads) -> ItemActs:
    """Return everything the owner can do now with a bill, an envelope or a deposit.

    Args:
        txn: The row, with what moved for it loaded.
        reads: What the page has read of it.

    Returns:
        The :class:`ItemActs`.
    """
    if is_cancelled(txn):
        acts = (_put_back(reads.set_back_refusal), _EDIT, _delete(txn, reads))
    elif reads.paid is not None:
        # The money set aside for one-time expenses, once closed, holds no payment to
        # correct: what it was closed at is what was bought from it (ruling#7572).
        edit = () if reads.unplanned is not None else (_EDIT,)
        acts = (
            *_buy(reads), *edit, _undo(txn, reads.paid), *_repeat(txn, reads),
            _delete(txn, reads),
        )
    else:
        acts = (
            *_settles(txn, reads), _EDIT, _MOVE, *_close(txn, reads),
            _skip(txn), *_repeat(txn, reads), _delete(txn, reads),
        )
    return ItemActs(acts)


def transfer_acts(xfer: Transfer, reads: TransferReads) -> ItemActs:
    """Return everything the owner can do now with a transfer.

    It has no Delete, as its window never had: a one-time transfer is deleted on the
    Recurring page, with the item it is the only one of.

    Args:
        xfer: The transfer.
        reads: What the page has read of it.

    Returns:
        The :class:`ItemActs`.
    """
    if is_cancelled(xfer):
        acts = (_put_back(reads.set_back_refusal), _EDIT)
    elif reads.paid is not None:
        acts = (_EDIT, _undo(xfer, reads.paid), *_transfer_repeat(xfer))
    else:
        acts = (
            ItemAct(ActKey.PAY, ActPlace.MAIN, "Mark paid"), _EDIT, _MOVE,
            _skip(xfer), *_transfer_repeat(xfer),
        )
    return ItemActs(acts)


def companion_acts(
    txn: Transaction, *, holds_purchases: bool, reopen_refusals: dict[int, str | None],
) -> ItemActs:
    """Return what a companion can do with a row of theirs, each in the words they have.

    The names are the ones picked for that page (ruling#7345, ruling#7349, step#7082),
    which the owner's window left as they were.

    Args:
        txn: The row their card is drawn for.
        holds_purchases: Whether anything is bought under it.
        reopen_refusals: Why each closed row is not theirs to open again, or ``None``
            where it is (``transaction_service.companion_reopen_refusals``).

    Returns:
        The :class:`ItemActs`: one act, or none for a cancelled row.
    """
    if is_projected(txn):
        if txn.tracks_purchases:
            act = ItemAct(
                ActKey.CLOSE, ActPlace.FOOT,
                "Close this envelope" if holds_purchases else "All spent, nothing to list",
            )
        else:
            act = ItemAct(ActKey.PAY, ActPlace.MAIN, "Mark Paid")
        return ItemActs((act,))
    if txn.id in reopen_refusals:
        return ItemActs((ItemAct(
            ActKey.UNDO, ActPlace.FOOT, "Undo, open it again",
            why_not=_why(reopen_refusals[txn.id]),
        ),))
    return ItemActs(())


#: Everything the item says of itself opens to be changed.
_EDIT = ItemAct(ActKey.EDIT, ActPlace.FOOT, "Edit")

#: To another paycheck.
_MOVE = ItemAct(ActKey.MOVE, ActPlace.FOOT, "Move")


def _settles(txn: Transaction, reads: RowReads) -> tuple[ItemAct, ...]:
    """Return what a planned item was opened for: its payment, or a purchase under it."""
    if reads.unplanned is not None:
        # Closing it gives back what is left, so it is what heads it (ruling#7572).
        return _put_what_is_left_back(txn, reads.unplanned) + _buy(reads)
    if reads.purchases is not None:
        return _buy(reads)
    pay = ItemAct(
        ActKey.PAY, ActPlace.MAIN,
        "Received in" if txn.is_income else "Paid from", account=txn.account.name,
    )
    if not credit_offered(txn, reads.credit_cards):
        return (pay,)
    return (pay, _credit(txn, reads))


def _credit(txn: Transaction, reads: RowReads) -> ItemAct:
    """Return "Put on credit card", or why there is nothing to put it on or to put there.

    A bill that lives on one card can go on the owner's others alone, so there "credit card"
    would not say which: the one it can go on is named.
    """
    why_not = None
    if not reads.credit_cards:
        why_not = WhyNot(
            "There is no credit card in Shekel to put it on.", needs_a_card=True,
        )
    elif reads.money.planned == 0:
        why_not = WhyNot(
            f"{txn.name} is $0.00, so there is nothing to put on the card. "
            "Type what it cost first."
        )
    onto_another = is_revolving(txn.account) and len(reads.credit_cards) == 1
    return ItemAct(
        ActKey.CREDIT, ActPlace.SECOND,
        f"Put on {reads.credit_cards[0].name}" if onto_another else "Put on credit card",
        why_not=why_not,
    )


def _buy(reads: RowReads) -> tuple[ItemAct, ...]:
    """Return the act that records a purchase, for an item that holds them.

    A card's own Interest or Fees takes a charge by hand (step#1247), so the act is
    named for what the item's entries are.
    """
    purchases = reads.purchases
    if purchases is None:
        return ()
    entry = "purchase" if purchases.card_item is None else purchases.card_item.entry
    puts_back = reads.unplanned is not None and reads.unplanned.can_be_put_back
    return (ItemAct(
        ActKey.BUY,
        ActPlace.SECOND if puts_back else ActPlace.MAIN,
        f"Add {entry}" if reads.paid is None else f"Add a {entry}",
        why_not=_why(purchases.closed),
    ),)


def _put_what_is_left_back(
    txn: Transaction, unplanned: UnplannedPaycheck,
) -> tuple[ItemAct, ...]:
    """Return the act that closes the money set aside for one-time expenses.

    None while its paycheck has not begun, or once nothing is left: closing it would
    give nothing back (``UnplannedPaycheck.can_be_put_back``).
    """
    if not unplanned.can_be_put_back:
        return ()
    left = money_text(unplanned.money.left)
    return (ItemAct(
        ActKey.CLOSE, ActPlace.MAIN, f"Put {left} back",
        does=f"{left} goes back to {txn.account.name}.",
    ),)


def _close(txn: Transaction, reads: RowReads) -> tuple[ItemAct, ...]:
    """Return the act that closes an open envelope, saying what the close records.

    **An envelope nothing was bought from is not closed at nothing**: the close records
    its whole plan as spent (``transaction_service.settles_from_entries``), which its
    line says.  Worked: `$120.00` planned and `$80.00` bought closes at `$80.00` and
    gives `$40.00` back; with nothing bought it closes at `$120.00` and gives nothing.
    """
    if reads.purchases is None or reads.unplanned is not None:
        return ()
    if not reads.purchases.lines:
        does = f"Records the whole {money_text(reads.money.planned)} as spent."
    elif reads.money.left > 0:
        does = f"{money_text(reads.money.left)} goes back to {txn.account.name}."
    else:
        does = "Nothing is left in it."
    return (ItemAct(ActKey.CLOSE, ActPlace.FOOT, "Close envelope", does=does),)


def _undo(item: Transaction | Transfer, paid: PaidReads) -> ItemAct:
    """Return the act that takes a payment back, or opens a closed envelope again.

    **A payment matched to a bank line waits for its match to be undone** (ruling#563),
    which is what the reason says and leads to (ruling#7558).  What the item itself
    refuses is said first: undoing the match would not free it.
    """
    return ItemAct(
        ActKey.UNDO, ActPlace.FOOT,
        "Reopen" if undo_act(item) is UndoAct.REOPEN else "Undo",
        why_not=_why(paid.undo_refusal) or _matched_payment(paid),
    )


def _put_back(refusal: str | None) -> ItemAct:
    """Return the act that plans a skipped item again."""
    return ItemAct(ActKey.PUT_BACK, ActPlace.MAIN, "Put it back", why_not=_why(refusal))


def _skip(item: Transaction | Transfer) -> ItemAct:
    """Return the act that leaves a planned item out this once.

    A transfer holds no purchase, so nothing refuses its skip.
    """
    refusal = None
    if isinstance(item, Transfer):
        money = "No money moves."
    else:
        money = "No money comes in." if item.is_income else "No money goes out."
        refusal = cancel_refusal(item)
    return ItemAct(
        ActKey.SKIP, ActPlace.MENU, "Skip it this time",
        does=f"Stays on the grid, crossed out. {money}", why_not=_why(refusal),
    )


def _repeat(txn: Transaction, reads: RowReads) -> tuple[ItemAct, ...]:
    """Return the way to the item itself: to change how it repeats, or to make it repeat.

    None for a card's own Cash back, Interest or Fees, which never repeats
    (step#1038).
    """
    if reads.purchases is not None and reads.purchases.card_item is not None:
        return ()
    return (_OPEN_ITS_ITEM,) if txn.recurs else (_MAKE_IT_REPEAT,)


def _transfer_repeat(xfer: Transfer) -> tuple[ItemAct, ...]:
    """Return :func:`_repeat`'s answer for a transfer; none for one that names no item."""
    if xfer.transfer_template_id is None:
        return ()
    return (_OPEN_ITS_ITEM,) if xfer.recurs else (_MAKE_IT_REPEAT,)


_OPEN_ITS_ITEM = ItemAct(
    ActKey.RECURRING, ActPlace.MENU, "Open the recurring item",
    does="Change every one from here on.",
)
_MAKE_IT_REPEAT = ItemAct(
    ActKey.REPEAT, ActPlace.MENU, "Make it repeat", does="Turn it into a recurring item.",
)


def _delete(txn: Transaction, reads: RowReads) -> ItemAct:
    """Return the act that takes one item off the grid.

    Nothing a bank line is matched to is deleted (ruling#563): neither an item whose
    payment is, nor one holding a purchase that is.
    """
    why_not = (
        _why(reads.delete.refusal)
        or _matched_purchases(reads.delete.matched)
        or _matched_payment(reads.paid)
    )
    return ItemAct(
        ActKey.DELETE, ActPlace.MENU, "Delete it", why_not=why_not,
        does=None if why_not else f"Takes this one {noun_of(txn)} off the grid.",
    )


def _why(refusal: str | None) -> WhyNot | None:
    """Return a door's own refusal as the act's, or ``None`` where it refuses nothing."""
    return None if refusal is None else WhyNot(refusal)


def _matched_payment(paid: PaidReads | None) -> WhyNot | None:
    """Return why a payment the bank has is left alone, or ``None`` where it has none.

    A bill's one line may be matched to more than this payment, and undoing the match frees
    them all, so what else it holds is said.  A transfer's two lines are named alone.
    """
    if paid is None or not paid.matches:
        return None
    beside = paid.matches[0].others if len(paid.matches) == 1 else 0
    also = f" and {beside} other item{'' if beside == 1 else 's'}" if beside else ""
    return WhyNot(f"{_the_banks_lines(paid.matches)} matched to this{also}.", paid.matches)


def _the_banks_lines(matches: tuple[NamedMatch, ...]) -> str:
    """Return "Your bank's Dec 22 line is", or its like for a transfer's two."""
    days = [f"{match.line.posted_on:%b} {match.line.posted_on.day}" for match in matches]
    if len(days) == 1:
        return f"Your bank's {days[0]} line is"
    if len(set(days)) == 1:
        return f"Your bank's two {days[0]} lines are"
    return f"Your bank's {' and '.join(days)} lines are"


def _matched_purchases(bought: PurchaseMatches | None) -> WhyNot | None:
    """Return why purchases the bank has keep their item: "2 of its 3 purchases are ..."."""
    if bought is None:
        return None
    if bought.count == bought.held:
        which = "Its purchase is" if bought.held == 1 else f"Its {bought.held} purchases are"
    else:
        which = (
            f"{bought.count} of its {bought.held} purchases "
            f"{'is' if bought.count == 1 else 'are'}"
        )
    lines = "a bank line" if len(bought.matches) == 1 else "bank lines"
    return WhyNot(f"{which} matched to {lines}.", bought.matches)
