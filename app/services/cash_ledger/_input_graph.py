"""
Shekel Budget App -- Cash ledger: WHICH RELATIONSHIPS pricing a row walks.

**One declared graph, and both of its readings** (plan step plan#4093, rulings
plan#4121, plan#4122, plan#4162 and plan#4568).  :data:`PRICING`,
:data:`VALUATION`, :data:`SETTLEMENT` and :data:`PROJECTION` state, per
table, the relationships each of the amount model's four questions about a
row reads -- what a row's amount IS, what it is WORTH, what a settle would
BOOK, and what a still-planned item moves its account by -- and
:data:`DEFINITION` what pricing a recurring definition with no row reads;
the amount model's load and its test for a missing input are both read off
them:

* :func:`_load_options` turns a graph into the ``selectinload`` options the
  amount model's loader re-selects with (``cash_ledger._inputs``);
* :func:`_rows_missing_an_input` turns the same graph into the test that
  loader asks: which of a set of rows pricing would fetch something for.

So the load and the test cannot name different relations, which is what made
the two a design rather than a convention: until plan#4093 the graph was
published as option sets for loaders to apply, advice the amount model never
applied itself; two loaders took it and the rest handed pricing what they had,
and a priced row cost a statement per input whenever its caller forgot
(finding BAL-511, three per row loaded bare).  **No loader applies pricing's
load since task plan#4569**, when the last two that did (the grid's rows and
the plan-item loader's transfers) came to load only what their own screens
read (rulings plan#4121, plan#4123), and the published sets went with their
last caller: ``pricing_load_options``, ``transfer_pricing_load_options``,
``valuation_load_options``, ``settlement_load_options`` and the rows'
``period_load_option``, which no amount rule read (finding BAL-477).

A DEFINITION's half of the graph (:data:`DEFINITION`, what pricing one walks
off the template) is the one the row-rooted graphs compose under the row's
link to it, so it has one spelling whichever root is read (plan#2733).  It
published two option sets of its own until plan#4236
(``template_pricing_load_options`` and its transfer twin), applied by the
Recurring and savings pages' loaders; those pages price their definitions as
one set since then, the definition doors load what they price, and the two
sets had no caller left.
:mod:`app.services.cash_ledger._amount_source` owns the four rules; this owns
the relationship graph those rules traverse, so a rule that starts reading a new
relationship adds it here in the same edit, and the amount model's loader gets
it.

**It is a member of the cash-ledger package since task plan#4596** (ruling
plan#4613), where it was the ``utils`` leaf ``app.utils.amount_relationships``
from plan step X-au-g-2c-2.  It sat below the package for one reader:
``app.services.loan_loaders``, a loan TERM primitive the cash ledger imports,
added the graph's pay-period node to its own queries
(:func:`~app.utils.amount_relationships.transfer_period_load_option`), and
``cyclic-import`` (R0401) forbids it asking the cash ledger for one, at module
level or at call time.  Every other reader of the graph is in this package, so
once no loader applied pricing's load (task plan#4569) that one option was
all the leaf held for anyone outside; it stays there, and the graph moved
beside the rules whose questions it asks.  The option is no longer read off
the graph's node: the two meet in no query, since nothing outside this
package applies the graph's options.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import inspect
from sqlalchemy.orm import QueryableAttribute, selectinload
from sqlalchemy.orm.attributes import PASSIVE_NO_FETCH, get_history

from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import amount_ownership, template_amount_service
from app.utils.balance_predicates import is_projected, settled_status_ids

from ._amount_rule import AmountRule, transfer_amount_rule


@dataclass(frozen=True)
class PricingInput:
    """One relationship the amount model reads, what it reads beneath, and when.

    A node of the declared graph.  :func:`_load_options` reads the
    relationship and ``beneath`` (one ``selectinload`` chain per node,
    unconditionally: a loader does not know which rule will price each row it
    selects), and :func:`_rows_missing_an_input` reads all three.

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
            rules' dispatch reads them in, and :func:`_misses` asks it only
            once it has found those loaded, so asking it fetches nothing.  It
            is what keeps the test exact (ruling plan#4122, "exactly as
            today"; ruling plan#4594): an object is missing nothing the rules
            do not read for it.
    """

    table: type
    key: str
    beneath: tuple[PricingInput, ...] = ()
    read_when: Callable[[object], bool] | None = None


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


def _names_its_pricing_relation(row) -> bool:
    """Return whether *row* declares the relation that prices it.

    The rules' first question, asked through the one function both
    classifiers ask it through
    (:func:`app.services.amount_ownership.owns_its_amount`, from
    ``cash_ledger._amount_rule.amount_rule`` and its transfer twin): a row
    that owns its figure is answered by rule 1 off its own columns and reads
    no relationship, and a row that does not reads its definition's graph.
    It read the column itself until task plan#4596, while this module was a
    ``utils`` leaf beneath that service (ruling plan#4613).

    Args:
        row: A :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.

    Returns:
        ``True`` when a relation prices the row.
    """
    return not amount_ownership.owns_its_amount(row)


def _priced_by_rule_4(xfer) -> bool:
    """Return whether rule 4 prices *xfer*, the one rule that reads its pay period.

    The rules' own dispatch (:func:`~._amount_rule.transfer_amount_rule`): a
    loan payment, in either mode, since ``_amount_source._loan_payment_cash``
    dates the installment off ``xfer.pay_period.start_date`` before it picks
    the derive or the manual arm.  Rules 1 and 3 read no period, so a
    transfer they price is missing nothing for want of one (ruling
    plan#4594).

    The dispatch reads the transfer's own column, then its definition and the
    definition's settings row: the ``template`` node declared before the
    period in :data:`PRICING`, which :func:`_misses` has found loaded before
    it asks.  A transfer that owns its figure is answered from the column
    alone, as the ``template`` node is skipped for it.

    Args:
        xfer: A :class:`~app.models.transfer.Transfer`.

    Returns:
        ``True`` when the transfer is a loan payment priced by rule 4.
    """
    return transfer_amount_rule(xfer) is AmountRule.LOAN_PAYMENT


def _has_settled(row) -> bool:
    """Return whether *row* is in the settled band, where its record is its worth.

    ``row_valuation.settled_figure``'s own first question, asked over the one
    producer of the band (:func:`~app.utils.balance_predicates
    .settled_status_ids`): a settled row is worth what it RECORDED, the sum of
    its entries, so a valuation reads them; any other row is worth its plan
    or nothing, and reads none.

    Args:
        row: A :class:`~app.models.transaction.Transaction`.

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
# * ``amount_versions`` -- the price series as of the day, read only for a
#   definition that STATES its price (``template_amount_service
#   .owns_its_amount``, the gate ``_definition_cash._stated_amount`` asks just
#   before every read of a series): rule 3, and rule 4's manual arm.  A
#   salary-linked transaction definition (rule 2) and a derive-mode loan
#   payment (rule 4's derive arm) read none (ruling plan#4594).  The gate
#   reads the salary link or the settings row, so the series is declared after
#   it.
_TRANSACTION_DEFINITION_INPUTS = (
    PricingInput(TransactionTemplate, "salary_profiles"),
    PricingInput(
        TransactionTemplate, "amount_versions",
        read_when=template_amount_service.owns_its_amount,
    ),
)
_TRANSFER_DEFINITION_INPUTS = (
    PricingInput(TransferTemplate, "settings"),
    PricingInput(
        TransferTemplate, "amount_versions",
        read_when=template_amount_service.owns_its_amount,
    ),
)

# A row's entries, the record a settled row is worth and the purchases and
# covering movement a settle books from.
_ENTRIES = PricingInput(Transaction, "entries")

#: What pricing a DEFINITION reads, with no row: what its row on a day would
#: cost or what it states on a day (``cash_ledger.definition_cash_by_row``,
#: ``cash_ledger.stated_prices``; ruling plan#4162).  The same nodes
#: :data:`PRICING` composes under a row's ``template``, so a definition's
#: half of the graph has one spelling whichever root a loader selects
#: (plan#2733).  The salary link and the settings row are asked of every
#: definition (whether it owns its price, whether it is a loan payment), and
#: the series of every one but a derive-mode loan payment and a salary-linked
#: definition, which read none: the series' ``read_when`` asks the gate the
#: rules ask, so a definition loaded but for a series it never reads is
#: missing nothing (ruling plan#4594).
DEFINITION: Mapping[type, tuple[PricingInput, ...]] = {
    TransactionTemplate: _TRANSACTION_DEFINITION_INPUTS,
    TransferTemplate: _TRANSFER_DEFINITION_INPUTS,
}

#: What the amount RULES read: what a row's or a transfer's amount IS
#: (``cash_ledger.amounts_by_key``).  Each relationship only under a
#: declaration, since rule 1 reads the row's columns alone; a transfer's pay
#: period only under rule 4, which dates a loan payment's installment off
#: it, and after the ``template`` node, since asking whether rule 4 prices a
#: transfer reads its definition and settings row.
PRICING: Mapping[type, tuple[PricingInput, ...]] = {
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
        PricingInput(Transfer, "pay_period", read_when=_priced_by_rule_4),
    ),
}

#: What a VALUATION reads: what an item is WORTH
#: (``cash_ledger.contributions_by_key``), the pricing graph plus a settled
#: row's entries (``row_valuation.settled_figure`` sums them).  A transfer's
#: record is its own column (``Transfer.settled_figure``), so it reads nothing
#: more.
VALUATION: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (
        PricingInput(Transaction, "entries", read_when=_has_settled),
        *PRICING[Transaction],
    ),
    Transfer: PRICING[Transfer],
}

#: What a SETTLE reads to say what it would book
#: (``transaction_service.settle_amounts_by_key``): every row's entries,
#: whatever its status -- its purchases decide whether it settles from them
#: and its covering movement holds a retained correction -- then the
#: valuation's pricing graph.
SETTLEMENT: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (_ENTRIES, *PRICING[Transaction]),
    Transfer: PRICING[Transfer],
}

