"""What one bank line may be answered with, as the Reconcile page offers it.

step#7759.  A line with no match, and one whose match he has said No to, shows his envelopes as
buttons, then Another envelope, New envelope, On my grid already, Transfer and Skip.  **Only
what the line can take is here** (the Decision of 2026-12-31 on ruling#179): a choice no door
would accept is left out, and where the reason tells him something he can act on it is one
sentence under the choices (:attr:`Choices.reasons`).

* **The envelopes of the line's own paycheck are buttons**, the open ones first with what is
  left in each, then the closed ones, each by name.  One a store's rule names comes first.
* **A paid bill the bank took for less than was planned is a button before them**
  (:attr:`Adding.bills`, step#8039), since the line may be more of it (ruling#8048).
* **Another envelope lists the ones he has made before that the paycheck has none of**
  (:attr:`Adding.elsewhere`).  Picking one puts it in this paycheck
  (:func:`~._aiming.envelopes_to_place`), and so does a new envelope of that name.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.transaction import Transaction
from app.services.cash_ledger import money_by_key_or_none

from ._aiming import envelopes_to_place
from ._bars import BarredLine
from ._creations import PurchaseCreation, place_token
from ._gaps import search_gap
from ._leftovers import CreatableLine
from ._panel import AddTab
from ._transfer_ends import transfer_tab
from ._verdict import look_first

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection, Mapping
    from decimal import Decimal

    from typing import TypeAlias

    from ._already_held import AlreadyHeld
    from ._bars import MerchantAnswers
    from ._bills import TakenBill
    from ._creations import BillCharge, IncomeCreation, NewEnvelope
    from ._item_lines import ItemChoice
    from ._leftovers import RecordableInflow
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._transfer_ends import CameBackTransfer, TransferTab

    #: One line the review explains by no item, as whichever of its lists holds it.
    Leftover: TypeAlias = CreatableLine | RecordableInflow | BarredLine


@dataclass(frozen=True)
class EnvelopeChoice:
    """One envelope a line could go in, as a button or an entry of a list.

    Attributes:
        value: What picking it sends, which is what the ADD door reads
            (:attr:`~._placement.Placement.select_value`).
        name: The envelope's own name.
        left: What is still to spend in it, for an open one; ``None`` for any other, and for
            an open one whose amount nothing can work out.
        is_closed: Whether it has closed, so putting the line in it raises what it recorded.
        is_new: Whether the line's paycheck does not have it yet, so picking it puts it there.
        category: What it is filed under, where the list says so to tell two of one name
            apart; else ``None``.
        makes: The envelope picking it makes, where a store's rule asks for one of a name and
            category the paycheck has none of; else ``None``.
    """

    value: str
    name: str
    left: "Decimal | None" = None
    is_closed: bool = False
    is_new: bool = False
    category: "str | None" = None
    makes: "NewEnvelope | None" = None


@dataclass(frozen=True)
class Adding:
    """What a line may be recorded as, where something may be.

    Attributes:
        tab: Which act records it, and what its controls open on
            (:class:`~._panel.AddTab`).
        bills: The paid bills it could be more of (:mod:`._short_bills`), less *asked*.
        asked: The paid bills whose name the new item asked for has, which he is asked about
            (:mod:`._same_name`); none for a line no press was refused for.
        envelopes: The envelopes of the line's paycheck; none for money that goes in none.
        elsewhere: The ones he has made before that the paycheck has none of.
        items: The card's own Interest and Fees, as places a line of its statement may go,
            less one the store's rule names, which is the first of *envelopes*.
        already_held: The items of his that could already be this money, which he is asked
            about before it is recorded, or ``None`` for none.
    """

    tab: AddTab
    bills: "tuple[TakenBill, ...]"
    asked: "tuple[TakenBill, ...]"
    envelopes: "tuple[EnvelopeChoice, ...]"
    elsewhere: "tuple[EnvelopeChoice, ...]"
    items: "tuple[ItemChoice, ...]"
    already_held: "AlreadyHeld | None"


@dataclass(frozen=True)
class Choices:
    """What one line may be answered with, and what to say where something is missing.

    Attributes:
        adding: What it may be recorded as, or ``None`` where nothing records it.
        transfer: The accounts that could be the money's other end
            (:class:`~._transfer_ends.TransferTab`), or ``None`` where it was no transfer.
        on_the_grid: Whether any item of his could be this line, so *On my grid already* has
            something to show.
        may_skip: Whether the line may be put aside as nothing he budgets for.
        reasons: Why the app could not do more with the line, a sentence each, for what he can
            act on: a store's rule that could not be followed, a search that could not be
            finished, or why the line can be added nowhere.
        answer_door: The link that changes what he said about the store, where his own answer
            is why the line can be added nowhere
            (:attr:`~._bars.BarredLine.answer_door`), or ``None``.
        pays_another: Whether the bank says the money went to another account of his and no
            transfer accounts for it, so the line is not counted as needing him
            (:attr:`~._reads.ReviewSet.parked`).
    """

    adding: "Adding | None"
    transfer: "TransferTab | None"
    on_the_grid: bool
    may_skip: bool
    reasons: "tuple[str, ...]"
    answer_door: "str | None"
    pays_another: bool


@dataclass(frozen=True)
class Refused:
    """What the last press submitted for one line and the doors refused.

    Attributes:
        add: The ADD, or ``None``.
        transfer: The TRANSFER, as it is drawn again (:func:`~._transfer
            .transfers_came_back`), or ``None``.
        asked: The paid bills *add* is asked about (:func:`~._same_name.asked_again`).
    """

    add: "PurchaseCreation | BillCharge | IncomeCreation | None" = None
    transfer: "CameBackTransfer | None" = None
    asked: "tuple[TakenBill, ...]" = ()


def left_in(
    scope: "ReviewScope", items: "Collection[Leftover]",
) -> "dict[int, Decimal | None]":
    """Return what is left in each open envelope these lines could go in.

    Asked once for a page's lines, of the one producer of what is left of a plan
    (:attr:`~app.services.planned_and_spent.PlannedAndSpent.left`).

    Args:
        scope: The pass.
        items: The lines the page offers choices for.

    Returns:
        ``{the envelope's row id: what is left}``, ``None`` for one whose amount nothing can
        work out.
    """
    wanted = {
        envelope.transaction_id
        for item in items if isinstance(item, CreatableLine)
        for envelope in item.destinations if not envelope.is_settled
    }
    if not wanted:
        return {}
    rows = db.session.query(Transaction).filter(Transaction.id.in_(wanted)).all()
    return {
        row_id: None if money is None else money.left
        for row_id, money in money_by_key_or_none(rows, scope.basis).items()
    }


def choices_for(
    review: "ReviewSet", item: "Leftover",
    left: "Mapping[int, Decimal | None]", refused: Refused = Refused(),
    bills: "tuple[TakenBill, ...]" = (),
) -> Choices:
    """Return what one line may be answered with.

    Args:
        review: The pass's review.
        item: The line, as the review holds one no item explains.  A line with a suggested
            match is held so too, for once its owner says No
            (:attr:`~._reads.ReviewSet.if_turned_down`).
        left: What is left in each open envelope (:func:`left_in`).
        refused: What the last press submitted for it, which the controls open on.
        bills: The paid bills to offer it as more of.

    Returns:
        Its :class:`Choices`.
    """
    is_barred = isinstance(item, BarredLine)
    return Choices(
        adding=(
            None if is_barred or item.withheld is not None
            else _adding(review, item, left, refused, bills)
        ),
        transfer=transfer_tab(review, item.line, refused.transfer),
        on_the_grid=review.held_rows.offers_any_to(item.line),
        # The door refuses it for a payment to another account of his (ruling
        # **bank_import:R-JI**), and never for a payment to THIS card, so one he has
        # no transfer for, and wants none for, has an answer.
        may_skip=not review.answers.bars.pays_an_account(item.line.merchant_id),
        reasons=_reasons(review, item),
        answer_door=item.answer_door if is_barred else None,
        pays_another=item in review.parked,
    )


def _adding(
    review: "ReviewSet", item: "CreatableLine | RecordableInflow",
    left: "Mapping[int, Decimal | None]", refused: Refused,
    bills: "tuple[TakenBill, ...]",
) -> Adding:
    """Return what one line may be recorded as.

    A line that came back lists the items its press was refused over, which turn on the
    envelope it was pressed on (:meth:`~._reads.ReviewSet.held_if_added`).
    """
    add = refused.add
    if not isinstance(item, CreatableLine):
        return Adding(
            tab=AddTab.for_money_in(
                item, on_a_card=review.answers.bars.on_a_card, refused=add,
            ),
            bills=(), asked=(), envelopes=(), elsewhere=(), items=(),
            already_held=item.already_held,
        )
    return Adding(
        tab=AddTab.for_purchase(
            item, review.aimed(add) if isinstance(add, PurchaseCreation) else add,
        ),
        bills=tuple(bill for bill in bills if bill not in refused.asked),
        asked=refused.asked,
        envelopes=_envelopes(item, left),
        elsewhere=_elsewhere(item, review.answers),
        items=tuple(
            choice for choice in review.answers.view.item_choices.values()
            if item.placement is None or choice.select_value != item.placement.select_value
        ),
        already_held=item.already_held if add is None else review.held_if_added(add),
    )


def _envelopes(
    item: CreatableLine, left: "Mapping[int, Decimal | None]",
) -> "tuple[EnvelopeChoice, ...]":
    """Return the envelopes of one line's paycheck, and the one its store's rule names.

    Args:
        item: The line.
        left: What is left in each open envelope.

    Returns:
        The rule's first where it names one, an envelope the paycheck does not hold yet
        among them; then the open ones by name, then the closed ones by name.
    """
    here = [
        EnvelopeChoice(
            value=str(envelope.transaction_id), name=envelope.name,
            left=left.get(envelope.transaction_id), is_closed=envelope.is_settled,
        )
        for envelope in sorted(
            item.destinations, key=lambda one: (one.is_settled, one.name.casefold()),
        )
    ]
    placement = item.placement
    if placement is None or not placement.names_a_home:
        return tuple(here)
    named = placement.select_value
    first = next(
        (one for one in here if one.value == named),
        EnvelopeChoice(
            value=named, name=placement.home_name, is_new=not placement.is_card_item,
            makes=placement.new_envelope,
        ),
    )
    return (first, *(one for one in here if one.value != named))


def _elsewhere(
    item: CreatableLine, answers: "MerchantAnswers",
) -> "tuple[EnvelopeChoice, ...]":
    """Return the envelopes he has made before that one line's paycheck has none of.

    Args:
        item: The line.
        answers: What he has said of his stores, and the envelopes a line may have placed.

    Returns:
        By name, each with its category: what the door would put there
        (:func:`~._aiming.envelopes_to_place`), less the one his store's rule names, which has a
        button of its own.
    """
    view = answers.view
    ruled = None if item.placement is None else item.placement.definition_id
    return tuple(sorted(
        (
            EnvelopeChoice(
                value=place_token(template_id), name=like[0], is_new=True,
                category=None if like[1] is None else view.category_label_for(like[1]),
            )
            for like, template_id in envelopes_to_place(item, answers).items()
            if template_id != ruled
        ),
        key=lambda one: (one.name.casefold(), one.category or ""),
    ))


def _reasons(review: "ReviewSet", item: "Leftover") -> "tuple[str, ...]":
    """Return why the app could not do more with one line, for what he can act on.

    Args:
        review: The pass's review.
        item: The line.

    Returns:
        A sentence each.  For a line that can be added nowhere, why, but not for one listed as
        a payment to another account of his: the heading it is under says that.  Where a
        store's rule could not be followed or was held back, that; where the search could not
        be finished, what to check first.  Items that could already be this money are not among
        them: they are asked about, by name (:attr:`Adding.already_held`).
    """
    gap = search_gap(item.line, review.declined_lines, review.bounds)
    unfinished = None if gap is None else look_first(gap)
    if isinstance(item, BarredLine):
        held_back = None if item in review.parked else item.reason
        said = (held_back, unfinished)
    else:
        placement = item.placement
        rule = None if placement is None else placement.unresolved_reason
        said = (item.withheld, rule, _held_back_or(unfinished, item))
    return tuple(sentence for sentence in said if sentence is not None)


def _held_back_or(
    unfinished: "str | None", item: "CreatableLine | RecordableInflow",
) -> "str | None":
    """Return why a store's rule was held back, else *unfinished*.

    Args:
        unfinished: What to check first where the search could not be finished.
        item: The line.

    Returns:
        The review's own sentence where a rule names a place for the line
        (:func:`~._verdict.ruled`), which an unfinished search is one reason for; ``None``
        where what held it back is items that could already be this money, since he is asked
        about those by name.
    """
    if not isinstance(item, CreatableLine) or item.verdict is None:
        return unfinished
    held, withheld = item.already_held, item.verdict.withheld
    if held is not None and withheld == held.why_it_could_double_count:
        return None
    return item.warning
