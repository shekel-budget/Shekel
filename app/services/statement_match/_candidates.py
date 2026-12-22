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

**The three arms over the owner's rows read a SET of accounts**
(:func:`read_rows`, step#5197), because a second question needs the rows of
the accounts this statement is NOT for: *was this money written down on
another account?*  Those rows are never candidates, so
:func:`~._other_accounts.rows_on_other_accounts` reads them through the same
arms into a type of its own, and :func:`candidates_for` asks for one account.

**What is ALREADY SPOKEN FOR is not part of that scope, and separating the two
is what makes a batch safe** (plan step ``bank_import:X-f6a-3c-2``).  These two
producers answer what an account COULD offer, which does not change while a
review pass runs; :func:`~._claims.matched_subjects` answers what a match has already
claimed, which is exactly what the pass changes.  So the pass derives the offer
sets ONCE -- 205 ms on production's copy of 2026-12-21, 3.6 s when this was
first measured -- and every act inside it re-reads the claims for itself and
narrows through :func:`~._claims.unmatched_rows`
(and the destinations through ``_destinations.current_destinations``, which
re-asks the rows themselves).  Stating the narrowing once, outside the
producers, is what stops a snapshot offering a row an earlier item in the same
pass has just matched.

**The MOVEMENT is the subject of every settled match, and a row is a
candidate only while it is Projected** (plan step ``credit_card:CC-5-4a-1``,
ruling **R-CC43**, developer 2026-09-21).  A settled row's money is its
covering movement (ruling **R-BAL80**: the fold reads movements and no row),
so the movement is what a statement shows and what a match names -- on
WHICHEVER account the movement is on, which since ``credit_card:CC-5-3`` may
be another account than the row's (a bill on checking paid FROM the card
holds its movement on the card).  Offering the ROW for it, as this module did
through ``CC-5-3``, left such a bill with no subject anywhere: the member key
held a row member to the row's account, and checking's statement never
shows the money.  So :func:`_settlement_candidates` offers every covering movement on
the screen's account, :func:`_transaction_candidates` offers only the
Projected rows, and the two arms PARTITION on one predicate
(:func:`~._valuation.row_is_offered_here`): a Projected row is offered as itself on its
own account, and its kept movement -- a reverted row's, un-dated (ruling
**R-CC42**) -- is offered where the row is not.  **Since plan step
``credit_card:CC-5-4a-5`` (leaf 5c-2a, ruling R-CC137) a Projected row whose
kept payment is on ANOTHER account is not offered as itself either**: its
payment is the payment's account's subject (offered there while no act
names it), and the row's own screen names it instead
(:class:`~._subjects.HeldElsewhere`) unless it is worth ``0.00`` or cannot
be priced.  Two guards each keep a match from MOVING a payment between
accounts: withholding the row (no offered member reaches the settle with
a payment elsewhere), and :func:`~._moving._apply_day` naming no tender --
the structural one, which no test can grade while the first stands,
since nothing offered reaches it.  Withholding is also what makes a stale
page refused by name ("no longer available") rather than by the version
check, and a fresh accept never fail after its own settle.  Every accepted act therefore
names movements: the acts recorded before this step named rows until plan
step ``credit_card:CC-5-4a-2`` re-keyed each onto its row's covering movement
and dropped the row column (ruling **R-CC45**, migration ``2eabfa596ee0``).