#: What the PLAN reads: what each still-planned item moves its account by
#: (``cash_ledger.planned_deltas``, ruling plan#4568), the pricing graph plus
#: a still-Projected expense's entries, the reservation's input.  It is not
#: :data:`VALUATION`, whose entries are a SETTLED row's record: a parent no
#: longer projected moves the plan by nothing, so its record is never read
#: here, and a projected expense's purchases are never read there.  A
#: transfer holds no purchase, so it reads the pricing graph alone.
PROJECTION: Mapping[type, tuple[PricingInput, ...]] = {
    Transaction: (
        PricingInput(
            Transaction, "entries", read_when=_reserves_its_purchases,
        ),
        *PRICING[Transaction],
    ),
    Transfer: PRICING[Transfer],
}


def _load_options(inputs: Iterable[PricingInput]) -> tuple:
    """Return the ``selectinload`` chain a select applies to load *inputs*.

    One chain per node, each node's ``beneath`` composed under it, and every
    node whatever its ``read_when``: a select of rows does not know which
    rule will price each one -- that is the amount model's own dispatch --
    and an option for a relationship no row in the set uses costs one empty
    ``SELECT ... IN ()``-shaped query at most, where a missing one costs a
    query per row.

    ``selectinload`` throughout rather than ``joinedload``: two of the chains
    end in a COLLECTION, and a joined load over two collections multiplies the
    row count.

    Args:
        inputs: Nodes of one table's graph.

    Returns:
        A tuple of SQLAlchemy loader options, splatted into ``Query.options``.
    """
    return tuple(
        selectinload(_relation_of(node)).options(*_load_options(node.beneath))
        if node.beneath else selectinload(_relation_of(node))
        for node in inputs
    )


