"""
Shekel Budget App -- Cash ledger: WHICH RELATIONSHIPS pricing a row walks.

**One declared graph, and both of its readings** (step#4093,
ruling#4121, ruling#4122, ruling#4162 and ruling#4568).  :data:`PRICING`,
:data:`VALUATION`, :data:`SETTLEMENT` and :data:`PROJECTION` state, per
table, the relationships each of the amount model's four questions about a
row reads -- what a row's amount IS, what it is WORTH, what a settle would
BOOK, and what a still-planned item moves its account by -- and
:data:`DEFINITION` what pricing a recurring definition with no row reads;
the amount model's load and its test for a missing input are both read off
them:

* :func:`_load_options` turns a graph into the ``selectinload`` options the
  amount model's loader re-selects with (``cash_ledger._inputs``);
* :func:`_inputs_missing` turns the same graph into the test that loader
  asks: which object beneath a set of rows pricing would fetch something
  for, and what (ruling#4594).

So the load and the test cannot name different relations, which is what made
the two a design rather than a convention: until step#4093 the graph was
published as option sets for loaders to apply, advice the amount model never
applied itself; two loaders took it and the rest handed pricing what they had,
and a priced row cost a statement per input whenever its caller forgot
(finding BAL-511, three per row loaded bare).  **No loader applies pricing's
load since task#4569**, when the last two that did (the grid's rows and
the plan-item loader's transfers) came to load only what their own screens
read (ruling#4121, ruling#4123), and the published sets went with their
last caller: ``pricing_load_options``, ``transfer_pricing_load_options``,
``valuation_load_options``, ``settlement_load_options`` and the rows'
``period_load_option``, which no amount rule read (finding BAL-477).

A DEFINITION's half of the graph (:data:`DEFINITION`, what pricing one walks
off the template) is the one the row-rooted graphs compose under the row's
link to it, so it has one spelling whichever root is read (task#2733).  It
published two option sets of its own until task#4236
(``template_pricing_load_options`` and its transfer twin), applied by the
Recurring and savings pages' loaders; those pages price their definitions as
one set since then, the definition doors load what they price, and the two
sets had no caller left.
:mod:`app.services.cash_ledger._amount_source` owns the six rules; this owns
the relationship graph those rules traverse, so a rule that starts reading a new
relationship adds it here in the same edit, and the amount model's loader gets
it.

**It is a member of the cash-ledger package since task#4596**
(ruling#4613), where it was the ``utils`` leaf ``app.utils.amount_relationships``
from plan step X-au-g-2c-2.  It sat below the package for one reader:
``app.services.loan_loaders``, a loan TERM primitive the cash ledger imports,
added the graph's pay-period node to its own queries
(:func:`~app.utils.amount_relationships.transfer_period_load_option`), and
``cyclic-import`` (R0401) forbids it asking the cash ledger for one, at module
level or at call time.  Every other reader of the graph is in this package, so
once no loader applied pricing's load (task#4569) that one option was
all the leaf held for anyone outside; it stays there, and the graph moved
beside the rules whose questions it asks.  The option is no longer read off
the graph's node: the two meet in no query, since nothing outside this
package applies the graph's options.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple

from sqlalchemy import inspect
from sqlalchemy.orm import QueryableAttribute, joinedload, selectinload
from sqlalchemy.orm.attributes import PASSIVE_NO_FETCH, get_history

from app.models.financial_event import FinancialEvent
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import amount_ownership, template_amount_service
from app.services.money_moved import RECORDED_KEY, TRANSFER_RECORDED_KEY
from app.utils.balance_predicates import is_projected, settled_status_ids


#: ``selectinload``'s depth for a relationship followed until a level holds
#: no row (``recursion_depth=-1``).
_EVERY_LEVEL = -1


@dataclass(frozen=True)
class PricingInput:
    """One relationship the amount model reads, what it reads beneath, and when.

    A node of the declared graph.  :func:`_load_options` reads the
    relationship, ``beneath`` and ``joined`` (one loader chain per node,
    unconditionally: a loader does not know which rule will price each row it
    selects), and :func:`_inputs_missing` reads the relationship, ``beneath``,
    ``read_when`` and ``recurs``.

    **The relationship is named by its table and key and looked up when it
    is read** (:func:`_relation_of`), never held as the attribute:
    ``salary_profiles`` is a BACKREF declared on
    :class:`~app.models.salary_profile.SalaryProfile`, so
    ``TransactionTemplate.salary_profiles`` does not exist until SQLAlchemy
    configures the mappers, which happens after this module is imported (the
    option builders here always read the attributes at call time for that
    reason).

    Attributes:
        table: The mapped class the relationship is declared on.
        key: The relationship's attribute name (``"template"``).
        beneath: The inputs read off the object (or each object) the
            relationship holds.
        read_when: The rules' own question that decides whether they read
            this relationship off the object at all, or ``None`` when they
            always do.  It reads only the object's own columns and the nodes
            declared BEFORE it in the same tuple, which is the order the
            rules' dispatch reads them in, and :func:`_nodes_missing` asks
            it only once it has found those loaded, so asking it fetches
            nothing.  It is what keeps the test exact (ruling#4122,
            "exactly as today"; ruling#4594): an object is missing
            nothing the rules do not read for it.
        recurs: Whether the relationship leads to rows of its own table and
            is read again off each of them.  The one such input is the money
            carried into a row: an envelope carried forward may have been
            carried into itself, so a chain is read to its end
            (:func:`_beneath`).
        joined: Whether the relationship is loaded by a join on the select
            of the object holding it rather than by a statement of its own
            (:func:`_load_option`).  Only where the object holds one at
            most, whose join adds no row.  A card payment's settings row is
            one, which a ``selectinload`` cannot fetch without a second
            statement against the definition's own table, the relationship
            being keyed on the definition's ``(id, to_account_id)`` superkey
            rather than its primary key; how much a transfer moved is the
            other, one amount for one plan.
    """

    table: type
    key: str
    beneath: tuple[PricingInput, ...] = ()
    read_when: Callable[[object], bool] | None = None
    recurs: bool = False
    joined: bool = False


def _relation_of(node: PricingInput) -> QueryableAttribute:
    """Return *node*'s relationship attribute itself (``Transaction.template``).

    A function of the module rather than a property of the node: every reader
    of it is here, and the cash-ledger fence classifies each public name of
    the package (``shekel-unclassified-fenced-export``).

    Args:
        node: A node of the declared graph.

    Returns:
        The instrumented attribute, read off the node's table now.
    """
    return getattr(node.table, node.key)


def _beneath(node: PricingInput) -> tuple[PricingInput, ...]:
    """Return the inputs read off each object *node*'s relationship holds.

    :attr:`PricingInput.beneath`, and for a relationship that recurs the node
    itself again.

    Args:
        node: A node of the declared graph.

    Returns:
        The nodes, in declared order; the same tuple object for one node
        every time, which is what lets :func:`_reads_free` name a graph by its
        identity.
    """
    if not node.recurs:
        return node.beneath
    return _beneath_again(node)


@lru_cache(maxsize=None)
def _beneath_again(node: PricingInput) -> tuple[PricingInput, ...]:
    """Return :func:`_beneath` for a node that recurs, built once per node.

    Cached for the identity :func:`_beneath` promises rather than for speed.
    The cache holds one entry per recurring node, so it is bounded by the
    graph and never by the rows walked.

    Args:
        node: A node that ``recurs``.

    Returns:
        Its ``beneath`` and then itself.
    """
    return (*node.beneath, node)


def _names_its_pricing_relation(row) -> bool:
    """Return whether *row* declares the relation that prices it.

    The rules' first question, asked through the one function both
    classifiers ask it through
    (:func:`app.services.amount_ownership.owns_its_amount`, from
    ``cash_ledger._amount_rule.amount_rule`` and its transfer twin): a row
    that owns its figure is answered by rule 1 off its own columns and reads
    no relationship, and a row that does not reads its definition's graph.
    It read the column itself until task#4596, while this module was a
    ``utils`` leaf beneath that service (ruling#4613).

    Args:
        row: A :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.

    Returns:
        ``True`` when a relation prices the row.
    """
    return not amount_ownership.owns_its_amount(row)


def _has_settled(row) -> bool:
    """Return whether *row* is in the settled band, where its record is its worth.

    ``row_valuation.settled_figure``'s own first question, asked over the one
    producer of the band (:func:`~app.utils.balance_predicates
    .settled_status_ids`): what has settled is worth what was RECORDED for it,
    so a valuation reads that; anything else is worth its plan or nothing, and
    reads none.

    Args:
        row: A :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.

    Returns:
        ``True`` when the row has settled.
    """
    return row.status_id in settled_status_ids()


def _reserves_its_purchases(row) -> bool:
    """Return whether *row* is a still-Projected expense, which holds back its unspent budget.

    The envelope reservation's own question
    (``cash_ledger._amounts._entry_aware_amount``, which the plan door
    ``cash_ledger.planned_deltas`` asks of a projected expense alone): such
    a row is worth its plan less every purchase recorded against it, so its
    entries are read; an income row is worth its plan and a row no longer
    projected moves the plan by nothing, and neither reads them.

    Args:
        row: A :class:`~app.models.transaction.Transaction`.

    Returns:
        ``True`` when the row is Projected and an expense.
    """
    return is_projected(row) and row.is_expense


# A definition's half of the graph, one spelling for each table of definition,
# composed under a row's link to it below.  Every relationship here is
# ``lazy="select"``.
#
# * ``salary_profiles`` -- whether an ACTIVE profile names the definition:
#   amount rule 2's refinement (``_amount_rule._rule_within_definition``), and
#   ``template_amount_service.owns_its_amount`` for rule 3's refusal;
# * ``settings`` -- whether a loan payment's settings row hangs off a transfer
#   definition: rule 4's refinement (``cash_ledger.is_loan_payment_definition``),
#   its mode, its standing extra, and ``owns_its_amount`` for a payment that
#   follows its loan;
# * ``card_payment_settings`` -- whether a card's worked-out payment's settings
#   row hangs off a transfer definition: the card rule's refinement
#   (``cash_ledger.is_card_payment_definition``), and ``owns_its_amount`` for
#   that payment (plan step credit_card:CC-6, task#2677).  JOINED rather
#   than selected in (``joined``), as it was in ``app.utils
#   .amount_relationships`` before the graph moved here: the relationship is
#   keyed on the definition's ``(id, to_account_id)`` superkey, so a
#   ``selectinload`` cannot skip the parent and issues a statement of its own
#   against ``budget.transfer_templates``, where the join is one-to-one and
#   adds no row and no statement
#   (``tests/test_services/test_balance_at/test_the_owners_definitions_load_once.py``
#   counts the definition table's reads);
# * ``amount_versions`` -- the price series as of the day, read only for a
#   definition that STATES its price (``template_amount_service
#   .owns_its_amount``, the gate ``_definition_cash._stated_amount`` asks just
#   before every read of a series): rule 3, and rule 4's manual arm.  A
#   salary-linked transaction definition (rule 2) and a derive-mode loan
#   payment (rule 4's derive arm) read none (ruling#4594).  The gate
#   reads the salary link or a settings row, so the series is declared after
#   them.
#
# A tax return's definition (step#7648) is told by a column of its own, so its
# rule reads none of these, and it states no price, so no series is loaded.
_TRANSACTION_DEFINITION_INPUTS = (
    PricingInput(TransactionTemplate, "salary_profiles"),
    PricingInput(
        TransactionTemplate, "amount_versions",
        read_when=template_amount_service.owns_its_amount,
    ),
)
_TRANSFER_DEFINITION_INPUTS = (
    PricingInput(TransferTemplate, "settings"),
    PricingInput(TransferTemplate, "card_payment_settings", joined=True),
    PricingInput(
        TransferTemplate, "amount_versions",
        read_when=template_amount_service.owns_its_amount,
    ),
)

# How much was recorded for a row, purchase by purchase or its payment: what a
# settled row is worth, and what a settle books from.  The amounts alone: which
# account each moved through, and when, prices nothing.
_ENTRIES = PricingInput(Transaction, RECORDED_KEY)

# What a paid transfer moved: one amount, on its event.  One still to be paid
# has none, and is worth its plan.
_MOVED = PricingInput(
    Transfer, TRANSFER_RECORDED_KEY,
    (PricingInput(FinancialEvent, "shares", joined=True),),
    read_when=_has_settled,
)

# A row's item for what it says of the row whatever prices it: whether one-time
# expenses come out of it (``Transaction.takes_one_time_expenses``, step#6129).
# A row that owns its figure is asked too, so it has no condition, and it is
# declared last: before the item as a price, it would count that one unasked
# for such a row (:func:`_inputs_missing`).
_ITEM = PricingInput(Transaction, "template")

#: What pricing a DEFINITION reads, with no row: what its row on a day would
#: cost or what it states on a day (``cash_ledger.definition_cash_by_row``,
#: ``cash_ledger.stated_prices``; ruling#4162).  The same nodes
#: :data:`PRICING` composes under a row's ``template``, so a definition's
#: half of the graph has one spelling whichever root a loader selects
#: (task#2733).  The salary link and the settings rows are asked of every
#: definition (whether it owns its price, whether it is a loan's or a card's
#: payment), and
#: the series of every one but a derive-mode loan payment and a salary-linked
#: definition, which read none: the series' ``read_when`` asks the gate the
#: rules ask, so a definition loaded but for a series it never reads is
#: missing nothing (ruling#4594).
DEFINITION: Mapping[type, tuple[PricingInput, ...]] = {
    TransactionTemplate: _TRANSACTION_DEFINITION_INPUTS,
    TransferTemplate: _TRANSFER_DEFINITION_INPUTS,
}

# The money carried INTO a row (plan step balance:X-ax, ruling#4052): the
# settled envelopes a carry-forward linked into it, whose unspent budgets the
# row's amount adds (``_amount_source._resolve_transaction_amount``).  Read off
# every row, since no column of the row says whether one was: the link is on
# the source, and a second record of it here would be a second home (rule 14).
# A source's purchases and what prices its budget are read beneath it, and the
# envelopes carried into IT, level by level to the end of the chain.  Every
# linked source still carries: a deleted one holds no link
# (``ck_transactions_carry_not_from_a_deleted_row``).  The definition is a
# source's own node even though a source and its target name one definition
# (``fk_transactions_rolled_into``): a target its owner re-priced reads no
# definition, and its source still does.
_CARRIED_FROM = PricingInput(
    Transaction, "carried_from",
    (
        _ENTRIES,
        PricingInput(
            Transaction, "template", DEFINITION[TransactionTemplate],
            read_when=_names_its_pricing_relation,
        ),
        _ITEM,
    ),
    recurs=True,
)

#: What the amount RULES read: what a row's or a transfer's OWN amount is,
#: before any money carried into it (``cash_ledger.own_amounts_by_key``).
#: Each relationship only under a declaration, since rule 1 reads the row's
#: columns alone.  No paycheck is one: rule 2 finds a row's on the owner's
#: calendar by its id, and rule 4 dates an installment by the due date
#: (step#5219).
OWN_PRICING: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (
        PricingInput(
            Transaction, "template", DEFINITION[TransactionTemplate],
            read_when=_names_its_pricing_relation,
        ),
    ),
    Transfer: (
        PricingInput(
            Transfer, "template", DEFINITION[TransferTemplate],
            read_when=_names_its_pricing_relation,
        ),
    ),
}

#: What a row's or a transfer's amount IS reads (``cash_ledger.amounts_by_key``):
#: the rules' own inputs, and for a row the envelopes carried into it.  No
#: carry reaches a transfer.
PRICING: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (*OWN_PRICING[Transaction], _CARRIED_FROM),
    Transfer: OWN_PRICING[Transfer],
}

#: What a VALUATION reads: what an item is WORTH
#: (``cash_ledger.contributions_by_key``), the pricing graph plus what was
#: recorded for a settled one (``row_valuation.settled_figure``).
VALUATION: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (
        PricingInput(Transaction, RECORDED_KEY, read_when=_has_settled),
        *PRICING[Transaction],
    ),
    Transfer: (_MOVED, *PRICING[Transfer]),
}

#: What a SETTLE reads to say what it would book
#: (``transaction_service.settle_amounts_by_key``), and what a row's three
#: figures read (``cash_ledger.money_by_key``): what was recorded for every row,
#: whatever its status -- its purchases decide whether it settles from them, and are
#: what was spent of it -- and for a paid transfer, then the valuation's pricing graph
#: and the row's item.
SETTLEMENT: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (_ENTRIES, *PRICING[Transaction], _ITEM),
    Transfer: (_MOVED, *PRICING[Transfer]),
}

#: What the PLAN reads: what each still-planned item moves its account by
#: (``cash_ledger.planned_deltas``, ruling#4568), the pricing graph plus
#: a still-Projected expense's entries and item, the reservation's inputs.  It is not
#: :data:`VALUATION`, whose entries are a SETTLED row's record: a parent no
#: longer projected moves the plan by nothing, so its record is never read
#: here, and a projected expense's purchases are never read there.  A
#: transfer holds no purchase, so it reads the pricing graph alone.
PROJECTION: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (
        PricingInput(
            Transaction, RECORDED_KEY, read_when=_reserves_its_purchases,
        ),
        *PRICING[Transaction],
        PricingInput(
            Transaction, "template", read_when=_reserves_its_purchases,
        ),
    ),
    Transfer: PRICING[Transfer],
}


def _load_options(inputs: Iterable[PricingInput]) -> tuple:
    """Return the loader chains a select applies to load *inputs*.

    One chain per node, each node's ``beneath`` composed under it, and every
    node whatever its ``read_when``: a select of rows does not know which
    rule will price each one -- that is the amount model's own dispatch --
    and an option for a relationship no row in the set uses costs one empty
    ``SELECT ... IN ()``-shaped query at most, where a missing one costs a
    query per row.

    ``selectinload`` rather than ``joinedload`` but for a node marked
    ``joined``: two of the chains end in a COLLECTION, and a joined load over
    two collections multiplies the row count.  The object a ``joined`` node is
    read off holds one at most, so its join multiplies nothing.

    Args:
        inputs: Nodes of one table's graph.

    Returns:
        A tuple of SQLAlchemy loader options, splatted into ``Query.options``.
    """
    return tuple(_load_option(node) for node in inputs)


def _load_option(node: PricingInput):
    """Return the loader chain that loads *node* and all beneath it.

    A ``selectinload``, but a ``joinedload`` for a node marked ``joined``,
    which rides on the statement selecting the object that holds it.  A
    relationship that recurs is followed to the end of its chain, its
    ``beneath`` loaded at every level: one statement per input per LEVEL of
    the deepest chain the set holds, never one per row, and nothing beneath a
    level that holds no row.

    Args:
        node: A node of the declared graph.

    Returns:
        The SQLAlchemy loader option.
    """
    if node.joined:
        load = joinedload(_relation_of(node))
    else:
        load = selectinload(
            _relation_of(node),
            recursion_depth=_EVERY_LEVEL if node.recurs else None,
        )
    beneath = _load_options(node.beneath)
    return load.options(*beneath) if beneath else load


class _Missing(NamedTuple):
    """One object pricing would fetch for, and the inputs it would fetch.

    An entry of :func:`_inputs_missing`'s report, which the amount model's
    loader re-selects from the object's OWN table with the options of
    :attr:`inputs` alone (``cash_ledger._inputs._load_inputs``).

    Attributes:
        obj: A persistent row, transfer or definition, or an object one of
            them holds (a definition, a salary profile, a settings row, a
            price version, an entry).
        inputs: The nodes of its graph it misses, in declared order: each
            relationship the rules read off it that is not loaded and that
            the session's identity map cannot answer.  Empty where it misses
            only its own expired columns, which re-selecting it refreshes.
    """

    obj: object
    inputs: tuple[PricingInput, ...]


def _inputs_missing(
    rows: Iterable[object], graph: Mapping[type, tuple[PricingInput, ...]],
) -> list[_Missing]:
    """Return each object reading *graph* off *rows* would fetch for, with what it misses.

    **The test the amount model's loader asks** (ruling#4122 and
    ruling#4594).  Every object the graph reaches is judged on its own -- a
    row, the definition it holds, and the salary profiles, settings row,
    price series and entries beneath -- and each one pricing would issue a
    statement for is reported with the inputs IT misses: one of its own
    columns expired, or a relationship the rules read off it not loaded and
    not answerable from the session's identity map.  So the loader re-selects
    that object, from its own table, for exactly those inputs
    (finding#4577): a row whose definition lacks its series is not re-selected
    at all, the definition is, for its series alone, and an input an object
    holds is never read again.  An object missing nothing is not reported,
    and a set missing nothing reports nothing: pricing it costs no statement
    and so never flushes the session, exactly as before the loader existed.

    Exact in the three ways a statement can be avoided:

    * **only what the rules read** -- a node's ``read_when`` asks the rules'
      own question of the object (ruling#4594): a row that owns its
      figure is missing nothing but its own expired columns (task#4125's
      census: rule 1 reads only the columns), and a definition's price series
      only counts for one that states its price (neither a salary-linked
      definition nor a derive-mode loan payment reads one);
    * **the identity map counts** -- an unloaded many-to-one whose target the
      session already holds is answered from it, with no statement, which is
      what reading the relationship would have done
      (``get_history(..., PASSIVE_NO_FETCH)`` performs exactly that lookup
      and stores the object, so the read that follows is free);
    * **an object with no identity fetches nothing of its own** -- a pending
      or transient object's collections initialize empty and its
      many-to-ones are not loaded, so it is never reported, as the ruling
      says of a pending row.  What it HOLDS may be saved, though (a row built
      in memory on a saved definition), and pricing reads through it, so
      each object it holds is judged under its own graph: a row's definition
      under :data:`DEFINITION`'s nodes, which :data:`PRICING` composes
      beneath the row's link.  A DETACHED object has no session to fetch
      through, so it and what it holds are left alone, and pricing it raises
      where it always did.

    Each object is judged once per call under each graph it is reached by: a
    definition shared by a thousand rows is walked, and reported, once.  A row
    can be reached by two, as an item of the set and as an envelope carried
    into another item, and the second asks more of it (its purchases), so a
    verdict under one is never the other's answer.  It is reported once all the
    same, with what it misses under either, so nothing is re-selected twice.

    **The check itself never fetches, and that fixes when a condition is
    asked.**  A ``read_when`` reads the object's own columns and the nodes
    declared before it (the salary link or the settings row before the
    series), so
    :func:`_nodes_missing` asks it only while the object's columns are
    loaded and every node before it is loaded with everything beneath it
    reading free, by this walk or by the walk that judged it first.  Where
    one is not, the node counts unasked: the object, or one it holds, is
    already reported, so the set issues statements whatever this node's
    answer, and asking would read through the unloaded part, a statement
    (and a flush) of the check's own.  What counting unasked costs is a
    relationship loaded that the object's rule may not read, and the object
    re-selected for it: a re-priced row's definition, when the row's expired
    columns hide that it owns its figure or an earlier node of its graph
    (its entries) is missing too.  It never costs a statement for a set
    missing nothing.

    Args:
        rows: The rows (or definitions) to judge, each of a table *graph*
            names.
        graph: :data:`OWN_PRICING`, :data:`PRICING`, :data:`VALUATION`,
            :data:`SETTLEMENT`, :data:`PROJECTION` or :data:`DEFINITION`.

    Returns:
        The objects the loader must re-select, each once with what it misses, in
        the order the walk first reported them.

    Raises:
        KeyError: For a row of a table *graph* does not name.
    """
    judged: dict[tuple[int, int], bool] = {}
    report: dict[int, _Missing] = {}
    for row in rows:
        _reads_free(row, graph[type(row)], judged, report)
    return list(report.values())


def _reads_free(
    obj, inputs: tuple[PricingInput, ...], judged: dict[tuple[int, int], bool],
    report: dict[int, _Missing],
) -> bool:
    """Return whether reading *inputs* off *obj*, and all beneath it, fetches nothing.

    The recursive half of :func:`_inputs_missing`, one object at a time:
    judged by :func:`_nodes_missing` the first time this call reaches it,
    reported where it misses something of its own, and its verdict kept, so
    a later reach is answered without a second walk or a second report.

    Args:
        obj: A row, or an object a row's graph reaches.
        inputs: The nodes read off *obj*.
        judged: Each object already judged in this call, by its ``id()`` and
            that of the *inputs* it was judged under, with its verdict:
            ``True`` where it and everything beneath it read free.  The
            graph's tuples live as long as the module (:func:`_beneath`), so
            an ``id()`` names one.
        report: The call's report by each object's ``id()``, which *obj* joins
            where it misses something of its own.

    Returns:
        ``True`` when neither *obj* nor any object beneath it would issue a
        statement; ``True`` too for a detached object, which is left alone.
    """
    key = (id(obj), id(inputs))
    if key in judged:
        return judged[key]
    state = inspect(obj)
    free = True
    if state.persistent or state.pending or state.transient:
        expired = _has_expired_columns(obj)
        missing, held_free = _nodes_missing(
            obj, inputs, judged, report, askable=not expired,
        )
        if expired or missing:
            known = report[id(obj)].inputs if id(obj) in report else ()
            report[id(obj)] = _Missing(
                obj, known + tuple(node for node in missing if node not in known),
            )
        free = held_free and not expired and not missing
    judged[key] = free
    return free


def _nodes_missing(
    obj, inputs: tuple[PricingInput, ...], judged: dict[tuple[int, int], bool],
    report: dict[int, _Missing], *, askable: bool,
) -> tuple[tuple[PricingInput, ...], bool]:
    """Return the nodes of *inputs* *obj* misses, and whether all it holds reads free.

    Each node in its declared order: skipped where its ``read_when`` is
    asked and says the rules do not read it; missing where it is not loaded
    on a persistent *obj* (:func:`_holds`); otherwise each object it holds is
    judged under what is read beneath it (:func:`_beneath`).  A node of a
    pending or transient *obj* that is not loaded is no miss, since reading
    it fetches nothing.  The ``read_when`` is asked only while *askable*:
    once a node is missing or holds an object that does not read free, every
    later node counts unasked (:func:`_inputs_missing`).

    Args:
        obj: A row, or an object a row's graph reaches, persistent, pending
            or transient.
        inputs: The nodes read off *obj*.
        judged: As :func:`_reads_free` takes it.
        report: As :func:`_reads_free` takes it.
        askable: Whether *obj*'s own columns are loaded, so the first
            node's condition can be asked with no statement.

    Returns:
        ``(missing, held_free)``: the nodes *obj* misses, in declared order,
        and whether every object its loaded nodes hold reads free.
    """
    persistent = inspect(obj).persistent
    missing = []
    held_free = True
    for node in inputs:
        if askable and node.read_when is not None and not node.read_when(obj):
            continue
        if not _holds(obj, node.key):
            if persistent:
                missing.append(node)
                askable = False
            continue
        for held in _held(node, inspect(obj).dict[node.key]):
            if not _reads_free(held, _beneath(node), judged, report):
                held_free = askable = False
    return tuple(missing), held_free


def _holds(obj, key: str) -> bool:
    """Return whether *obj*'s relationship *key* is loaded, asking the identity map first.

    An unloaded many-to-one of a persistent object whose target the session
    already holds is answered with no statement
    (``get_history(..., PASSIVE_NO_FETCH)``, which stores the object it
    finds, so the read that follows is free); an unloaded collection, or a
    many-to-one whose target is not held or whose foreign key is expired,
    stays unloaded.

    Args:
        obj: A mapped object.
        key: One of its relationships' attribute names.

    Returns:
        ``True`` when reading the relationship issues no statement because
        its value is in the object's state.
    """
    state = inspect(obj)
    if key not in state.dict and state.persistent:
        get_history(obj, key, passive=PASSIVE_NO_FETCH)
    return key in state.dict


def _has_expired_columns(obj) -> bool:
    """Return whether reading one of *obj*'s own columns would refresh it.

    A persistent object whose column attributes are not all loaded: expired
    by a commit or an ``expire``, so its next column read issues a ``SELECT``
    of its own.  A pending or transient object has no row to refresh from.

    Args:
        obj: A mapped object.

    Returns:
        ``True`` when one of its columns is unloaded and it has an identity.
    """
    state = inspect(obj)
    return state.persistent and not state.unloaded.isdisjoint(
        state.mapper.column_attrs.keys(),
    )


def _held(node: PricingInput, value) -> tuple:
    """Return the objects *node*'s loaded relationship value holds.

    Args:
        node: The node whose relationship *value* is the loaded value of.
        value: A collection, or a scalar relationship's object or ``None``.

    Returns:
        The objects, empty for ``None``.
    """
    if _relation_of(node).property.uselist:
        return tuple(value)
    return () if value is None else (value,)
