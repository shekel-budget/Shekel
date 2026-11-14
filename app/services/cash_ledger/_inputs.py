"""
Shekel Budget App -- Cash ledger: the amount model LOADS what it prices.

**Pricing a set never runs a query of a caller's making** (plan step plan#4093,
rulings plan#4121 and plan#4122).  Every input a price reads is a relationship
fetched on first touch (``lazy="select"``), so until this module a set of rows
cost a statement per input whenever the caller that loaded them had not
applied the pricing options -- three per row loaded bare (finding BAL-511) --
and how many depended on the caller, the identity map and the last commit's
expiry.  The relationships keep that strategy for every other reader; what
changed is who loads them for pricing.  Each of the amount model's set doors
hands its parents to :func:`_load_inputs` before it prices, and that re-selects
by primary key exactly the rows the declared graph says pricing would fetch for
(:func:`~app.utils.amount_relationships.rows_missing_an_input`), with the
graph's own options: one batched statement per input for the whole set, 1 row
or 1,000.

**A set missing nothing issues no statement and so never flushes** (ruling
plan#4122): a loaded set prices exactly as it did before, which matters to a
write door that prices rows mid-write.  A set missing something is
re-selected under the session's own autoflush, as the lazy loads it replaces
were, so a staged row a relationship reaches only by its foreign key is still
seen.  A pending row is never re-selected (it has no row to select), and a
loaded or dirty attribute of one that is survives the re-select, which fills
only what is unloaded.

**Why a re-select and not a loader of its own per input.**  Re-selecting the
row with the graph's options is SQLAlchemy's own mechanism for filling a
present object's unloaded attributes, nested ones included, and it reads the
same options a caller's loader applies, so the graph has one reading for both.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): ORM rows in, nothing
out; it fills the session's objects in place, writes nothing and commits
nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from sqlalchemy import inspect, select

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.transfer_legs import PlanItem, PlanParent, parent_of
from app.utils.amount_relationships import (
    SETTLEMENT,
    PricingInput,
    has_expired_columns,
    load_options,
    rows_missing_an_input,
)

#: What the loader re-selects: a row or a transfer about to be priced, or a
#: recurring definition priced with no row (ruling plan#4162).
Priced = PlanParent | TransactionTemplate | TransferTemplate


def _load_inputs(
    parents: Iterable[Priced],
    graph: Mapping[type, tuple[PricingInput, ...]],
) -> None:
    """Load what reading *graph* off *parents* needs, re-selecting only what it must.

    The amount model's one loader, asked by every set door before it prices:
    the parents missing an input (:func:`~app.utils.amount_relationships
    .rows_missing_an_input`) re-selected with the graph's options for their
    table (:func:`_reselect`).  The definition doors
    (``_definition_cash.definition_cash_by_row`` and ``stated_prices``, ruling
    plan#4162) hand it definitions rather than rows, under their own graph.

    Args:
        parents: The rows and transfers about to be priced (each item's
            :func:`~app.services.transfer_legs.parent_of`), or the
            definitions.
        graph: The door's graph:
            :data:`~app.utils.amount_relationships.PRICING`,
            :data:`~app.utils.amount_relationships.VALUATION`,
            :data:`~app.utils.amount_relationships.SETTLEMENT` or
            :data:`~app.utils.amount_relationships.DEFINITION`.
    """
    _reselect(rows_missing_an_input(parents, graph), graph)


def _reselect(
    rows: Iterable[Priced],
    graph: Mapping[type, tuple[PricingInput, ...]] | None,
) -> None:
    """Re-select *rows* by primary key, one ``SELECT`` per table.

    Each input beneath is one more batched statement whatever the set's
    size.  The primary key is read off the row's identity rather than its
    ``id`` attribute, because reading the attribute of an expired row would
    refresh it by a statement of its own, once per row.

    Args:
        rows: Persistent rows and transfers, or definitions.
        graph: The graph whose options to apply per table, or ``None`` to
            refresh the rows' own columns alone.
    """
    ids_by_table: dict[type, set[int]] = {}
    for row in rows:
        (row_id,) = inspect(row).identity
        ids_by_table.setdefault(type(row), set()).add(row_id)
    for table, ids in ids_by_table.items():
        options = () if graph is None else load_options(graph[table])
        db.session.execute(
            select(table).where(table.id.in_(sorted(ids))).options(*options)
        ).scalars().all()


def load_settlement_inputs(
    items: Iterable[PlanItem], *, refuse: Callable[[PlanParent], None],
) -> None:
    """Load what saying what a settle of *items* would book reads, refusing first.

    The settle composition's door onto the loader, for
    ``transaction_service.settle_amounts_by_key``: that composition lives
    above this package -- it reads the status seam, which imports this
    package -- so it cannot be one of the set doors here, and it asks this
    before it prices instead.  It reads every row's entries whatever its
    status (its purchases decide whether it settles from them, and its
    covering movement holds a retained correction) and then what the
    valuation reads (:data:`~app.utils.amount_relationships.SETTLEMENT`).

    **Three steps, and the refusal is the middle one.**  A settle REFUSES a
    parent no door may settle before anything could write a caller's staged
    state (``transaction_service.reject_unsettleable``, which reads its one
    column under ``no_autoflush`` for that reason), and the refusal reads the
    parent's own column -- which, on a parent a commit expired, refreshes it
    by a statement per parent.  So the parents' own expired columns are
    refreshed together first, under ``no_autoflush`` (a row's own columns are
    the same whether or not a staged change elsewhere is flushed, and a dirty
    attribute of its own is not expired); then *refuse* is asked of each;
    then the inputs are loaded under the session's autoflush, as the lazy
    loads they replace were.

    Args:
        items: The rows and transfer legs about to be offered or settled.
        refuse: Raises for a parent no settle may touch; asked of every
            parent once its columns are loaded and before any statement that
            could flush.
    """
    parents = [parent_of(item) for item in items]
    with db.session.no_autoflush:
        _reselect([row for row in parents if has_expired_columns(row)], None)
    for parent in parents:
        refuse(parent)
    _load_inputs(parents, SETTLEMENT)
