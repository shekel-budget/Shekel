"""Balance-at-T seam -- the charges on a card, each on the day its balance takes it in.

Step#1035, task#5609: a card's own page lists the purchases of its open cycle
(design 3.9, "the one list that is a table because it IS the statement").  The
debit twin of the money into the card its payment rule reads
(:func:`~._card_credits._recorded_credits`,
:func:`~._card_credits._planned_credits`): every movement out of the card,
recorded, planned or estimated past the last saved paycheck, off the pass's one
assembled fold, so the list and the card's balance read one set of movements on
one set of days.

**A charge is dated by the day the card's balance takes it in**, which is how
a statement's balance dates it: decided under ruling R-BAL207, measured
against the other candidate, the day its row is dated
(:func:`~._cash_plan.dated_on_a_card`).  A statement's balance is what the
card owes at the end of its closing day, less money into it dated
by then that it does not hold yet
(:meth:`~._card_payment.CardPayments.statement_closed_on`): money into the
card is dated back by its row, and money out of it never is.  So a charge
falls in the cycle whose statement holds it.  The day it was bought is held beside
that one (:attr:`CardCharge.bought_on`), because interest runs from it
(:mod:`._card_interest`), and it decides no cycle:

* a recorded charge on the day it posted
  (:attr:`~app.services.cash_ledger.CashSourceFact.settled_on`), the day the
  walk steps on.  A purchase bought Jan 3 and posted Jan 6, after a Jan 5
  close, is on the Feb 5 statement, and listed in that cycle;
* a planned one on the day it lands (ruling R-G) or, counted from its own
  date (ruling#2926), on that date (:attr:`~._cash_plan._CashPlan.held`);
* an estimated one, an occurrence past the last saved paycheck that no row
  answers yet, on the day the estimate lands it
  (:meth:`~._cash_estimate.EstimatedFlow.lands_on`): its paycheck's day for
  its date, and no earlier than tomorrow, so it is never on a statement
  already closed.

The two days part where a planned charge has no date of its own, which on a
card is an envelope's unspent budget: dated its paycheck's day, landed no
earlier than tomorrow.  $800 of Groceries on the card in the Jan 2 paycheck,
nothing spent, closed Jan 5: read Jan 8, its row is dated Jan 2, in the cycle the
Jan 5 statement closed, while the card takes it in Jan 9.  The Jan 5
statement's balance is $0.00 and the Feb 5 one's $800.00, so the list puts
it in the cycle from Jan 6, which the Feb 5 statement ends; dated by its row
it would sit in a cycle whose statement does not hold it, and be missing
from the one whose statement does.

**Past the last saved paycheck the estimated tier's charges are listed**,
decided under R-BAL207 too: the card's balance holds them (its day path on the
page draws them, :meth:`~._cash_fold.AssembledCashFold.through`), so a list
without them would leave a rise in the path no purchase explains.  The open
cycle reaches past the last saved paycheck only while the saved schedule ends
inside it, for an owner whose rolling window is off or short
(``pay_period_rolling``).

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.card_statement import CycleWindow
from app.services.cash_ledger import CashLedgerWalk
from app.services.liability_sign import owed
from app.utils.money import ZERO

from ._cash_estimate import EstimatedCashTier
from ._cash_fold import assembled_fold
from ._cash_plan import _CashPlan

if TYPE_CHECKING:
    from ._context import BalanceContext


@dataclass(frozen=True)
class CardCharge:
    """One movement out of a card, on the day its balance takes it in.

    Attributes:
        on: The day the card's balance takes it in (the module docstring).
        bought_on: The day it was made, never after :attr:`on`: a recorded
            purchase's own
            (:attr:`~app.services.cash_ledger.CashSourceFact.purchased_on`),
            which can be days before it posts.  Any other charge has the one
            day, a bill paid on the card included.
        name: What it is called: a recorded movement's own description
            (:attr:`~app.services.cash_ledger.CashSourceFact.description`), a
            planned item's name (a row's, a transfer side's label, a purchase in
            flight's), an estimated occurrence's definition's.
        owed: What it adds to what the card owes, positive, through the one
            sign flip (:func:`app.services.liability_sign.owed`).
        recorded: Whether its money is recorded as moved, a movement the walk
            holds; ``False`` for a plan item, which a card counts all the same
            (a bill on the card unmarked, a purchase nobody has seen post, an
            envelope's unspent budget), and for an estimated occurrence.
    """

    on: date
    bought_on: date
    name: str
    owed: Decimal
    recorded: bool


def _recorded_charges(walk: CashLedgerWalk) -> "list[CardCharge]":
    """Return the movements out of the card the walk records, each on its posting day.

    Args:
        walk: The card's walk.

    Returns:
        One :class:`CardCharge` per recorded movement moving the card below
        zero, in the walk's order.
    """
    return [
        CardCharge(
            on=fact.settled_on, bought_on=fact.purchased_on,
            name=fact.description, owed=owed(fact.delta), recorded=True,
        )
        for fact in walk.source_facts
        if fact.delta < ZERO
    ]


def _planned_charges(plan: _CashPlan) -> "list[CardCharge]":
    """Return the card's plan's money out of it, each on the day the balance takes it in.

    Args:
        plan: The card's plan.

    Returns:
        One :class:`CardCharge` per planned item moving the card below zero, in
        the plan's order (:attr:`~._cash_plan._CashPlan.held`).
    """
    return [
        CardCharge(
            on=held.held_from, bought_on=held.held_from,
            name=held.item.name, owed=owed(held.net), recorded=False,
        )
        for held in plan.held
        if held.net < ZERO
    ]


def _estimated_charges(
    tier: EstimatedCashTier, last_day: date, as_of: date,
) -> "list[CardCharge]":
    """Return the estimate's money out of the card attributed by *last_day*.

    Each on the day it lands, which is never before the day it is attributed
    to, so every charge landing by *last_day* is here; one landing after it
    is too, and its reader drops it.

    Args:
        tier: The card's estimated tier.
        last_day: The last day a charge can land and be read.
        as_of: The read pass's day.

    Returns:
        One :class:`CardCharge` per estimated occurrence moving the card below
        zero, in the tier's order (:meth:`~._cash_estimate.EstimatedCashTier
        .flows_through`); none while *last_day* is inside the saved schedule.
    """
    return [
        CardCharge(
            on=flow.lands_on(as_of), bought_on=flow.lands_on(as_of),
            name=flow.template.name, owed=owed(flow.signed), recorded=False,
        )
        for flow in tier.flows_through(last_day)
        if flow.signed < ZERO
    ]


def card_charges_in(
    card: Account, ctx: "BalanceContext", window: CycleWindow,
) -> "list[CardCharge]":
    """Return the charges on *card* that its balance takes in during *window*.

    Design 3.9's purchases of a cycle, recorded, planned and estimated, each
    dated as the
    statement ending *window* dates it (the module docstring): the money out
    of the card that statement's balance takes in after the one before it,
    whose other steps are money into the card and true-ups.  A refund or a
    payment is no charge.

    Args:
        card: The card, owner-checked by the caller.
        ctx: The read pass.
        window: The cycle, its close date its last day.

    Returns:
        The :class:`CardCharge` list by day: on one day the recorded, then the
        planned, then the estimated.  Empty for a cycle with none.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: Past the last saved paycheck, a definition on the
            card states no price for an occurrence in *window*
            (:meth:`~._cash_estimate.EstimatedCashTier.flows_through`).
    """
    fold = assembled_fold(card, ctx)
    charges = [
        *_recorded_charges(fold.walk),
        *_planned_charges(fold.plan),
        *_estimated_charges(fold.estimate, window.closes, ctx.as_of),
    ]
    return sorted(
        (charge for charge in charges if window.contains(charge.on)),
        key=lambda charge: charge.on,
    )