**A still-planned TRANSFER is offered as its LEG, and a paid one's side as its
leg's covering movement** (leaf ``balance:X-bi-6-4c-1``, rulings **R-BAL87**,
**R-BAL106**, **R-BAL159**): :func:`~._transfer_sides._leg_candidates` offers
each Projected transfer's side on this account from
``transfer_legs.offerable_transfer_legs`` (keyed by the transfer on this
screen), and :func:`~._transfer_sides._leg_settlement_candidates` each paid
side's movement from ``transfer_legs.recorded_transfer_legs`` -- the
owner, live, status and period clauses read off the TRANSFER in both.  Through
leaf ``X-bi-6-4c-2`` a transfer was offered as its SHADOW row on this account,
a TRANSACTION, and its paid side as the shadow's movement joined to the shadow,
which ``X-bi-6-4d`` -- deleting the shadows -- would have left offering
nothing; the two row arms' ``transfer_id IS NULL`` went with the column at plan
step ``balance:X-bi-6-5``.  The two leg arms partition by the transfer's
status, which the status-band rule (:mod:`app.side_band_infrastructure`) makes
the movement's too: a side is a LEG while its transfer is Projected, and its
DATED movement is the subject once the transfer has settled (ruling
**R-BAL80**).  (The leg arm asked the movement as well, ruling **R-BAL79**,
until plan step ``balance:X-bi-6-5``'s third leaf.)  Where the row arms offer
an un-dated kept movement (a row reverted after a settle from another
account, ruling **R-CC42**), the leg arms offer none: under a Paid or Received transfer that
record is a state the database refuses, and an Apply of it would date it on
the wrong day (:func:`~._valuation.leg_settlement_candidate`).

**What one candidate is WORTH is** :mod:`._valuation` **'s, in its own module
since plan step ``credit_card:CC-5-4a-1``** (this one crossed the 1,000-line
bound, ruling **balance:R-IR**; the seam is by subject, the one
:func:`~._valuation.repriced` had always stated -- the scope answers WHICH
rows an act may reach, the valuation what one is WORTH).  The five arms here
decide which rows exist and may be offered and build each through that
module's one constructor per kind (a LEG's in :mod:`._leg_valuation`); pricing
is the cash ledger's and the settle verbs', and is not restated in either.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy.orm import contains_eager, joinedload, selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import cash_ledger, status_seam
from app.utils.balance_predicates import (
    balance_contributing_clause,
    is_projected_clause,
)

from ._settle_price import settle_prices
from ._subjects import CandidateRow, Candidates, HeldElsewhere, RowKind
from ._transfer_sides import transfer_sides
from ._valuation import (
    held_elsewhere_of,
    purchase_candidate,
    settlement_candidate,
    settlement_prices,
    transaction_candidate,
)

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from decimal import Decimal

    from app.services.pay_calendar import PayCalendar


#: One row and the id of the account it is on, as :func:`read_rows` hands it
#: back: the arms read several accounts at once and a
#: :class:`~._subjects.CandidateRow` names none.
Placed = tuple[int, CandidateRow]

#: The payment of a row its own account's screen withholds, and its price or
#: ``None`` (:attr:`RowsRead.withheld`).
Withheld = tuple[TransactionEntry, "Decimal | None"]


@dataclass(frozen=True)
class RowReach:
    """Whose rows :func:`read_rows` reads, and in which paychecks (step#5197).

    Attributes:
        account_ids: The accounts, each the owner's.  A row is on the account
            its MONEY is on: a movement's own, and a Projected row's.
        period_ids: The owner's saved pay-period ids, which are every arm's
            ownership scope.
        planned_in: The ids of the paychecks whose PLANS are read: a row still
            Projected, and the payment a reopened row kept, which has no day.
            Money recorded as moved is read in every one of
            :attr:`period_ids`.  It bounds the query, so a plan outside it is
            never priced, and pricing is what the plans cost.
    """

    account_ids: "Collection[int]"
    period_ids: "Collection[int]"
    planned_in: "Collection[int]"


@dataclass(frozen=True)
class RowsRead:
    """What the three arms found on the accounts of one :class:`RowReach`.

    Attributes:
        settlements: Each row's payment on one of the accounts, by recorded
            day (:func:`_by_recorded_day`).
        transactions: Each Projected row on one of them, by id, but for the
            :attr:`withheld` ones.
        purchases: Each purchase on one of them, by recorded day.
        unpriceable: The ``(kind, id)`` of the payments and Projected rows the
            amount model could not price.
        withheld: Each Projected row's payment that is recorded on another
            account than the row, with its price or ``None``: not a candidate
            on the row's account (ruling **R-CC137**), and read as a
            settlement on its own.
    """

    settlements: "list[Placed]"
    transactions: "list[Placed]"
    purchases: "list[Placed]"
    unpriceable: "list[tuple[RowKind, int]]"
    withheld: "list[Withheld]"