def _rows_missing_an_input(
    rows: Iterable[object], graph: Mapping[type, tuple[PricingInput, ...]],
) -> list[object]:
    """Return the rows of *rows* that reading *graph* would make fetch something.

    **The test the amount model's loader asks** (ruling plan#4122): a row is
    missing an input when pricing it would issue a statement -- one of its
    own columns is expired, or a relationship the rules read for it is not
    loaded and cannot be answered from the session's identity map, or the
    same holds of an object beneath one.  A row missing nothing costs
    pricing no statement and so never flushes the session, exactly as
    before the loader existed; a row missing something is what the loader
    re-selects.

    Exact in the three ways a statement can be avoided, so the loader never
    re-selects a row pricing would not have fetched for:

    * **only what the rules read** -- a node's ``read_when`` asks the rules'
      own question of the object (ruling plan#4594): a row that owns its
      figure is missing nothing but its own expired columns (plan#4125's
      census: rule 1 reads only the columns), a transfer's pay period counts
      only for a loan payment (rule 4), and a definition's price series only
      for one that states its price (neither a salary-linked definition nor
      a derive-mode loan payment reads one);
    * **the identity map counts** -- an unloaded many-to-one whose target the
      session already holds is answered from it, with no statement, which is
      what reading the relationship would have done
      (``get_history(..., PASSIVE_NO_FETCH)`` performs exactly that lookup
      and stores the object, so the read that follows is free);
    * **an object with no identity fetches nothing** -- a pending or transient
      object's collections initialize empty and its many-to-ones are not
      loaded, so it and everything beneath it are left alone, as the ruling
      says of a pending row.  A DETACHED row has no session to fetch through,
      so it is left alone too, and pricing it raises where it always did.

    Each object is judged once per call: a definition shared by a thousand
    rows is walked once, and a row whose definition another row was already
    found to miss needs nothing of its own for it, because re-selecting that
    other row fills the shared definition in.

    **The check itself never fetches, and that fixes the order a condition
    is asked in.**  A ``read_when`` reads the nodes declared before it (the
    definition before a transfer's period, the salary link or the settings
    row before the series), so :func:`_misses` asks it only when every
    object those nodes hold was found missing nothing, by this row's walk or
    by the walk that judged it first.  Where one was found missing, the
    node counts unasked: the object's own miss already re-selects a row, and
    asking would read through the unloaded object, a statement (and a flush)
    of the check's own making.

    Args:
        rows: The rows (or definitions) to judge, each of a table *graph*
            names.
        graph: :data:`PRICING`, :data:`VALUATION`, :data:`SETTLEMENT`,
            :data:`PROJECTION` or :data:`DEFINITION`.

    Returns:
        The rows the loader must re-select, in *rows*' order.

    Raises:
        KeyError: For a row of a table *graph* does not name.
    """
    judged: dict[int, bool] = {}
    return [row for row in rows if _misses(row, graph[type(row)], judged)]


