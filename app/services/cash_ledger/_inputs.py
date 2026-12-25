"""
Shekel Budget App -- Cash ledger: the amount model LOADS what it prices.

**Pricing a set never runs a query of a caller's making** (step#4093,
ruling#4121 and ruling#4122).  Every input a price reads is a relationship
fetched on first touch (``lazy="select"``), so until this module a set of rows
cost a statement per input whenever the caller that loaded them had not
applied the pricing options -- three per row loaded bare (finding BAL-511) --
and how many depended on the caller, the identity map and the last commit's
expiry.  The relationships keep that strategy for every other reader; what
changed is who loads them for pricing.  Each of the amount model's set doors
hands its parents to :func:`_load_inputs` before it prices, and that re-selects
by primary key exactly the objects the declared graph says pricing would fetch
for (:func:`~._input_graph._inputs_missing`), each from its own table and with
the options of only the inputs it misses: one batched statement per table and
missing set, and one per input beneath, for the whole set, 1 row or 1,000.

**A set missing nothing issues no statement and so never flushes**
(ruling#4122): a loaded set prices exactly as it did before, which matters to a
write door that prices rows mid-write.  A set missing something is
re-selected under the session's own autoflush, as the lazy loads it replaces
were, so a staged row a relationship reaches only by its foreign key is still
seen.  A pending row is never re-selected (it has no row to select), though
a saved definition it holds is, for what that definition misses; a loaded or
dirty attribute of an object that is re-selected survives the re-select,
which fills only what is unloaded.

**Only what is missing, where it is missing** (ruling#4594,
finding#4577).  Until task#4597 a row missing any input was re-selected
with every option of its table's graph, so an input it held was read again:
/grid re-read the rows and the entries its own loader held, when only the
rows' definitions lacked their salary links and series.  The check reports
each object with what IT misses, so an object is re-selected only for its
own misses and never for an input it holds.

**Why a re-select and not a loader of its own per input.**  Re-selecting the
row with the graph's options is SQLAlchemy's own mechanism for filling a
present object's unloaded attributes, nested ones included, and it reads the
same options a caller's loader applies, so the graph has one reading for both.

**Two doors load and price nothing, for a caller that cannot hand its set
to a set door in one ask**: the settle composition, which lives above this
package (:func:`load_settlement_inputs`), and a read pass's owner-wide load
of the recurring definitions, which each account then prices a part of
(:func:`load_definition_inputs`, ruling#4826).  Each reads a declared
graph through :func:`_load_inputs`, so what it loads and what the doors
price from have one statement.

**A set door's whole body is here too, the load and then the pricing**
(ruling#4557): :func:`_priced_each` loads the set once and prices every
item, keeping an ``AmountUnresolvable`` with the item it belongs to, and each
door reads that one walk in one of two ways -- refusing the set at its first
refusal (:func:`_first_refusal_raised`, the doors' own form) or answering
``None`` for a refused item alone (:func:`_refusals_as_none`, their per-item
form).  So "an item the app cannot price fails alone" is written once, here,
where the two callers that needed it each wrote it as a ``try`` around a set
of one, at a load per row.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): ORM rows in, plain
data out; it fills the session's objects in place, writes nothing and commits
nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from decimal import Decimal
from typing import TYPE_CHECKING, TypeVar

from sqlalchemy import inspect, select

from app.exceptions import AmountUnresolvable
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.transfer_legs import (
    PlanItem,
    PlanParent,
    cell_key,
    parent_of,
)

from ._input_graph import (
    DEFINITION,
    SETTLEMENT,
    PricingInput,
    _has_expired_columns,
    _inputs_missing,
    _load_options,
)

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._amount_basis import AmountBasis

#: What a door hands the loader: a row or a transfer about to be priced, or a
#: recurring definition priced with no row (ruling#4162).  What the
#: loader re-selects is any persistent object beneath one of these too.
Priced = PlanParent | TransactionTemplate | TransferTemplate

#: A set door's key for one item (``transfer_legs.cell_key``): a row's id,
#: or a transfer leg's ``(transfer id, account id)``.
CellKey = int | tuple[int, int]

#: What a set door answers per item: a figure, or for the carries door
#: (``_own_amounts.carries_by_key``) the tuple of what was carried in.
_Answer = TypeVar("_Answer")


def _load_inputs(
    parents: Iterable[Priced],
    graph: Mapping[type, tuple[PricingInput, ...]],
) -> None:
    """Load what reading *graph* off *parents* needs, re-selecting only what it must.

    The amount model's one loader, asked by every set door before it prices:
    each object the check reports (:func:`~._input_graph._inputs_missing`),
    a parent or one beneath it, re-selected from its own table with the
    options of the inputs it misses (:func:`_reselect`), the objects missing
    the same inputs in one statement.  The definition doors
    (``_definition_cash.definition_cash_by_row`` and ``stated_prices``,
    ruling#4162) hand it definitions rather than rows, under their own graph,
    and the plan door (``_flows.planned_deltas``, ruling#4568) the
    parents of a plan's rows and legs.

    Args:
        parents: The rows and transfers about to be priced (each item's
            :func:`~app.services.transfer_legs.parent_of`), or the
            definitions.
        graph: The door's graph:
            :data:`~._input_graph.PRICING`,
            :data:`~._input_graph.VALUATION`,
            :data:`~._input_graph.SETTLEMENT`,
            :data:`~._input_graph.PROJECTION` or
            :data:`~._input_graph.DEFINITION`.
    """
    by_inputs: dict[tuple[PricingInput, ...], list[object]] = {}
    for missing in _inputs_missing(parents, graph):
        by_inputs.setdefault(missing.inputs, []).append(missing.obj)
    for inputs, objects in by_inputs.items():
        _reselect(objects, inputs)


def _priced_each(
    items: Iterable[PlanItem],
    basis: "AmountBasis",
    graph: Mapping[type, tuple[PricingInput, ...]],
    price: "Callable[[PlanParent, AmountBasis], _Answer]",
) -> Iterator[tuple[CellKey, _Answer | AmountUnresolvable]]:
    """Yield each item's key and what *price* answers for its parent, or its refusal.

    The ONE body of a set door (ruling#4557): the whole set loaded once
    (:func:`_load_inputs` over *graph*), then every item priced in order, an
    ``AmountUnresolvable`` kept as the answer of the item it refused rather
    than ending the set.  ``amounts_by_key`` and ``contributions_by_key``
    each read it through :func:`_first_refusal_raised`, and their per-item
    forms through :func:`_refusals_as_none`.

    **It yields rather than returning a map, and that keeps the doors' own
    form exactly as it was.**  :func:`_first_refusal_raised` stops at the
    first refusal, so no item after it is priced, and an
    ``UnsupportedStateError`` a later item would raise cannot overtake it.
    That exception is never kept: it propagates from the item that raises
    it, as before, since no caller answers it per item.

    Args:
        items: The rows and transfer legs to price, keyed by the side and
            priced by the parent (ruling#1983).
        basis: The read pass's ``AmountBasis``.
        graph: What the door's figure reads
            (:data:`~._input_graph.PRICING` or
            :data:`~._input_graph.VALUATION`).
        price: The door's one-parent rule: ``_resolve_amount`` or
            ``_contribution_of``.

    Yields:
        ``(cell_key, answer)`` for an item priced, ``(cell_key,
        AmountUnresolvable)`` for one refused, in item order.

    Raises:
        UnsupportedStateError: From *price*, for a salary-linked row whose
            profile is in a state the tax law does not list.
    """
    items = list(items)
    _load_inputs((parent_of(item) for item in items), graph)
    for item in items:
        try:
            answer = price(parent_of(item), basis)
        except AmountUnresolvable as refusal:
            answer = refusal
        yield cell_key(item), answer


def _first_refusal_raised(
    answers: Iterable[tuple[CellKey, _Answer | AmountUnresolvable]],
) -> dict[CellKey, _Answer]:
    """Return *answers* as a map, raising the first refusal among them.

    A set door's own form: the set is refused whole at its first refusal in
    item order, and the items after it are never priced (:func:`_priced_each`
    yields one at a time).

    Args:
        answers: :func:`_priced_each`'s walk.

    Returns:
        ``{cell_key: answer}`` covering every item.

    Raises:
        AmountUnresolvable: The first item's refusal, as its rule raised it.
    """
    return {key: _raised_if_refused(answer) for key, answer in answers}


def _raised_if_refused(answer: _Answer | AmountUnresolvable) -> _Answer:
    """Return *answer*, raising it where it is an item's refusal.

    Args:
        answer: One item's answer from :func:`_priced_each`.

    Returns:
        The item's answer.

    Raises:
        AmountUnresolvable: *answer* itself, where it is one.
    """
    if isinstance(answer, AmountUnresolvable):
        raise answer
    return answer


def _refusals_as_none(
    answers: Iterable[tuple[CellKey, Decimal | AmountUnresolvable]],
) -> dict[CellKey, Decimal | None]:
    """Return *answers* as a map, ``None`` where an item was refused.

    A set door's per-item form: a refused item's answer is ``None``, its
    own and never its neighbours', so a caller that reports an item it
    cannot price prices its whole list in one load.

    Args:
        answers: :func:`_priced_each`'s walk.

    Returns:
        ``{cell_key: Decimal | None}`` covering every item.
    """
    return {
        key: None if isinstance(answer, AmountUnresolvable) else answer
        for key, answer in answers
    }


def _reselect(
    objects: Iterable[object], inputs: tuple[PricingInput, ...],
) -> None:
    """Re-select *objects* by primary key for *inputs*, one ``SELECT`` per table.

    Each input, and each beneath it, is one more batched statement whatever
    the set's size.  The primary key is read off the object's identity
    rather than its ``id`` attribute, because reading the attribute of an
    expired object would refresh it by a statement of its own, once per
    object.

    Args:
        objects: Persistent mapped objects.  With *inputs* they are all of
            the one table the nodes are declared on; without, of any.
        inputs: The nodes to load (:func:`~._input_graph._load_options`),
            or ``()`` to refresh the objects' own columns alone.
    """
    ids_by_table: dict[type, set[int]] = {}
    for obj in objects:
        (obj_id,) = inspect(obj).identity
        ids_by_table.setdefault(type(obj), set()).add(obj_id)
    options = _load_options(inputs)
    # ``unique()`` because a definition's dated answers ride in its own select
    # (``TransactionTemplate.leftover_changes``), so one holding two is two rows.
    for table, ids in ids_by_table.items():
        db.session.execute(
            select(table).where(table.id.in_(sorted(ids))).options(*options)
        ).scalars().unique().all()


def load_settlement_inputs(
    items: Iterable[PlanItem], *, refuse: Callable[[PlanParent], None],
) -> None:
    """Load what saying what a settle of *items* would book reads, refusing first.

    The settle composition's door onto the loader, for
    ``transaction_service.settle_amounts_by_key``: that composition lives
    above this package -- it reads the status seam, which imports this
    package -- so it cannot be one of the set doors here, and it asks this
    before it prices instead.  It reads every row's entries whatever its
    status (its purchases decide whether it settles from them) and then what the
    valuation reads (:data:`~._input_graph.SETTLEMENT`).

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
        _reselect([row for row in parents if _has_expired_columns(row)], ())
    for parent in parents:
        refuse(parent)
    _load_inputs(parents, SETTLEMENT)


def load_definition_inputs(
    definitions: Iterable[TransactionTemplate | TransferTemplate],
) -> None:
    """Load what pricing *definitions* reads, for a loader that holds them all.

    The door of a read pass's owner-wide load onto the loader
    (ruling#4826).  Past the last saved paycheck a pass loads every recurring
    definition its owner has, once (``balance_at._owner_definitions``,
    ruling#4626), and each account's tier prices the ones on it through
    ``definition_cash_by_row`` and ``transaction_definition_cash_by_row``.
    Each of those doors loads what its own set misses, so asked one account
    at a time they would re-select each account's definitions in turn, two
    statements more for each account whose definitions were not loaded yet.
    Asked once with the whole set as soon as it is loaded, the doors find
    nothing missing, and a page runs the same statements however many
    accounts it reads: one re-select per kind of definition and one per input
    beneath.

    The graph is the definition doors' own (:data:`~._input_graph.DEFINITION`),
    so this loads exactly what they would.  It prices nothing, so a
    definition that states no price is loaded here and still refuses only
    a read that prices it.

    Args:
        definitions: Recurring transaction and transfer templates, saved.
    """
    _load_inputs(definitions, DEFINITION)