def _transaction_candidates(
    reach: RowReach, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis",
) -> "tuple[list[Placed], list[tuple[RowKind, int]], list[Withheld]]":
    """Return the PROJECTED transactions on *reach*'s accounts a statement could be showing.

    Scope, and every clause is load-bearing:

    * the row is on one of *reach*'s accounts, which is the statement's own
      alone for anything a line may MATCH (:func:`candidates_for`) -- a
      statement is one bank's record of one account, and matching across
      accounts would book money against a statement that never showed it;
    * it is PROJECTED (plan step ``credit_card:CC-5-4a-1``, ruling
      **R-CC43**): a settled row's money is its covering movement, offered by
      :func:`_settlement_candidates` on whichever account the money moved
      through, so the row itself is a candidate only while nothing has moved
      yet.  This clause and the account clause above it are the two halves
      of the partition :func:`~._valuation.row_is_offered_here` states in
      Python;
    * it CONTRIBUTES to a balance and is not soft-deleted
      (:func:`~app.utils.balance_predicates.balance_contributing_clause`) -- a
      Credit or Cancelled row is not money this account moved, and it is the
      shared gate every cash reader here narrows with rather than a filter
      written again;
    * its pay period is one of *reach*'s :attr:`~RowReach.planned_in`, every
      one of them the OWNER'S -- ownership, reached through the
      paycheck; ``C13-b`` REFUSED ``Transaction.user_id`` here.  **The
      ids come from the CALENDAR rather than from a correlated subquery on
      ``pay_periods.user_id``, and that is what makes the window lookup below
      total**: a row this query returns names a period the calendar was built
      from, so :meth:`~app.services.pay_calendar.PayCalendar.period_by_id`
      cannot answer ``None`` for it.  Inside a COMMAND -- the three POST doors
      that build a scope -- the two reads are separate snapshots under READ
      COMMITTED, so a concurrent period INSERT between them is expressible,
      and scoping by the calendar's own ids means the query simply does not
      ask about a period the calendar has not got rather than returning a row
      nothing here can date.  **Plan step balance:X-i3 makes that
      inexpressible inside a QUERY and takes nothing away from this clause**,
      because the clause is ALSO the OWNERSHIP scope this bullet opens with:
      it is what keeps another owner's rows out of the answer, which holds for
      every request kind and for every CLI caller;
    * a still-planned transfer is not one of these rows: it is offered as
      its LEG by :func:`~._transfer_sides._leg_candidates`, keyed by the
      transfer, whose owner, live, status and period clauses read off the
      TRANSFER
      (``transfer_legs.offerable_transfer_legs``).  Until leaf
      ``balance:X-bi-6-4c-1`` its shadow was offered here, behind a clause
      admitting it only while its parent transfer stood
      (``_parent_transfer_stands``, the parent clause
      ``offerable_transfer_legs`` now carries), and a ``transfer_id IS NULL``
      clause kept it out from then until the column went at plan step
      ``balance:X-bi-6-5``;
    * its payment is NOT recorded on another account (plan step
      ``credit_card:CC-5-4a-5``, leaf 5c-2a, ruling **R-CC137**, developer
      2026-10-04: *"Checking's statement screen does not offer Hotel while
      its payment is recorded on the Visa (the reconcile panel's test,
      R-CC126), and says so on that screen"*).  A reopened bill planned here
      whose kept payment is on the card is offered on the CARD's screen
      (:func:`_settlement_candidates`), and matching it here would have moved
      that payment onto this account; the matcher names no tender since that
      leaf (``_moving._apply_day``), so 'Paid from' is the one door that moves
      a bill's payment between accounts.  **Split rather than filtered**:
      the clause (``status_seam.payment_recorded_elsewhere_clause``, the
      reconcile panel's own) is SELECTED beside each row, and the payment of
      a row it holds for is returned apart, for the row's own screen to say
      (:func:`_said_of_the_withheld`, ruling **R-CC140**) -- one query, one
      spelling, and nothing left silent.  It is priced as its PAYMENT is on
      the payment's own screen (ruling **R-CC139**).

    **What is ALREADY MATCHED is NOT a clause here** (plan step
    ``bank_import:X-f6a-3c-2``); it is :func:`~._claims.unmatched_rows`, applied by each
    caller against the claims that caller read.  It used to be a filter in this
    loop, which is correct for a producer called once per act and wrong for one
    called once per PASS: a row matched by the pass's third item would still
    have been offered to its fourth.

    Not scoped by ``scenario_id``, for the same reason
    ``reconcile_service._rows.outstanding_scope`` is not: Phase 1 is
    baseline-only, so ``account_id`` fully isolates the set today, and when
    what-if scenarios land every arm must thread an operating scenario.

    Args:
        reach: Whose rows, and in which paychecks (:class:`RowReach`).  Its
            period ids are the saved ones of *calendar*
            (:meth:`~app.services.pay_calendar.PayCalendar.saved_by_id`),
            resolved ONCE by the caller and threaded rather than re-derived
            per arm.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`,
            which each unsettled row's window is read from
            (:attr:`~._subjects.CandidateRow.expected_window`).  The DERIVED
            span, never ``pay_periods.end_date``: that column is a stored copy
            of a derivable fact and plan step ``pay_calendar:C4-c`` dropped it.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`,
            threaded for exactly the reason those period ids are (plan
            step X-au-j): one derivation the whole pass shares, resolved once
            and never rebuilt under it.

    Returns:
        ``(rows, unpriceable, withheld)``, each as :class:`RowsRead` states
        it.  By id, every one: every row
        here is Projected and carries no day, so the id is the whole of the
        deterministic order the settled arm sorts its days ahead of; the
        proposals a screen shows must not depend on what the planner happened
        to return.
    """
    rows = (
        db.session.query(
            Transaction,
            status_seam.payment_recorded_elsewhere_clause(),
        )
        .options(
            selectinload(Transaction.entries),
            joinedload(Transaction.template),
        )
        .filter(
            Transaction.account_id.in_(reach.account_ids),
            is_projected_clause(Transaction),
            balance_contributing_clause(),
            Transaction.pay_period_id.in_(reach.planned_in),
        )
        .order_by(Transaction.id)
        .all()
    )
    placed = []
    unpriceable = []
    withheld = []
    for txn, payment, amount in _priced_rows(rows, basis):
        if payment is not None:
            withheld.append((payment, amount))
        elif amount is None:
            unpriceable.append((RowKind.TRANSACTION, txn.id))
        else:
            candidate = transaction_candidate(txn, calendar, amount)
            if candidate is not None:
                placed.append((txn.account_id, candidate))
    return placed, unpriceable, withheld


