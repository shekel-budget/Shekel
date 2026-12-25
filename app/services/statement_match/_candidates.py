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

from sqlalchemy.orm import joinedload, selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app.services.money_moved import recorded_on
from app.utils.balance_predicates import (
    balance_contributing_clause,
    is_projected_clause,
)

from ._settle_price import settle_prices
from ._subjects import CandidateRow, Candidates, RowKind
from ._transfer_sides import planned_sides
from ._valuation import recorded_rows, transaction_candidate

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.cash_ledger import AmountBasis
    from app.services.pay_calendar import PayCalendar


def planned_rows(
    account_ids: "Collection[int]", planned_in: "Collection[int]",
    calendar: "PayCalendar", basis: "AmountBasis",
) -> "tuple[list[tuple[int, CandidateRow]], list[tuple[RowKind, int]]]":
    """Return the PROJECTED transactions on *account_ids* a statement could be showing.

    Scope, and every clause is load-bearing:

    * the row is on one of *account_ids*, which is the statement's own
      alone for anything a line may MATCH (:func:`candidates_for`) -- a
      statement is one bank's record of one account, and matching across
      accounts would book money against a statement that never showed it.  It
      takes several because a second question needs the rows of the accounts
      this statement is NOT for (step#5197): *was this money written down on
      another account?*  Those are never candidates, and
      :func:`~._other_accounts.rows_on_other_accounts` holds them in a type of
      its own;
    * it is in the BUDGET the pass is priced for (a Decision on step#6233): a
      real bank line cannot be a what-if copy's bill;
    * it is PROJECTED (plan step ``credit_card:CC-5-4a-1``, ruling
      **R-CC43**): a settled row's money is its payment, offered on whichever
      account the money moved through, so the row itself is a candidate only
      while nothing has moved yet;
    * it CONTRIBUTES to a balance and is not soft-deleted
      (:func:`~app.utils.balance_predicates.balance_contributing_clause`) -- a
      Cancelled row is not money this account moved, and it is the
      shared gate every cash reader here narrows with rather than a filter
      written again;
    * its pay period is one of *planned_in*, every one of them the OWNER'S --
      ownership, reached through the paycheck; ``C13-b`` REFUSED
      ``Transaction.user_id`` here.  **The ids come from the CALENDAR rather
      than from a correlated subquery on ``pay_periods.user_id``, and that is
      what makes the window lookup below total**: a row this query returns
      names a period the calendar was built from, so
      :meth:`~app.services.pay_calendar.PayCalendar.period_by_id` cannot answer
      ``None`` for it, whatever was committed between the two reads.

    A still-planned transfer is not one of these rows: it is offered as its LEG
    (:func:`~._transfer_sides.planned_sides`), keyed by the transfer.

    **What is already matched is not a clause, and there is nothing to ask**: a
    match names recorded money, and a Projected row holds none.

    Args:
        account_ids: The accounts, each the owner's.
        planned_in: The ids of the paychecks whose plans are read, each a saved
            one of *calendar*
            (:meth:`~app.services.pay_calendar.PayCalendar.saved_by_id`).  It
            bounds the query, so a plan outside it is never priced, and pricing
            is what the plans cost.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`,
            which each row's window is read from
            (:attr:`~._subjects.CandidateRow.expected_window`).
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`,
            threaded (plan step X-au-j): one derivation the whole pass shares,
            resolved once and never rebuilt under it.

    Returns:
        ``(rows, unpriceable)``: each row beside the id of the account it is on,
        which a :class:`~._subjects.CandidateRow` does not name, and the
        ``(kind, id)`` of those the amount model could not price.  By id, both:
        the proposals a screen shows must not depend on what the planner
        happened to return, and none of these carries a day to be ordered by.
    """
    rows = (
        db.session.query(Transaction)
        .options(
            selectinload(Transaction.entries),
            joinedload(Transaction.template),
        )
        .filter(
            Transaction.account_id.in_(account_ids),
            Transaction.scenario_id == basis.scenario_id,
            is_projected_clause(Transaction),
            balance_contributing_clause(),
            Transaction.pay_period_id.in_(planned_in),
        )
        .order_by(Transaction.id)
        .all()
    )
    # The arm's rows priced as ONE set (ruling#4557).
    prices = settle_prices(rows, basis)
    placed = []
    unpriceable = []
    for txn in rows:
        amount = prices[txn.id]
        if amount is None:
            unpriceable.append((RowKind.TRANSACTION, txn.id))
            continue
        candidate = transaction_candidate(txn, calendar, amount)
        if candidate is not None:
            placed.append((txn.account_id, candidate))
    return placed, unpriceable


def candidates_for(
    account_id: int, calendar: "PayCalendar", basis: "AmountBasis",
) -> Candidates:
    """Return every row on *account_id* a statement could be showing.

    **The CALENDAR and the BASIS are parameters so that a pass has one of each.**
    A read pass holds one calendar and every producer under it takes it, exactly
    as a balance pass threads its ``BalanceContext``.  Two reads of it can
    disagree inside a COMMAND, whose statements are separate snapshots: a payday
    written between them would place a line by one calendar and bound its
    candidates by another (adversarial financial review 2026-08-19).

    **It answers what the account COULD offer, and says nothing about what is
    already explained** (plan step ``bank_import:X-f6a-3c-2``), which is
    :func:`~._claims.unexplained`'s.  The split is what lets one derivation serve
    every match of a pass.

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's
            :class:`~app.services.pay_calendar.PayCalendar`, built by the read
            pass.  **It IS the ownership scope of the plans**, which is why no
            ``owner_id`` sits beside it: the periods it carries are exactly that
            owner's, so a second parameter naming the owner would be a second
            statement of whose rows may be offered and the two could disagree.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`, built
            by :meth:`~._scope.ReviewScope.build` (plan step X-au-j, finding
            **N-309**), which prices the plans and says whose budget they, and
            the plans the recorded money belongs to, are in.

    Returns:
        A :class:`~._subjects.Candidates`.  Its ``rows`` are the payments and the
        transfers' sides already recorded, oldest bank day first
        (:func:`~._valuation.recorded_rows`), then the Projected rows by id, then
        the still-planned transfer sides by transfer, then the purchases, oldest
        bank day first -- one list rather than four, because every consumer asks
        the same question of every kind: a bank line does not know which kind its
        counterpart is.
    """
    recorded = recorded_rows(
        recorded_on((account_id,), basis.scenario_id), calendar,
    )
    planned, unpriceable = planned_rows(
        (account_id,), calendar.saved_by_id().keys(), calendar, basis,
    )
    sides, unpriceable_sides = planned_sides(account_id, calendar, basis)
    return Candidates(
        rows=[
            *(row for row in recorded if row.kind is not RowKind.PURCHASE),
            *(row for _account, row in planned),
            *sides,
            *(row for row in recorded if row.kind is RowKind.PURCHASE),
        ],
        unpriceable=(*unpriceable, *unpriceable_sides),
    )
