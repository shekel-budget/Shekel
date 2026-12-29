"""Which of the app's rows a bank line could be or become, priced as it sees them.

The OFFER-SET half of the matcher.  Two questions, and they are here together
because they are the same question about two acts:

* :func:`candidates_for` -- *what has this account recorded that a statement
  could be showing*, over the four subjects the app holds a cash movement
  as (:class:`~._subjects.RowKind`), each priced with its SIGNED effect on the
  account so a comparison against ``bank_statement_lines.amount`` is a
  subtraction rather than a sign negotiation;
* :func:`~._destinations.destinations_for` -- *what budget line could a
  statement line BECOME a purchase against*, which is ruling **R-FS**'s third
  shape.  **In its own module since plan step ``balance:X-bi-7b``**, when
  this one crossed the 1,000-line bound (ruling **balance:R-IR**); the seam is
  this paragraph's, and the pass still derives the two together.

**Both are ONE scope shared by the screen that offers and the door that
writes**, which is the security property ``reconcile_service`` is built on: a
row these do not return cannot be reached by crafting a request, and a row they
do return cannot be refused by the write door for being out of scope.

**What was recorded is the one reader's answer** (step#6233):
:func:`app.services.money_moved.recorded_on` names every purchase, bill's
payment and transfer's side on the account, whether or not the bank has been
seen to take it, and :func:`~._valuation.recorded_rows` builds each.  **What is
still planned is offered beside it, and each kind of plan keeps an arm because
the act differs**: matching a line to a planned bill pays the bill
(:func:`planned_rows`), and to a planned transfer pays the transfer, both sides
of it (:func:`~._transfer_sides.planned_sides`).

**The MOVEMENT is the subject of every settled match, and a row is a candidate
only while it is Projected** (plan step ``credit_card:CC-5-4a-1``, ruling
**R-CC43**).  A settled row's money is its payment (ruling **R-BAL80**: the fold
reads movements and no row), so the payment is what a statement shows and what
a match names, on WHICHEVER account it moved through: a bill on checking paid
FROM the card holds its payment on the card, and checking's statement never
shows that money.  Nothing is offered twice: a payment exists only under a plan
that has settled (step#6229), and a settled plan is no arm's.

**What is ALREADY EXPLAINED is not part of the scope, and separating the two is
what makes a batch safe** (plan step ``bank_import:X-f6a-3c-2``).  The pass reads
its offers ONCE -- 205 ms on production's copy of 2026-12-21, 3.6 s when this was
first measured -- and each act inside it asks :func:`~._claims.unexplained` for
itself, so no act is handed a record an earlier one has just matched.  A PLAN an
earlier match has paid is refused when the act naming it reads it again
(:func:`~._valuation.repriced`), and the ADDs of a press, which ask what else a
line could be, are judged on offers read again once its matches have run
(:meth:`~._scope.ReviewScope.after_the_matches`).

**What one candidate is WORTH is** :mod:`._valuation` **'s, in its own module
since plan step ``credit_card:CC-5-4a-1``**: the scope answers WHICH rows an act
may reach, the valuation what one is worth.  Pricing itself is the cash ledger's
and the settle verbs', and is not restated in either.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from app.models.transaction import Transaction
from app.services.balance_at import unpaid
from app.services.money_moved import recorded_on
from app.services.unpaid_rows import saved_rows

from ._settle_price import settle_prices
from ._subjects import CandidateRow, Candidates, RowKind
from ._transfer_sides import planned_sides
from ._valuation import recorded_rows, transaction_candidate

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.balance_at import BalanceContext


def planned_rows(
    account_ids: "Collection[int]", planned_in: "Collection[int]", ctx: "BalanceContext",
) -> "tuple[list[tuple[int, CandidateRow]], list[tuple[RowKind, int]]]":
    """Return the UNPAID bills and income on *account_ids* a statement could be showing.

    What is unpaid is the pass's one answer (:func:`~app.services.balance_at.unpaid`,
    step#5219): the owner's, in the budget the pass is priced for (a Decision on
    step#6233: a real bank line cannot be a what-if copy's bill), neither deleted nor
    cancelled.  A paid row is not in it: its money is its payment (ruling **R-CC43**),
    offered on whichever account the money moved through.  Of it, what is taken:

    * what is on one of *account_ids*, which is the statement's own
      alone for anything a line may MATCH (:func:`candidates_for`) -- a
      statement is one bank's record of one account, and matching across
      accounts would book money against a statement that never showed it.  It
      takes several because a second question needs the rows of the accounts
      this statement is NOT for (step#5197): *was this money written down on
      another account?*  Those are never candidates, and
      :func:`~._other_accounts.rows_on_other_accounts` holds them in a type of
      its own;
    * what is in one of the paychecks *planned_in*.

    An unpaid transfer is not one of these rows: it is offered as its LEG
    (:func:`~._transfer_sides.planned_sides`), keyed by the transfer.

    **What is already matched is not asked, and there is nothing to ask**: a
    match names recorded money, and an unpaid bill holds none.

    Args:
        account_ids: The accounts, each the owner's.
        planned_in: The ids of the paychecks whose plans are read, each a saved
            one of the pass's calendar.  A plan outside them is never priced, and
            pricing is what the plans cost.
        ctx: The pass, whose one :class:`~app.services.cash_ledger.AmountBasis` prices
            them (plan step X-au-j) and whose calendar gives each its window
            (:attr:`~._subjects.CandidateRow.expected_window`).

    Returns:
        ``(rows, unpriceable)``: each row beside the id of the account it is on,
        which a :class:`~._subjects.CandidateRow` does not name, and the
        ``(kind, id)`` of those the amount model could not price.  By id, both:
        none of these carries a day to be ordered by.
    """
    rows = saved_rows(
        (
            side for account_id in account_ids for side in unpaid(ctx).on(account_id)
            if side.item.paychecks.planned_for.period_id in planned_in
        ),
        Transaction,
    )
    # The arm's rows priced as ONE set (ruling#4557).
    prices = settle_prices(rows, ctx.amounts())
    placed = []
    unpriceable = []
    for txn in rows:
        amount = prices[txn.id]
        if amount is None:
            unpriceable.append((RowKind.TRANSACTION, txn.id))
            continue
        candidate = transaction_candidate(txn, ctx.calendar(), amount)
        if candidate is not None:
            placed.append((txn.account_id, candidate))
    return placed, unpriceable


def candidates_for(account_id: int, ctx: "BalanceContext") -> Candidates:
    """Return every row on *account_id* a statement could be showing.

    **The PASS is a parameter so that a review has one calendar and one set of
    prices.**  Two reads of a calendar can
    disagree inside a COMMAND, whose statements are separate snapshots: a payday
    written between them would place a line by one calendar and bound its
    candidates by another (adversarial financial review 2026-08-19).

    **It answers what the account COULD offer, and says nothing about what is
    already explained** (plan step ``bank_import:X-f6a-3c-2``), which is
    :func:`~._claims.unexplained`'s.  The split is what lets one derivation serve
    every match of a pass.

    Args:
        account_id: The cash account the statement is for.
        ctx: The review's read pass (:meth:`~._scope.ReviewScope.build`).  It says
            whose plans may be offered and in which budget, so no ``owner_id`` sits
            beside it, and it prices them once for all (plan step X-au-j, finding
            **N-309**).

    Returns:
        A :class:`~._subjects.Candidates`.  Its ``rows`` are the payments and the
        transfers' sides already recorded, oldest bank day first
        (:func:`~._valuation.recorded_rows`), then the unpaid rows by id, then
        the still-planned transfer sides by transfer, then the purchases, oldest
        bank day first -- one list rather than four, because every consumer asks
        the same question of every kind: a bank line does not know which kind its
        counterpart is.
    """
    recorded = recorded_rows(
        recorded_on((account_id,), ctx.scenario_id), ctx.calendar(),
    )
    planned, unpriceable = planned_rows(
        (account_id,), ctx.calendar().saved_by_id().keys(), ctx,
    )
    sides, unpriceable_sides = planned_sides(account_id, ctx)
    return Candidates(
        rows=[
            *(row for row in recorded if row.kind is not RowKind.PURCHASE),
            *(row for _account, row in planned),
            *sides,
            *(row for row in recorded if row.kind is RowKind.PURCHASE),
        ],
        unpriceable=(*unpriceable, *unpriceable_sides),
    )