def _priced_rows(
    rows: "list[tuple[Transaction, bool]]", basis: "cash_ledger.AmountBasis",
) -> "list[tuple[Transaction, TransactionEntry | None, Decimal | None]]":
    """Return each row of :func:`_transaction_candidates` with its held payment and price.

    The arm's two halves, each priced as ONE set (ruling#4557), a
    refused item ``None`` alone: a row offered as itself at what its settle
    books (:func:`~._settle_price.settle_prices`), and a row whose payment
    is recorded on another account as that payment, priced as the
    payment's own screen prices it (ruling **R-CC139**,
    :func:`~._valuation.settlement_prices`).

    Args:
        rows: The arm's ``(row, payment recorded elsewhere)`` pairs, in
            order, each row's entries loaded.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`.

    Returns:
        ``(row, its payment or None, price or None)`` per row, in order: the
        payment is the row's one covering movement where it is recorded on
        another account (``uq_transaction_entries_one_settlement_record``).
    """
    payments = {}
    for txn, recorded_elsewhere in rows:
        if recorded_elsewhere:
            (payments[txn.id],) = txn.covering_movements
    prices = settle_prices(
        [txn for txn, _held in rows if txn.id not in payments], basis,
    )
    payment_prices = settlement_prices(payments.values(), basis)
    return [
        (txn, payments[txn.id], payment_prices[payments[txn.id].id])
        if txn.id in payments else (txn, None, prices[txn.id])
        for txn, _held in rows
    ]


