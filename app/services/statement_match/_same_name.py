"""A charge that would start a new item under the name of one of his bills (step#8039).

Electric is planned at ``$120.00`` and the bank took ``$70.00``, which paid it.  A later charge
put in *a new envelope called Electric* could be more of that bill, or something extra its owner
means to keep apart.  Recorded without asking, it comes out of Unplanned either way, and a bill
taken in two charges then reads as money nobody planned.

**So the ADD door asks, and the page draws the question** (:func:`bills_of_its_name`): one reader,
so a press that is refused here comes back with something to answer it by.  What he says travels
back as the bills the charge is no part of (:attr:`~._creations.PurchaseCreation.no_part_of`).

**A bill the bank has not shown yet is asked about as money he already has**
(:func:`~._already_held.already_held`, which is told the same name, :func:`new_items_name`): the
charge is matched to it, and the next one is then the rest of it.  Both charges can come in one
file, and either can be answered first, so each of the two questions begins where the other ends:
here every payment of the bill has its bank line, and there one has none.

**However the new item is asked for** (a recorded Decision): typed, picked from *Another
envelope*, or put there by a store's rule.  At import nobody is there to answer, so the line
waits.  An envelope the paycheck already has is not asked about: pressing it names it.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from app.utils.names import name_key

from ._bills import PaidBill, TakenBill, bills_paid_near, taken_bills
from ._creations import PurchaseCreation
from ._sign import is_inflow

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.models.statement_import import BankStatementLine

    from ._creations import LineToAdd
    from ._offers import BankLine
    from ._reads import ReviewSet
    from ._rules import RuleView
    from ._scope import ReviewScope


def bills_of_its_name(
    creation: PurchaseCreation, line: BankLine | BankStatementLine,
    scope: ReviewScope, view: RuleView,
) -> tuple[PaidBill, ...]:
    """Return the paid bills a charge could be part of whose name its new item would have.

    Args:
        creation: The ADD **as submitted**: one that has been aimed
            (:func:`~._aiming.aimed`) may name an envelope its owner never picked.
        line: The bank line it records.
        scope: The pass.
        view: What its owner's envelopes are called.

    Returns:
        Each bill that takes the charge (:meth:`~._bills.PaidBill.refusal`), less those its
        owner has said the charge is no part of.  None for a refund, which is no part of what
        a bill cost, and none for an ADD that starts no item.
    """
    name = new_items_name(creation, line, view)
    if name is None:
        return ()
    return tuple(
        paid for paid in bills_paid_near((line.posted_on, line.posted_on), scope)
        if name_key(paid.bill.name) == name_key(name)
        and paid.bill.id not in creation.no_part_of
        and paid.refusal(scope.account_id, line.posted_on) is None
    )


def asked_again(
    scope: ReviewScope, review: ReviewSet,
    refused: Iterable[LineToAdd],
) -> dict[int, tuple[TakenBill, ...]]:
    """Return the bills each refused ADD is asked about, for its line drawn again.

    Args:
        scope: The pass.
        review: Its review.
        refused: The ADDs the last press submitted and the doors refused.

    Returns:
        ``{line id: the bills}``, as a page lists them.  A line asked about none is absent.
    """
    asked = {}
    for add in refused:
        item = review.creatable_line(add.line_id)
        if item is None or not isinstance(add, PurchaseCreation):
            continue
        bills = bills_of_its_name(add, item.line, scope, review.answers.view)
        if bills:
            asked[add.line_id] = tuple(taken for _paid, taken in taken_bills(bills, scope))
    return asked


def new_items_name(
    creation: PurchaseCreation, line: BankLine | BankStatementLine, view: RuleView,
) -> str | None:
    """Return what the item a charge's ADD asks to start would be called.

    Args:
        creation: The ADD, **as submitted**: one that has been aimed (:func:`~._aiming.aimed`)
            may name an envelope its owner never picked.
        line: The bank line it records.
        view: What its owner's envelopes are called.

    Returns:
        The name typed, or that of the envelope to put in the paycheck; ``None`` for an
        envelope the paycheck has, for a card's own charge, for a name left blank, which
        the door refuses for itself, and for a refund, which is no part of what a bill cost.
    """
    if is_inflow(line.amount):
        return None
    if creation.new_envelope is not None:
        return creation.new_envelope.name
    if creation.template_id is not None:
        return view.template_names.get(creation.template_id)
    return None
