"""
Shekel Budget App -- What a press did to a grid item, and the one press that takes it back

After Paid, Skip, Move and the rest the window shuts and a short message says what was done:
"Electric paid, $120.00." (step#7758, ruling#7757).  **It is read off the item before the press
and after it** (:class:`ItemBefore`, :func:`receipt_of`), never off the button's name, so it
says what was recorded: a Save that marks a card's payment paid on its owner's Yes
(ruling#6698) says it is paid.

**A press is offered back only where one press leaves the item as it was** (step#7758's
Decision).  Today's doors take back the act alone, while an amount typed before Paid is the
plan by then, and a repeating item once moved is held as changed by hand.  So everything the
item holds is compared (:func:`~app.services.stored_fields.stored_fields`), and where more than
the act changed the sentence stands alone.  Worked: Electric is planned at ``$120.00`` and
marked paid.  Its status alone changed, and an Undo leaves it planned at ``$120.00``.  With
``$118.32`` typed first its plan changed too, an Undo would leave it planned at ``$118.32``,
and none is offered.

**A one-time expense moved is asked again whether it comes out of its paycheck's Unplanned
money** (:func:`~app.services.one_time_answer.terms_after_a_move`), and moved back is asked
once more.  So that rule says what a move back would leave, and the Undo is there where that
is the answer it had.

**What he said of a balance is kept by the Undo of a payment**
(:func:`~app.services.transfer_service.said_not_in`).  Asked whether a card's payment is in
the balance he typed, he presses No by mistake, then Paid, then this message's Undo: the No
would stand, and Paid would never ask again.  So a press that says one offers no Undo, and he
changes the answer in the payment's own window.

**A press that leaves nothing in the cell it was made in says where the item went**
(step#6537, :class:`~app.services.plan_parts.Standing`): "Electric paid, $120.00. It now shows
in the Dec 30 paycheck.", planned in the one before and paid today.  And a move says what it
left: $60.00 of groceries already bought stays in the paycheck it was bought in (ruling#7991).

**Which door a press goes to is not here**: that is a URL (:mod:`app.routes._act_said`).

Architecture: no Flask imports; ORM rows in, frozen dataclasses out; writes nothing.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import Enum, auto

from app import ref_cache
from app.enums import StatusEnum
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.money_writer import match_that_made
from app.services.movement_account import owner_accounts
from app.services.one_time_answer import (
    NOT_ASKED,
    columns_of,
    terms_after_a_move,
    terms_of,
)
from app.services.pay_calendar import DerivedPeriod, calendar_for
from app.services.plan_parts import Standing
from app.services.row_valuation import settled_figure
from app.services.status_seam import card_paid_on
from app.services.stored_fields import KEPT_BY_THE_APP, stored_fields
from app.services.transfer_service import said_not_in
from app.utils.balance_predicates import (
    is_cancelled,
    is_projected,
    settled_status_ids,
)
from app.utils.dates import display_today
from app.utils.money import money_text

#: What paying, closing or skipping an item changes of it, and taking that back restores.
_AN_ACTS_OWN = frozenset({"status_id", "closed_on"})

#: What moving an item changes of it, which a move back is asked of
#: (:func:`_a_move_back_restores`).
_A_MOVES_OWN = frozenset({"pay_period_id", *columns_of(NOT_ASKED)})

#: What the item itself holds beside the row's own columns: its name, price and answers, which
#: its version counts, what its paycheck does with money left over, and the bank match whose
#: undo would take it away, until a person changes it.
_ITS_ITEM = "its item"
_LEFT_OVER = "its money left over"
_ITS_MATCH = "the match that made it"

#: What was said of the balances a transfer's money is not in, wherever that is kept, and the
#: two columns that keep it while the transfer is unpaid.
_ITS_ANSWERS = "what was said of its balances"
_KEPT_WHILE_UNPAID = frozenset({"after_balance_id", "paying_after_balance_id"})


class TakenBackBy(Enum):
    """Which press takes an act back."""

    UNDO = auto()
    PUT_BACK = auto()
    MOVE_BACK = auto()


@dataclass(frozen=True)
class WayBack:
    """The one press that leaves an item as it was before the last.

    Attributes:
        by: Which press it is.
        paycheck_id: The paycheck a moved item goes back to, or ``None`` for any other.
    """

    by: TakenBackBy
    paycheck_id: int | None = None


@dataclass(frozen=True)
class Receipt:
    """What a press did.

    Attributes:
        says: The sentence.
        way_back: The press that takes it back whole, or ``None`` where none does.
    """

    says: str
    way_back: WayBack | None = None


@dataclass(frozen=True)
class ItemBefore:
    """An item as a press found it.

    Attributes:
        held: ``{what: its value}`` of everything a press on the item can change.
    """

    held: Mapping[str, object]

    @classmethod
    def read(cls, item: Transaction | Transfer) -> "ItemBefore":
        """Return *item* as it stands, before the press's first write.

        Args:
            item: The row or transfer, its template loaded or loadable.
        """
        held = stored_fields(item, left_out=KEPT_BY_THE_APP | _KEPT_WHILE_UNPAID)
        held[_ITS_ITEM] = None if item.template is None else item.template.version_id
        held[_ITS_MATCH] = match_that_made(item)
        if isinstance(item, Transaction):
            held[_LEFT_OVER] = item.leftover_outcome_id
        else:
            held[_ITS_ANSWERS] = said_not_in(item)
        return cls(held)

    def changed_in(self, item: Transaction | Transfer) -> frozenset[str]:
        """Return what *item* no longer holds as it was: each column by its name.

        Args:
            item: The same row or transfer, after the press is committed.
        """
        now = ItemBefore.read(item).held
        return frozenset(what for what, was in self.held.items() if now[what] != was)


def receipt_of(
    item: Transaction | Transfer, before: ItemBefore, standing: Standing, *,
    typed: Decimal | None = None, moves_to: int | None = None,
) -> Receipt:
    """Return what the press just committed did to *item*.

    One fact is said, the first of these that changed: whether it is paid, its paycheck, its
    amount.  A press that changed none of them saved something else.  Where the item is now
    is said beside it, if it left the cell it was pressed in.

    Args:
        item: The row or transfer, after the commit.
        before: What it was (:meth:`ItemBefore.read`).
        standing: Where it is now, seen from that cell.
        typed: The amount somebody typed for it in the press, or ``None``.
        moves_to: The paycheck the press asked to move it to, or ``None``.
    """
    changed = before.changed_in(item)
    if moves_to not in (None, item.pay_period_id):
        # A card's worked-out payment stays where it is, skipped, and so does each before the
        # paycheck asked for (``transfer_service._payoff_move``): no one press plans them all.
        return Receipt(f"{_name_of(item)} put off.")
    if "pay_period_id" in changed and "status_id" not in changed:
        back = WayBack(TakenBackBy.MOVE_BACK, before.held["pay_period_id"])
        return Receipt(
            f"{_name_of(item)} moved to {_paycheck_of(item.pay_period.start_date)}."
            f"{_what_a_move_left(item, standing)}",
            back if changed <= _A_MOVES_OWN and _a_move_back_restores(item, before) else None,
        )
    if "status_id" in changed:
        receipt = _of_a_status(item, before, alone=changed <= _AN_ACTS_OWN)
    elif typed is not None:
        receipt = Receipt(f"{_name_of(item)} is now {money_text(typed)}.")
    else:
        receipt = Receipt("Saved.")
    return replace(receipt, says=f"{receipt.says}{_where_it_went(standing.gone_to)}")


def _where_it_went(paycheck: DerivedPeriod | None) -> str:
    """Return the sentence saying which paycheck an item is in now, or nothing.

    Args:
        paycheck: :attr:`~app.services.plan_parts.Standing.gone_to`.
    """
    if paycheck is None:
        return ""
    return f" It now shows in {_paycheck_of(paycheck.start_date)}."


def _paycheck_of(payday: date) -> str:
    """Return what the paycheck paid on *payday* is called: "the Dec 30 paycheck"."""
    return f"the {payday:%b} {payday.day} paycheck"


def _what_a_move_left(item: Transaction | Transfer, standing: Standing) -> str:
    """Return the sentence saying what a move of *item* left where it was, or nothing.

    Args:
        item: The row or transfer, moved.
        standing: Where it is now.
    """
    left = [
        f"{money_text(part.spent)} in {_paycheck_of(part.paycheck.start_date)}"
        for part in standing.parts if not part.is_own
    ]
    if not left:
        return ""
    paid = "spent" if isinstance(item, Transaction) and item.tracks_purchases else "paid"
    return f" What was already {paid} stays where it was: {', '.join(left)}."


def receipt_of_a_delete(item: Transaction) -> Receipt:
    """Return what a delete of *item* did, read before it: afterwards there is no row to name.

    Nothing takes it back, so it asks first.

    Args:
        item: The row about to be deleted.
    """
    return Receipt(f"{_name_of(item)} deleted.")


def _name_of(item: Transaction | Transfer) -> str:
    """Return what *item* is called, a transfer nobody named included."""
    return item.name or "Transfer"


def _a_move_back_restores(item: Transaction | Transfer, before: ItemBefore) -> bool:
    """Return whether *item*, moved back, says of Unplanned money what it said before.

    Args:
        item: The row or transfer, moved.
        before: What it was, its paycheck too.
    """
    if isinstance(item, Transfer):
        return True
    moved_back = columns_of(terms_after_a_move(
        terms_of(item), calendar_for(item.user_id),
        left_id=item.pay_period_id, entered_id=before.held["pay_period_id"],
        today=display_today(),
    ))
    return all(before.held[column] == value for column, value in moved_back.items())


def _of_a_status(
    item: Transaction | Transfer, before: ItemBefore, *, alone: bool,
) -> Receipt:
    """Return the receipt of a press that paid, closed, skipped or took back *item*.

    A payment made under a card's earlier schedule is left skipped by its undo, since the
    present one asks for that money (:mod:`app.services.old_card_payment`), and nothing plans
    it again.

    Args:
        item: The row or transfer, after the commit.
        before: What it was.
        alone: Whether the press changed nothing else of it.
    """
    name = _name_of(item)
    was = before.held["status_id"]
    if is_projected(item):
        skipped = was == ref_cache.status_id(StatusEnum.CANCELLED)
        return Receipt(f"{name} is {'planned' if skipped else 'open'} again.")
    if is_cancelled(item):
        if was in settled_status_ids():
            return Receipt(f"{name} is no longer paid, and is skipped.")
        says, by = f"{name} skipped this time.", TakenBackBy.PUT_BACK
    else:
        says, by = _says_it_is_paid(item, name), TakenBackBy.UNDO
    return Receipt(says, WayBack(by) if alone else None)


def _says_it_is_paid(item: Transaction | Transfer, name: str) -> str:
    """Return the sentence of an item just paid, received, closed or put on a card.

    The card is named where the owner has another, the one the item lives on counted too.
    """
    figure = money_text(settled_figure(item))
    if isinstance(item, Transfer):
        return f"{name} paid, {figure}."
    if item.tracks_purchases:
        return f"{name} closed."
    card = card_paid_on(item)
    if card is not None:
        several = len(owner_accounts(item.user_id).cards) > 1
        return f"{name} is on {card.name if several else 'your credit card'}."
    return f"{name} {'received' if item.is_income else 'paid'}, {figure}."