def _settlement_candidates(
    reach: RowReach, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis",
) -> "tuple[list[Placed], list[tuple[RowKind, int]]]":
    """Return the ROWS' covering movements on *reach*'s accounts a statement could be showing.

    **The settled subject's arm** (plan step ``credit_card:CC-5-4a-1``,
    ruling **R-CC43**): a settled row's money IS its covering movement
    (ruling **R-BAL80**), on the account the money moved through -- the
    row's own for every settle through ``credit_card:CC-5-2``, and since
    ``CC-5-3`` the TENDER the door named, which for a bill charged to the
    card is the card.  Offering the row for it (the shape through
    ``CC-5-3``) put the subject on the row's account, where a card-paid
    bill's money never was and a member naming the row could not be written
    for the card's statement.

    Scope, each clause load-bearing:

    * the MOVEMENT is on one of *reach*'s accounts
      (``TransactionEntry.account_id``, ruling **R-BAL75**) -- the one clause
      that differs from the row arm's, and the whole point;
    * it is a covering movement (:func:`status_seam.covering_clause`) --
      the seam's mirror of the row's record, never a person's purchase, which
      :func:`_purchase_candidates` offers on its own terms;
    * its ROW is NOT a candidate as a row on the MOVEMENT's account: the
      complement of
      :func:`_transaction_candidates`' first two clauses, so a Projected row
      on that account is offered once, as itself, and its kept movement (a
      reverted row's, ruling **R-CC42**) is offered only where the row is
      not -- :func:`~._valuation.row_is_offered_here` is the same partition
      in Python, re-asked by :func:`~._valuation.repriced`;
    * its row CONTRIBUTES and is not soft-deleted and sits in one of the
      OWNER's saved periods -- the row arm's clauses, applied to the parent
      for the same reasons;
    * where NO day is recorded for it, a reopened row's, it is a plan again
      and its paycheck is one of :attr:`~RowReach.planned_in`;
    * its parent is a ROW, by the join on ``transaction_id``: a paid
      transfer's side is offered by
      :func:`~._transfer_sides._leg_settlement_candidates` as its
      LEG's record (leaf ``balance:X-bi-6-4c-1``), the transfer's clauses
      read off the transfer, where this arm joined the movement to its shadow
      row until that leaf.

    **What is ALREADY MATCHED is NOT a clause here**; see
    :func:`_transaction_candidates` for why it moved to :func:`~._claims.unmatched_rows`.

    Args:
        reach: Whose rows, and in which paychecks (:class:`RowReach`).
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`, for
            the un-dated arm of :func:`~._valuation.settlement_prices`.

    Returns:
        ``(payments, unpriceable)``, each as :class:`RowsRead` states it, the
        second naming the movements whose ROW the amount model could not price
        a re-settle for.
    """
    rows = (
        db.session.query(TransactionEntry)
        .join(TransactionEntry.transaction)
        .options(
            contains_eager(TransactionEntry.transaction)
            .selectinload(Transaction.entries),
            contains_eager(TransactionEntry.transaction)
            .joinedload(Transaction.template),
            contains_eager(TransactionEntry.transaction)
            .joinedload(Transaction.account),
        )
        .filter(
            TransactionEntry.account_id.in_(reach.account_ids),
            status_seam.covering_clause(),
            ~db.and_(
                is_projected_clause(Transaction),
                Transaction.account_id == TransactionEntry.account_id,
            ),
            balance_contributing_clause(),
            Transaction.pay_period_id.in_(reach.period_ids),
            db.or_(
                TransactionEntry.settled_on.isnot(None),
                Transaction.pay_period_id.in_(reach.planned_in),
            ),
        )
        .all()
    )
    # The arm's movements priced as ONE set (ruling#4557).
    prices = settlement_prices(rows, basis)
    placed = []
    unpriceable = []
    for entry in rows:
        amount = prices[entry.id]
        if amount is None:
            unpriceable.append((RowKind.SETTLEMENT, entry.id))
            continue
        candidate = settlement_candidate(
            entry, calendar, amount, entry.account_id,
        )
        if candidate is not None:
            placed.append((entry.account_id, candidate))
    return sorted(placed, key=_placed_by_recorded_day), unpriceable


def _placed_by_recorded_day(placed: Placed):
    """Return :func:`_by_recorded_day`'s sort key for a row carried with its account."""
    return _by_recorded_day(placed[1])


def _by_recorded_day(row: CandidateRow):
    """Return the settled arms' sort key: oldest recorded day first, undated last.

    The movement's id breaks ties.  ONE order for a row's payments and a
    leg's, which :func:`candidates_for` sorts TOGETHER (leaf
    ``balance:X-bi-6-4c-1``) -- until that leaf both were one arm's, a
    shadow's movement joined to its shadow, and a movement's id is the same
    either way, so the settled rows keep the order they had.
    """
    return (row.settled_on is None, row.settled_on, row.row_id)