def _misses(
    obj, inputs: tuple[PricingInput, ...], judged: dict[int, bool],
) -> bool:
    """Return whether pricing would fetch something for *obj* or beneath it.

    The recursive half of :func:`_rows_missing_an_input`, one object at a
    time, judged by :func:`_fetches_for` the first time this call reaches it
    and its verdict kept, so a later reach is answered without a second walk.

    Args:
        obj: A row, or an object a row's graph reaches.
        inputs: The nodes read off *obj*.
        judged: Each object already judged in this call, by ``id()``, with
            its verdict: ``True`` where it was found missing something.

    Returns:
        ``True`` when reading *inputs* off *obj* would issue a statement and
        this call had not judged *obj* before; ``False`` for an object
        judged before, whose miss belongs to the walk that judged it first.
    """
    if id(obj) in judged:
        return False
    judged[id(obj)] = missed = _fetches_for(obj, inputs, judged)
    return missed


def _fetches_for(
    obj, inputs: tuple[PricingInput, ...], judged: dict[int, bool],
) -> bool:
    """Return whether reading *inputs* off *obj* would issue a statement.

    Its own columns first, then each node in its declared order, then what
    each loaded node holds.  A node's ``read_when`` is asked only while every
    object held by the nodes before it is known to miss nothing -- found so
    here, or by the walk that judged it first (*judged*'s verdict) -- since
    the condition reads through them; once one is known to miss something,
    each later node counts unasked (:func:`_rows_missing_an_input`).

    Args:
        obj: A row, or an object a row's graph reaches.
        inputs: The nodes read off *obj*.
        judged: As :func:`_misses` takes it.

    Returns:
        ``True`` when reading *inputs* off *obj*, or off an object beneath it
        this call had not judged, would issue a statement.
    """
    state = inspect(obj)
    if not state.persistent:
        return False
    if _has_expired_columns(obj):
        return True
    known_loaded = True
    for node in inputs:
        if (
            known_loaded and node.read_when is not None
            and not node.read_when(obj)
        ):
            continue
        key = node.key
        if key in state.unloaded:
            get_history(obj, key, passive=PASSIVE_NO_FETCH)
        if key in state.unloaded:
            return True
        for held in _held(node, state.dict[key]):
            if _misses(held, node.beneath, judged):
                return True
            known_loaded = known_loaded and not judged[id(held)]
    return False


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
