"""Balance-at-T seam -- the charges on a card, each on the day its balance takes it in.

Step#1035, task#5609: a card's own page lists the purchases of its open cycle
(design 3.9, "the one list that is a table because it IS the statement").  The
debit twin of the money into the card its payment rule reads
(:func:`~._card_credits._recorded_credits`,
:func:`~._card_credits._planned_credits`): every movement out of the card,
recorded, planned or estimated past the last saved paycheck, off the walk, the plan
and the estimate the card's balance is folded from, so the list
(:func:`~._card_cycle_doors.card_charges_in`) and the balance read one set of
movements on one set of days.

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

* a recorded charge on the day the walk steps on
  (:meth:`~app.services.cash_ledger.CashLedgerWalk.counted_from`): the day it
  posted, or the day of a typed balance that already had it.  A purchase bought
  Jan 3 and posted Jan 6, after a Jan 5 close, is on the Feb 5 statement, and
  listed in that cycle;
* a planned one on the day it lands (ruling R-G) or, counted from its own
  date (ruling#2926), on that date (:attr:`~._cash_plan._CashPlan.held`);
* an estimated one, an occurrence past the last saved paycheck that no row
  answers yet, on the day the estimate lands it
  (:meth:`~._cash_estimate.EstimatedFlow.lands_on`): its paycheck's day for
  its date, and no earlier than tomorrow, so it is never on a statement
  already closed.

**Interest the card's records hold is on the statement it was charged on**
(step#1247's Decisions, :attr:`CardCharge.interest_for`): an entry under the card's
Interest item takes the place of the interest worked out for the last close on or before
its day (:meth:`~._card_payment_rule._CardTerms.close_charged`), and is on that statement
though its bank dated it after.  $19.94 dated Feb 6 for the Feb 5 close is on the Feb 5
statement, and no new purchase of the cycle from Feb 6.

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

from app.services.cash_ledger import CashLedgerWalk
from app.services.liability_sign import owed
from app.services.money_moved import Share
from app.utils.money import ZERO

from ._assertions import day_recorded_held
from ._card_payment_rule import _CardTerms
from ._cash_estimate import EstimatedCashTier
from ._cash_plan import _CashPlan


@dataclass(frozen=True)
class CardCharge:
    """One movement out of a card, on the day its balance takes it in.

    Attributes:
        on: The day the card's balance takes it in (the module docstring).
        bought_on: The day it was made, never after :attr:`on`: a recorded
            purchase's own (:attr:`app.services.money_moved.Share.happened`),
            which can be days before it posts.  Any other charge has the one
            day, a bill paid on the card included: its record keeps the day its
            line posted, so one a typed balance had already was made by that
            balance's day (:func:`recorded_charges`).
        name: What it is called: a recorded movement's own description
            (:attr:`app.services.money_moved.Share.name`), a
            planned item's name (a row's, a transfer side's label, a purchase in
            flight's), an estimated occurrence's definition's.
        owed: What it adds to what the card owes, positive, through the one
            sign flip (:func:`app.services.liability_sign.owed`).
        posted_on: The day its record says the card posted it, for money recorded as
            moved, a movement the walk holds: the card's own line's, or until one the
            day a tick or the owner gave.  ``None`` for a plan item, which a card counts
            all the same (a bill on the card unmarked, a purchase nobody has seen
            post, an envelope's unspent budget), and for an estimated occurrence.
        interest_for: The close it is the interest of
            (:meth:`~._card_payment_rule._CardTerms.close_charged`); ``None`` for
            anything else charged.
        held_on: For interest alone, the day of the first balance typed for the card
            that holds it (:func:`~._assertions.day_recorded_held`); ``None`` with
            none, as for one no statement has shown.
    """

    on: date
    bought_on: date
    name: str
    owed: Decimal
    posted_on: "date | None" = None
    interest_for: "date | None" = None
    held_on: "date | None" = None

    @property
    def recorded(self) -> bool:
        """Whether its money is recorded as moved: :attr:`posted_on` has a day."""
        return self.posted_on is not None

    @property
    def listed_on(self) -> date:
        """The day the card's page lists it on: the day it posted, or :attr:`on` until then.

        One bought Jan 18, ticked in the balance typed for Jan 20 and posted Jan 22 is
        listed Jan 22, as the card's own page has it, and counts from Jan 20.
        """
        return self.on if self.posted_on is None else self.posted_on

    @property
    def counted_on(self) -> date:
        """The day whose cycle's statement holds it: :attr:`on`, or the close before it."""
        if self.interest_for is None:
            return self.on
        return min(self.on, self.interest_for)

    def owed_before_it_is_held(self, day: date) -> bool:
        """Return whether the card owes it at the end of *day*, its running total not yet.

        Interest alone, from the close it is for to the day the balance takes it in.
        """
        return self.interest_for is not None and self.interest_for <= day < self.on


def recorded_charges(walk: CashLedgerWalk, terms: _CardTerms) -> "list[CardCharge]":
    """Return the movements out of the card the walk records, each on the day it counts from.

    The day the card's balance counts it from
    (:meth:`~app.services.cash_ledger.CashLedgerWalk.counted_from`), as the money coming in
    is dated (:mod:`._card_credits`): the day it posted, or the day of the typed balance
    that already had it, where its line posted later (step#6891).  By its posting day
    alone, $19.94 of interest ticked in the $819.94 typed for Feb 10, its line on Feb 14,
    was asked for twice by a payment on Feb 13.  Which close it is the interest of is asked
    of the day it posted.

    **It was bought by then too.**  A payment's own day is its bank day (ruling
    **R-BAL39**), so $5,500.00 ticked in the balance typed for Feb 3, its line on Feb 6,
    says it was made on the 6th.  A balance that had it says it was made by the 3rd, and
    interest runs from there: nothing would for the statement that closed Feb 5.

    Args:
        walk: The card's walk.
        terms: Its terms and records, which say what is interest, and of which close.

    Returns:
        One :class:`CardCharge` per recorded movement moving the card below
        zero, in the walk's order.
    """
    charges = []
    for share in walk.moved:
        if share.amount < ZERO:
            posted_on = share.side.bank_day.civil
            counted_from = walk.counted_from(share.side)
            closes = terms.close_charged(share.plan, posted_on)
            charges.append(CardCharge(
                on=counted_from, bought_on=min(share.happened.day, counted_from),
                name=share.name, owed=owed(share.amount), posted_on=posted_on,
                interest_for=closes,
                held_on=None if closes is None else day_recorded_held(walk, share),
            ))
    return charges


def planned_charges(plan: _CashPlan, terms: _CardTerms) -> "list[CardCharge]":
    """Return the card's plan's money out of it, each on the day the balance takes it in.

    Args:
        plan: The card's plan.
        terms: Its terms and records, which say what is interest, and of which close:
            an entry under its Interest item is in the plan where the owner cleared the
            posting day it is recorded with (:func:`app.services.entry_service._details
            .charged_on`).

    Returns:
        One :class:`CardCharge` per planned item moving the card below zero, in
        the plan's order (:attr:`~._cash_plan._CashPlan.held`).
    """
    return [
        CardCharge(
            on=held.held_from, bought_on=held.held_from,
            name=held.item.name, owed=owed(held.net),
            interest_for=(
                terms.close_charged(held.item.plan, held.held_from)
                if isinstance(held.item, Share) else None
            ),
        )
        for held in plan.held
        if held.net < ZERO
    ]


def estimated_charges(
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
            name=flow.template.name, owed=owed(flow.signed),
        )
        for flow in tier.flows_through(last_day)
        if flow.signed < ZERO
    ]