def _purchase_candidates(
    reach: RowReach, calendar: "PayCalendar",
) -> "list[Placed]":
    """Return the purchases on *reach*'s accounts a statement could be showing.

    A purchase is a cash movement of its OWN since plan step
    ``balance:X-f3b``, so the bank shows it as a line in its own right -- which
    is what makes the 267 card-swipe lines on the developer's own statement
    matchable at all.

    Two clauses beyond the account and the owner:

    * NOT a card purchase.  A card purchase never touches this account -- it
      leaves later through its own CC Payback sibling -- so a checking
      statement cannot be showing one.  It is the same clause
      ``ck_transaction_entries_card_purchase_clears_nowhere`` makes structural
      for the clearing link;
    * its PARENT contributes.  A purchase under a soft-deleted, Credit or
      Cancelled row posts nothing (ruling **R-FM**), so offering one would
      propose to record a movement the ledger books at zero;
    **A THIRD clause stood here until plan step balance:X-am** (ruling
    **balance:R-HA**): the parent must not be ARCHIVED.  It was added by
    adversarial financial review 2026-08-17 because the terminal ``Settled``
    status was not excluded by ``balance_contributing_clause``, so the screen
    could offer a row whose acceptance raised MID-LOOP -- falsifying this
    package's claim that every refusal fires before anything is written.  The
    status is deleted, so no row can be in it and the clause can match nothing;
    it goes with its subject rather than standing as a filter over an id that
    no longer exists.

    **What is ALREADY MATCHED is NOT a clause here**; see
    :func:`_transaction_candidates` for why it moved to :func:`~._claims.unmatched_rows`.

    Args:
        reach: Whose rows (:class:`RowReach`).  A purchase records money that
            moved, so it is read in every one of the owner's paychecks.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`,
            which each purchase's envelope period is read from (plan step
            ``bank_import:X-gz``).

    Returns:
        One row per offerable purchase, as :class:`RowsRead` states them.
    """
    rows = (
        db.session.query(TransactionEntry)
        .join(TransactionEntry.transaction)
        .options(contains_eager(TransactionEntry.transaction))
        .filter(
            TransactionEntry.account_id.in_(reach.account_ids),
            TransactionEntry.is_credit.is_(False),
            balance_contributing_clause(),
            Transaction.pay_period_id.in_(reach.period_ids),
            # NOT the row's own payment record (plan step **X-bi-3a**): a
            # covering movement is the settle's mirror of its parent's figure
            # and is :func:`_settlement_candidates`' subject, on the ROW's
            # terms (plan step ``credit_card:CC-5-4a-1``); this arm offers a
            # person's purchases on their own.  Offering it here too would put
            # one bank line against two candidates.
            ~status_seam.covering_clause(),
        )
        .all()
    )
    return sorted(
        (
            (entry.account_id, purchase_candidate(entry, calendar))
            for entry in rows if entry.amount
        ),
        key=_placed_by_recorded_day,
    )


def read_rows(
    reach: RowReach, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis",
) -> RowsRead:
    """Return the owner's rows on *reach*'s accounts, each arm asked once.

    **One query for each kind of row, however many accounts** (step#5197), so
    the statement's own account and the owner's others are read by one
    statement of which rows exist.  Transfers are not here:
    :func:`~._transfer_sides.transfer_sides` reads one account's sides, and no
    reader wants another account's.

    Args:
        reach: Whose rows, and in which paychecks.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`.

    Returns:
        The :class:`RowsRead`, claimed rows included.
    """
    settlements, unpriced_payments = _settlement_candidates(
        reach, calendar, basis,
    )
    transactions, unpriced_rows, withheld = _transaction_candidates(
        reach, calendar, basis,
    )
    return RowsRead(
        settlements=settlements,
        transactions=transactions,
        purchases=_purchase_candidates(reach, calendar),
        unpriceable=[*unpriced_payments, *unpriced_rows],
        withheld=withheld,
    )


def _said_of_the_withheld(
    withheld: "list[Withheld]",
) -> "tuple[tuple[HeldElsewhere, ...], list[tuple[RowKind, int]]]":
    """Return what a screen says of the rows planned on it and paid elsewhere.

    Args:
        withheld: :attr:`RowsRead.withheld` of the screen's one account.

    Returns:
        ``(held_elsewhere, unpriceable)`` -- one
        :class:`~._subjects.HeldElsewhere` per row whose payment is worth
        something, and the ``(kind, id)`` of the rows whose payment nothing
        could price, reported as any row here is.
    """
    said = (
        held_elsewhere_of(payment, amount)
        for payment, amount in withheld if amount is not None
    )
    return tuple(one for one in said if one is not None), [
        (RowKind.TRANSACTION, payment.transaction_id)
        for payment, amount in withheld if amount is None
    ]


