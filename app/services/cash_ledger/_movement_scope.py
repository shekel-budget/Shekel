"""Whose movements the cash fold and the worked-out ledger read: the one scope.

A DATED movement is read by two readers.  The cash fold reads one account's
at a time (:func:`~._events.settled_cash_facts`, beside its un-dated twin
:func:`~._events.in_flight_movements`); the worked-out ledger reads every
account one owner holds at once (:func:`~._walk.owner_cash_records`, plan
tasks plan#2526 and plan#2648).  This module is the clause set both narrow by, stated once so
neither can come to admit a movement the other does not: the plan-row arm's
clauses (:func:`_movements_of`) and the transfer arm's (:func:`_dated_arms`),
each taken over the caller's SCOPE -- one account's (:func:`_on_account`) or
one owner's.

They were ``_events``' own, stated over an ``account_id``, until that task
took them over an owner and moved them here: the event module stood 11 lines
under the 1,000-line ceiling, and WHOSE movements is the seam the ceiling was
measuring.

Reads only: no write of its own.  Each query autoflushes what the caller's
session holds pending, as every query in the session does.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, or_
from sqlalchemy.orm import contains_eager

from app import ref_cache
from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services.transfer_legs import (
    PlanItem,
    TransferLeg,
    recorded_transfer_legs,
)
from app.utils.balance_predicates import balance_contributing_clause


def _on_account(account_id: int) -> ColumnElement[bool]:
    """Return the scope clause of one account's movements: the fold's.

    **The MOVEMENT's own account, never its parent's** (ruling **R-BAL75**):
    a movement is counted where its money moved, and its plan row's
    ``account_id`` is where the row was EXPECTED to be paid from.  The two
    were held equal by ``fk_transaction_entries_parent_account`` until plan
    step ``credit_card:CC-5-1`` dropped it (ruling **R-BAL76**) ahead of the
    card's doors, which write the first movements whose account is not their
    parent's; the ledger already attributes by the movement
    (``ledger_lines.purchase_target``), so the fold and the ledger read one
    predicate rather than agreeing by a key (and so did the stored ledger's
    anchor self-heal, until plan task plan#3133 deleted it).

    Args:
        account_id: The account the movements are ON.

    Returns:
        The clause over ``TransactionEntry``.
    """
    return TransactionEntry.account_id == account_id


def _moves_cash() -> ColumnElement[bool]:
    """Return the clause leaving out a purchase the old CC flag marks.

    A flagged purchase never touches the account it is filed on: it leaves
    later through its own CC Payback sibling (the card arc retires the flag
    at CC-7, when a card purchase is a movement on the card).

    Returns:
        The clause over ``TransactionEntry``.
    """
    return TransactionEntry.is_credit.is_(False)


def _dated() -> ColumnElement[bool]:
    """Return the SETTLED tier's narrowing: the bank was seen to take the money.

    The trigger itself (ruling R-FM as refined by **R-FR**).  Whether a
    STATEMENT was recorded as showing it is
    :class:`~._clearing.StatementCoverage`'s separate question.

    Returns:
        The clause over ``TransactionEntry``.
    """
    return TransactionEntry.settled_on.isnot(None)


def _in_flight() -> ColumnElement[bool]:
    """Return the IN-FLIGHT tier's narrowing: a purchase the bank has not been seen to take.

    Un-dated, and not a row's own covering movement: one kept un-dated across
    a revert (ruling **R-BAL61**) is a retained RECORD and not a purchase on
    its way out, the ``purchases`` reading of ruling **R-BAL68**
    (:func:`~._events.in_flight_movements`).

    Returns:
        The clause over ``TransactionEntry``.
    """
    return and_(
        TransactionEntry.settled_on.is_(None),
        TransactionEntry.covers_settlement.is_(False),
    )


def on_the_owners_word(entry: TransactionEntry, parent: PlanItem) -> bool:
    """Return whether only its owner says *entry*'s money moved on its account, and when.

    A row's own payment on another account than the row is planned on, dated by
    the owner (``entered``) and not by a bank line (``observed``): a row Credit put
    on a card, or a refund planned on checking and Received into it.  Its day is
    the day he bought it, which says nothing of whether the card company had
    posted it, so on a card no typed balance is taken to hold it until its tick
    (ruling **plan#5061**; ``balance_at._assertions._true_up_holding``).  A bill
    paid on the account it lives on is not one of these (ruling **plan#2926**), nor
    is a transfer's side, whose leg is on its record's own account.

    True off a card too, for a bill planned on Savings and paid from checking,
    where nothing reads it: only the fold may say which account is a card
    (ruling **R-J**).

    Args:
        entry: A dated movement.
        parent: Its plan row, or the transfer leg whose record it is.

    Returns:
        ``True`` for such a payment, ticked or not.
    """
    return (
        entry.covers_settlement
        and entry.account_id != parent.account_id
        and entry.settled_day_basis_id
        == ref_cache.settled_day_basis_id(SettledDayBasisEnum.ENTERED)
    )


def on_the_owners_word_clause() -> ColumnElement[bool]:
    """Return the SQL form of :func:`on_the_owners_word`, over plan rows' movements.

    For the card's tick list, which offers the ones no statement is recorded as
    showing (``reconcile_service._purchases``), so the list and the balance read
    one rule.  It asks no transfer's side: a side names no plan row.

    Returns:
        The clause over ``TransactionEntry``, correlated to its parent row.
    """
    return and_(
        TransactionEntry.covers_settlement.is_(True),
        TransactionEntry.settled_day_basis_id
        == ref_cache.settled_day_basis_id(SettledDayBasisEnum.ENTERED),
        TransactionEntry.transaction.has(
            Transaction.account_id != TransactionEntry.account_id,
        ),
    )


def rows_moving_money_on(account_id: int) -> ColumnElement[bool]:
    """Return the clause selecting the plan rows with money on *account_id*.

    A row with at least one movement the fold of *account_id* reads, dated or
    in flight, by the clauses :func:`_movements_of` and its two tiers narrow
    by, WHATEVER account the row is filed on: a Savings bill marked Paid from
    checking has its money on checking.  The analytics calendar loads such a
    row though it is on no member of the set (ruling plan#4938), so a figure
    its totals count always has a line.  The scenario and the contributing
    gate are the loader's own (``cash_flow_set._scoped``).

    Args:
        account_id: The account the money moved on.

    Returns:
        A SQLAlchemy boolean clause over :class:`Transaction`.
    """
    return Transaction.entries.any(
        and_(_on_account(account_id), _moves_cash(), or_(_dated(), _in_flight())),
    )


def _movements_of(
    scope: ColumnElement[bool],
    scenario_id: int,
    *narrowing: ColumnElement[bool],
) -> list[TransactionEntry]:
    """Return the PLAN-ROW movements in *scope* WITH their parents, scoped once.

    The ONE statement of what the plan-row movement stream is scoped by --
    shared by the SETTLED tier (:func:`~._events.settled_cash_facts`, the
    dated movements, through :func:`_dated_arms`) and the IN-FLIGHT tier
    (:func:`~._events.in_flight_movements`, the
    un-dated ones) so the two are a PARTITION of the same set rather than two
    filters that could disagree about which movements exist at all (plan step
    ``balance:X-bi-4a``).  Four clauses, each load-bearing:

    * *scope* -- WHOSE movements: one account's for the fold
      (:func:`_on_account`), or every account one owner holds for the
      worked-out ledger (:func:`_of_owner`, plan task plan#2526), so the
      fold and the ledger narrow a movement by every other clause here
      alike.  It was an ``account_id`` argument, the
      fold's alone, until that task.
    * the parent's ``scenario_id`` -- a movement's scenario is its plan row's,
      read through ``transaction_id`` and never copied (ruling **R-BAL35**).
    * the parent is BALANCE-CONTRIBUTING -- the shared
      :func:`~app.utils.balance_predicates.balance_contributing_clause`, so a
      soft-deleted or Credit / Cancelled parent's movements are worth nothing
      here, and the worked-out ledger, which books this same load, holds no
      line for one.
    * the parent is a PLAN ROW, by the join on ``transaction_id``: a
      transfer side's movement names no row (plan step
      ``balance:X-bi-6-4d-2``, ruling **R-BAL88**) and is read with its
      transfer by :func:`_dated_arms`' other arm.

    Deliberately NOT narrowed by the parent's STATUS: a dated purchase
    against a still-Projected envelope has left the bank exactly as one
    against a closed envelope has, and an un-dated purchase against a closed
    envelope is in flight exactly as one against an open envelope is
    (ruling **R-BAL77**).

    The parent rides along through ``contains_eager`` on the join that
    already scopes the query, so no movement costs a second SELECT for its
    direction, budget column or type.  (It was ``movements_with_parents``,
    public, from plan step ``balance:X-bi-6-3`` -- the posting writer's
    transfer-family loader shared the join -- until leaf ``X-bi-6-4a`` moved
    that loader onto ``transfer_legs``' join, where a transfer movement's
    parent is its LEG, not its shadow row.)

    Args:
        scope: The clause over ``TransactionEntry`` naming whose movements:
            :func:`_on_account`'s, or the owner's.
        scenario_id: The budget scenario the parent rows live in.
        *narrowing: The tier's own clauses over ``TransactionEntry``.

    Returns:
        The matching ``TransactionEntry`` rows, each with ``.transaction``
        populated, unordered.
    """
    return (
        db.session.query(TransactionEntry)
        .join(Transaction, TransactionEntry.transaction_id == Transaction.id)
        .options(contains_eager(TransactionEntry.transaction))
        .filter(
            scope,
            Transaction.scenario_id == scenario_id,
            balance_contributing_clause(),
            _moves_cash(),
            *narrowing,
        )
        .all()
    )


def _dated_arms(
    scope: ColumnElement[bool], scenario_id: int,
) -> tuple[list[TransactionEntry], list[TransferLeg]]:
    """Return the DATED movements in *scope*, a plan row's and a transfer leg's.

    **Two arms** (leaf ``X-bi-6-4a``, ruling **R-BAL106**): a plan row's
    movements (:func:`_movements_of`), and each transfer LEG's
    (:func:`app.services.transfer_legs.recorded_transfer_legs`) under the
    same scope stated over the TRANSFER, its period, side and figure read
    there.  **The transfer arm states no contributing gate in
    SQL** (finding **BAL-534**, deleted at plan step ``balance:X-bi-6-4d-2``
    rather than graded): a DATED side record cannot sit under a deleted
    transfer (``app.deleted_row_infrastructure``'s transfer arm) nor under
    one that is not Paid or Received (``app.side_band_infrastructure``), so
    the filter selected nothing the dated narrowing did not; the walk's
    :func:`~._cash_leg.movement_cash_leg`, which values a movement for the
    walk and the worked-out ledger alike, still asks the leg's gate.

    **Three narrowings, each load-bearing** (:func:`_movements_of` holds the
    scope, scenario and contributing gate):

    * ``settled_on IS NOT NULL`` -- the day the bank was seen to take the
      money (:func:`_dated`).
    * ``is_credit IS FALSE`` -- a purchase the old CC flag marks never
      touches this account (:func:`_moves_cash`).
    * the parent is BALANCE-CONTRIBUTING -- a soft-deleted or Credit /
      Cancelled parent's movements are worth nothing, as they post nothing.

    These were :func:`~._events.settled_cash_facts`' own two queries until
    plan task plan#2526 gave the worked-out ledger the same two.

    Args:
        scope: The clause over ``TransactionEntry`` naming whose movements
            (:func:`_movements_of`).
        scenario_id: The budget scenario the parents live in.

    Returns:
        ``(plan-row movements, transfer legs)``: the first each with its
        ``.transaction`` populated and unordered, the second in movement-id
        order, each leg holding its movement as its record.
    """
    return (
        _movements_of(scope, scenario_id, _dated()),
        recorded_transfer_legs(
            scope,
            Transfer.scenario_id == scenario_id,
            _moves_cash(),
            _dated(),
        ),
    )


def _of_owner(owner_id: int) -> ColumnElement[bool]:
    """Return the scope clause of one owner's movements: the worked-out read's.

    **The movement's own ``owner_id``, never a parent's ``user_id``**: a
    transfer side's record names no plan row, so a row's owner cannot scope
    it, and the movement's column is held to its row's owner and to its
    account's (``fk_transaction_entries_owner_transaction``,
    ``fk_transaction_entries_owner_account``) and, for a side record, to its
    transfer's by the side keys' chain (ruling **R-BAL107**).  So the owner's
    movements are exactly the union of :func:`_on_account`'s over the
    accounts the owner holds, which is what lets the owner's read file each
    under its account (ruling **plan#2623**).

    Args:
        owner_id: The owner whose movements to scope to.

    Returns:
        The clause over ``TransactionEntry``.
    """
    return TransactionEntry.owner_id == owner_id


def _movement_pairs(
    rows: list[TransactionEntry], legs: list[TransferLeg],
) -> list[tuple[TransactionEntry, PlanItem]]:
    """Return :func:`_dated_arms`' two arms as one list of movements and parents.

    The worked-out ledger's movement stream (plan task plan#2526): each
    dated movement beside the parent a reader books its lines from -- its
    plan row, or the :class:`~app.services.transfer_legs.TransferLeg` whose
    record it is.  The transfer arm states no contributing gate in SQL
    (:func:`_dated_arms`), and a reader that books lines need not ask it: it
    values each through :func:`~._cash_leg.movement_cash_leg`, which is
    ``0.00`` under a parent that contributes to no balance.

    Args:
        rows: The plan-row movements, each with ``.transaction`` populated.
        legs: The transfer legs, each holding its movement as its record.

    Returns:
        ``(movement, parent)`` pairs ascending by movement id.
    """
    pairs: list[tuple[TransactionEntry, PlanItem]] = [
        (entry, entry.transaction) for entry in rows
    ]
    pairs.extend((leg.record, leg) for leg in legs)
    pairs.sort(key=lambda pair: pair[0].id)
    return pairs