def candidates_for(
    account_id: int, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis",
) -> Candidates:
    """Return every row on *account_id* a statement could be showing.

    **The ONE entry point, and the reason it exists is that the arms share
    a read.**  Every arm scopes by the owner's saved period ids, and asking again in
    one request is a redundant producer call -- the shape this project treats
    as a DRY violation rather than as a cost.  It is resolved once here and
    threaded.

    **The CALENDAR is a parameter for the same reason and one tier up.**  A
    read pass holds one calendar and every producer under it takes it, exactly
    as a balance pass threads its ``BalanceContext``:
    :class:`~._scope.ReviewScope` builds one and hands it to this and to its own
    line placer, where a first version of this step had each of them ask
    ``calendar_for`` separately and a third site answer the same question with
    its own ``MIN(start_date)``.  Three reads of one fact in one request is the
    defect the paragraph above describes, and two of them can disagree: under
    READ COMMITTED a concurrent payday write between the two loads would place
    a line by one calendar and bound its candidates by another.  Found by
    adversarial financial review 2026-08-19.  **Since plan step balance:X-i3
    the disagreement is a COMMAND's alone** -- the three POST doors that build
    a scope, which are also the three that move money -- because a render's
    whole request is one snapshot.  The DRY half of the argument was never
    conditional on the isolation level and is what still makes the parameter
    required on every path.

    **It answers what the account COULD offer, and says nothing about what is
    already spoken for** (plan step ``bank_import:X-f6a-3c-2``) -- that is
    :func:`~._claims.matched_subjects`, narrowed in by :func:`~._claims.unmatched_rows`.  The split
    is what lets one derivation serve a whole review pass: this answer does not
    move while the pass runs, and the claims do.

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's
            :class:`~app.services.pay_calendar.PayCalendar`, built by the read
            pass.  **It IS the ownership scope**, which is why no ``owner_id``
            sits beside it: the periods it carries are exactly that owner's, so
            a second parameter naming the owner would be a second statement of
            whose rows may be offered and the two could disagree.  Nothing here
            re-derives it -- a producer that rebuilt its caller's pass would be
            the copy this parameter exists to remove.
        basis: The pass's
            :class:`~app.services.cash_ledger.AmountBasis`, built by
            :meth:`~._scope.ReviewScope.build` (plan step X-au-j, finding
            **N-309**).  It is a parameter for exactly the reason stated one
            column up and it is REQUIRED for exactly that reason too: a
            producer that built its own would be the copy the parameter exists
            to remove, and defaulting it would leave the expensive shape as
            what a caller gets by saying nothing.

    Returns:
        A :class:`~._subjects.Candidates`.  Its ``rows`` are the settlements,
        the transactions, the legs and the purchases TOGETHER, each arm's own
        order preserved and in that order -- the settled records by their day
        (a row's payments and a leg's in ONE order, :func:`_by_recorded_day`),
        then the Projected rows, then the still-planned transfer legs, then
        the purchases -- a union rather than a tuple of lists, because every
        consumer asks the same question of every kind: a bank line does not
        know which table its counterpart lives in.  **A leg's place moved at
        leaf ``balance:X-bi-6-4c-1``**: it was a shadow row among the
        Projected rows, ordered by the shadow's id, and is its own run after
        them now, ordered by the transfer's.
    """
    # The owner's SAVED periods, which are every arm's ownership scope.  Asked
    # of the calendar ONCE here rather than in each arm, for the reason the
    # calendar itself is threaded: two asks in one request is this project's
    # DRY violation rather than a cost.  The ``period_id is not None`` filter
    # is :meth:`~app.services.pay_calendar.PayCalendar.saved_by_id`'s since
    # pay-calendar plan step C4-a-4 -- one spelling of "is this period SAVED",
    # which this module used to write for itself.
    period_ids = calendar.saved_by_id().keys()
    read = read_rows(
        RowReach(
            account_ids=(account_id,), period_ids=period_ids,
            planned_in=period_ids,
        ),
        calendar, basis,
    )
    sides = transfer_sides(account_id, calendar, period_ids, basis)
    held_elsewhere, unpriceable_withheld = _said_of_the_withheld(read.withheld)
    return Candidates(
        rows=(
            sorted(
                [row for _account, row in read.settlements] + sides.paid,
                key=_by_recorded_day,
            )
            + [row for _account, row in read.transactions] + sides.planned
            + [row for _account, row in read.purchases]
        ),
        unpriceable=(
            *read.unpriceable, *unpriceable_withheld, *sides.unpriceable,
        ),
        held_elsewhere=held_elsewhere,
        transfer_sides=sides.rows,
    )
