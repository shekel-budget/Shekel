"""
Shekel Budget App -- WHICH RELATIONSHIPS pricing a row walks.

**One declared graph, and both of its readings** (plan step plan#4093, rulings
plan#4121, plan#4122, plan#4162 and plan#4568).  :data:`PRICING`,
:data:`VALUATION`, :data:`SETTLEMENT` and :data:`PROJECTION` state, per
table, the relationships each of the amount model's four questions about a
row reads -- what a row's amount IS, what it is WORTH, what a settle would
BOOK, and what a still-planned item moves its account by -- and
:data:`DEFINITION` what pricing a recurring definition with no row reads;
every eager load and every test for a missing input is read off them:

* :func:`load_options` turns a graph into the ``selectinload`` options a
  loader applies, and the published option sets below
  (:func:`pricing_load_options` and its siblings) are its answers for one
  table each;
* :func:`rows_missing_an_input` turns the same graph into the test the amount
  model's own loader asks (``cash_ledger._inputs``): which of a set of rows
  pricing would fetch something for.

So the load and the test cannot name different relations, which is what made
the two a design rather than a convention: until plan#4093 the option sets were
advice the amount model never applied itself, two loaders took it and the rest
handed pricing what they had, and a priced row cost a statement per input
whenever its caller forgot (finding BAL-511, three per row loaded bare).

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
relationship adds it here in the same edit, and the amount model's loader and
every routed loader get it.

**It is a ``utils`` leaf rather than a member of the cash-ledger package, and
the reason is a tier rather than a preference.**  ``app.services.loan_loaders``
is one of the loan TERM primitives the cash ledger itself imports
(``cash_ledger._loan_installment`` -> ``load_loan_params`` /
``load_rate_changes`` / ``loan_payment_due_date``;
``cash_ledger._loan_pricing`` -> ``load_escrow_lines``), and plan step X-au-g-2a
moved rule 4's producer DOWN precisely so that arrow runs ONE way.  Its two
payment producers read ``budget.transfers`` and take their callers'
transfer-rooted loads -- :func:`transfer_pricing_load_options` for a caller
that prices the projected half -- plus :func:`transfer_period_load_option`
for their own sort key, and they cannot ask the cash ledger for either, at
module level or at call time, because ``cyclic-import`` (R0401) traces
function-level imports too.  *The loader that first needed this was the
shadow-income query, whose rows were all DERIVED transfer shadows; plan step
balance:X-bi-6-4b deleted it when the settled half moved onto transfers.*  A leaf both tiers
can reach is the same shape :mod:`app.services.row_valuation` already is, and
this one is smaller: it names SQLAlchemy, four models and one predicate leaf,
and no service at all.

:mod:`app.services.cash_ledger` re-exports the option sets, so a caller ABOVE
the amount model asks the model for its own load and only the tiers beneath it
name this module directly.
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
from app.utils.balance_predicates import is_projected, settled_status_ids


@dataclass(frozen=True)
class PricingInput:
    """One relationship the amount model reads, what it reads beneath, and when.

    A node of the declared graph.  :func:`load_options` reads ``relation`` and
    ``beneath`` (one ``selectinload`` chain per node, unconditionally: a loader
    does not know which rule will price each row it selects), and
    :func:`rows_missing_an_input` reads all three.

    **The relationship is named by its table and key and looked up when it
    is read**, never held as the attribute: ``salary_profiles`` is a
    BACKREF declared on :class:`~app.models.salary_profile.SalaryProfile`, so
    ``TransactionTemplate.salary_profiles`` does not exist until SQLAlchemy
    configures the mappers, which happens after this module is imported (the
    option builders here always read the attributes at call time for that
    reason).

    Attributes:
        table: The mapped class the relationship is declared on.
        key: The relationship's attribute name (``"template"``).
        beneath: The inputs read off the object (or each object) the
            relationship holds.
        read_when: The fact about the row that decides whether the rules read
            this relationship at all, or ``None`` when they always do.  It is
            read off the row's own columns, which the test has already found
            loaded, so asking it fetches nothing.  It is what keeps the test
            exact (ruling plan#4122, "exactly as today"): a row the rules
            price off its own columns is missing nothing they do not read.
    """

    table: type
    key: str
    beneath: tuple[PricingInput, ...] = ()
    read_when: Callable[[object], bool] | None = None

    @property
    def relation(self) -> QueryableAttribute:
        """The relationship attribute itself (``Transaction.template``).

        Returns:
            The instrumented attribute, read off :attr:`table` now.
        """
        return getattr(self.table, self.key)


def _names_its_pricing_relation(row) -> bool:
    """Return whether *row* declares the relation that prices it.

    The declaration the rules dispatch on first
    (``cash_ledger._amount_rule.amount_rule`` and its transfer twin): a row
    carrying no ``amount_source_id`` owns its figure, so rule 1 answers it
    off its own columns and reads no relationship, and a row carrying one
    reads its definition's graph.  The NULL test
    ``ck_transactions_amount_ownership`` is written over, the one
    :func:`app.services.amount_ownership.owns_its_amount` names; this leaf is
    beneath that service, so it reads the column.

    Args:
        row: A :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.

    Returns:
        ``True`` when a relation prices the row.
    """
    return row.amount_source_id is not None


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
# * ``amount_versions`` -- rule 3, the price series as of the day;
# * ``settings`` -- whether a loan payment's settings row hangs off a transfer
#   definition: rule 4's refinement (``cash_ledger.is_loan_payment_definition``),
#   its mode, its standing extra, and ``owns_its_amount`` for a payment that
#   follows its loan.
_TRANSACTION_DEFINITION_INPUTS = (
    PricingInput(TransactionTemplate, "salary_profiles"),
    PricingInput(TransactionTemplate, "amount_versions"),
)
_TRANSFER_DEFINITION_INPUTS = (
    PricingInput(TransferTemplate, "settings"),
    PricingInput(TransferTemplate, "amount_versions"),
)

# A transfer's pay period: rule 4's DERIVE arm dates the installment from the
# parent's period start (``loan_loaders.installment_for`` reads it eagerly, not
# only on its no-``due_date`` fallback).  A node of its own because
# :func:`transfer_period_load_option` publishes it alone.
_TRANSFER_PERIOD = PricingInput(
    Transfer, "pay_period", read_when=_names_its_pricing_relation,
)

# A row's entries, the record a settled row is worth and the purchases and
# covering movement a settle books from.
_ENTRIES = PricingInput(Transaction, "entries")

#: What pricing a DEFINITION reads, with no row: what its row on a day would
#: cost or what it states on a day (``cash_ledger.definition_cash_by_row``,
#: ``cash_ledger.stated_prices``; ruling plan#4162).  The same nodes
#: :data:`PRICING` composes under a row's ``template``, so a definition's
#: half of the graph has one spelling whichever root a loader selects
#: (plan#2733).  No node carries a ``read_when``, as under a row's link: the
#: salary link and the settings row are asked of every definition (whether it
#: owns its price, whether it is a loan payment), and the series of every one
#: but a derive-mode loan payment and a salary-linked definition, which read
#: none.  So the loader may fill a series pricing would not have read, at one
#: batched statement for the whole set.
DEFINITION: Mapping[type, tuple[PricingInput, ...]] = {
    TransactionTemplate: _TRANSACTION_DEFINITION_INPUTS,
    TransferTemplate: _TRANSFER_DEFINITION_INPUTS,
}

#: What the amount RULES read: what a row's or a transfer's amount IS
#: (``cash_ledger.amounts_by_key``).  Each relationship only under a
#: declaration, since rule 1 reads the row's columns alone.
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
        _TRANSFER_PERIOD,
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


def load_options(inputs: Iterable[PricingInput]) -> tuple:
    """Return the ``selectinload`` chain a select applies to load *inputs*.

    One chain per node, each node's ``beneath`` composed under it, and every
    node whatever its ``read_when``: a loader selecting rows does not know
    which rule will price each one -- that is the amount model's own dispatch
    -- and an option for a relationship no row in the set uses costs one
    empty ``SELECT ... IN ()``-shaped query at most, where a missing one
    costs a query per row.

    ``selectinload`` throughout rather than ``joinedload``: two of the chains
    end in a COLLECTION, and a joined load over two collections multiplies the
    row count.

    Args:
        inputs: Nodes of one table's graph.

    Returns:
        A tuple of SQLAlchemy loader options, splatted into ``Query.options``.
    """
    return tuple(
        selectinload(node.relation).options(*load_options(node.beneath))
        if node.beneath else selectinload(node.relation)
        for node in inputs
    )


def rows_missing_an_input(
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

    * **only what the rules read** -- a node's ``read_when`` is asked of the
      row, so a row that owns its figure is missing nothing but its own
      expired columns (plan#4125's census: rule 1 reads only the columns);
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
    judged: set[int] = set()
    return [row for row in rows if _misses(row, graph[type(row)], judged)]


def _misses(obj, inputs: tuple[PricingInput, ...], judged: set[int]) -> bool:
    """Return whether pricing would fetch something for *obj* or beneath it.

    The recursive half of :func:`rows_missing_an_input`, one object at a
    time: its own columns first, then each node the rules read for it, then
    what each loaded node holds.

    Args:
        obj: A row, or an object a row's graph reaches.
        inputs: The nodes read off *obj*.
        judged: The ``id()`` of every object already judged in this call,
            each counted as missing nothing more.

    Returns:
        ``True`` when reading *inputs* off *obj* would issue a statement.
    """
    if id(obj) in judged:
        return False
    judged.add(id(obj))
    state = inspect(obj)
    if not state.persistent:
        return False
    if has_expired_columns(obj):
        return True
    for node in inputs:
        if node.read_when is not None and not node.read_when(obj):
            continue
        key = node.key
        if key in state.unloaded:
            get_history(obj, key, passive=PASSIVE_NO_FETCH)
        if key in state.unloaded:
            return True
        if any(
            _misses(held, node.beneath, judged)
            for held in _held(node, state.dict[key])
        ):
            return True
    return False


def has_expired_columns(obj) -> bool:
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
    if node.relation.property.uselist:
        return tuple(value)
    return () if value is None else (value,)


def period_load_option():
    """Return the loader option for a row's PAY PERIOD -- one spelling.

    **It is no node of the pricing graph since plan#4093**, because no amount
    rule reads it: plan step X-au-f-2 moved rule 4's DERIVE arm onto the
    PARENT transfer's period, and the salary rule reads ``pay_period_id`` as
    a column.  :func:`pricing_load_options` applied it until then, kept for
    the reason finding **BAL-477** states -- the two batch loaders that took
    that set, through :func:`valuation_load_options`
    (``routes/grid/_items.py`` and ``cash_ledger._facts``), had not had their
    OTHER reads of the relationship censused -- and once the graph became
    the amount model's test for a missing input as well as its load, a node
    no rule reads would have made the loader re-select every row lacking a
    period.  So the two loaders applied it themselves beside the valuation's
    set, the same statement as before, and BAL-477's census is theirs.
    The fold's loader's half came back empty and its option went (plan
    step plan#4541): no reader of the fold's plan reads the relationship,
    its calendar files each row by ``pay_period_id``, so the grid's row
    loader is the one that still applies it.

    The option is stated HERE rather than written as
    ``selectinload(Transaction.pay_period)`` at each asker, and the reason is
    a failure mode rather than tidiness: two options naming one relationship
    path in one query merge when they are identical, and are a hard
    SQLAlchemy error when their strategies differ -- the history of
    ``loan_loaders.query_shadow_income`` (deleted at plan step
    balance:X-bi-6-4b) records that exact failure being how a duplicate load
    was found.  One producer makes the strategies unable to differ.

    Returns:
        The ``selectinload`` option for :attr:`Transaction.pay_period`.
    """
    return selectinload(Transaction.pay_period)


def transfer_period_load_option():
    """Return the loader option for a TRANSFER's pay period -- one spelling.

    The :class:`~app.models.transfer.Transfer`-rooted twin of
    :func:`period_load_option`, for the same reason (plan step X-bi-6a):
    :func:`app.services.loan_loaders.projected_income_legs` sorts on the
    parent's period start and adds this regardless of what its caller asked
    for, and :func:`transfer_pricing_load_options` names the same path for
    rule 4's DERIVE arm.  Two options naming one path with different
    strategies is a hard SQLAlchemy error; reading both off the graph's one
    node makes them unable to differ.

    Returns:
        The ``selectinload`` option for :attr:`Transfer.pay_period`.
    """
    (option,) = load_options((_TRANSFER_PERIOD,))
    return option


def pricing_load_options() -> tuple:
    """Return the loader options a caller resolving MANY rows should apply.

    :data:`PRICING`'s transaction graph as options: ``Transaction.template``
    and, beneath it, the definition's ``salary_profiles`` (rule 2's
    refinement asks whether an ACTIVE profile names it) and
    ``amount_versions`` (rule 3 resolves the series as of the row's own due
    date).  Every relationship is ``lazy="select"``.

    **The amount model applies it itself since plan#4093**: its set doors
    re-select the rows a caller handed in missing an input
    (:func:`rows_missing_an_input`), so a caller that forgets this costs a
    handful of statements for the whole set rather than a query per
    definition.  A loader still applies it where the rows serve other reads
    too, which saves the re-select.

    **One entry covering THREE relationships since plan#4093**, measured by
    walking the composed options rather than counted from this list.  The
    count's history follows, because a census is exactly the kind of claim
    that reads as complete.  It was two entries covering four from plan#2733
    (the template and its two collections, and ``Transaction.pay_period``),
    and plan#4093 moved the period out to the two loaders that took it
    (:func:`period_load_option` says why).  It was three entries covering the
    same four from plan step balance:X-bi-6-4d-2.

    At plan step X-au-f it was six chains, covering NINE relationships.  An
    adversarial review counted seven at plan step X-au-b after a first draft
    named two; the eighth was found by that step's own query-count control --
    **and a first draft of THIS sentence said TEN**, having added one chain and
    counted two relationships for it.  A census miscounted inside a paragraph
    about censuses reading as complete; caught by an adversarial review of
    plan step X-au-f, which listed the nine.
    **The tenth arrived at plan step X-au-f-2**, when ruling **R-BAL10** moved
    a loan payment's answer onto the PARENT: the derive arm dated its
    installment from the TRANSFER's two columns, so the chain it walked from a
    shadow was ``Transaction.transfer -> pay_period`` where it had been the
    shadow's own period.  *From plan step X-bi-6a the tuple held FOUR entries:
    the three ``Transaction.transfer -> ...`` chains were one entry composing
    :func:`transfer_pricing_load_options`, and the loader elements the tuple
    expanded to were NINE (five under ``Transaction.transfer``, three under
    ``Transaction.template``, and the period).*

    **That ``Transaction.transfer`` entry went at plan step
    balance:X-bi-6-4d-2, because it loaded nothing.**  Its three chains were a
    transfer's pricing graph composed under a shadow's link: the settings row
    rule 4's refinement asks after, the definition's price series rule 5 and
    rule 4's MANUAL arm priced through, and the period rule 4's DERIVE arm
    dated its installment from.  That step deleted the shadows, and no stored
    row named a transfer (``ck_transactions_names_no_transfer`` refused one
    until plan step ``balance:X-bi-6-5`` dropped the column), so a
    selectin load over the relationship met only NULL foreign keys and
    issued no ``SELECT`` -- measured, not argued, by that step's review and
    again by the lane: a scenario holding one transaction row and one
    transfer, its rows loaded under this set, issues the same statements with
    and without the entry, and none touches ``budget.transfers``.  Rule 5
    (``_amount_source._transfer_answer``) read ``txn.transfer`` lazily, which
    on a NULL foreign key issued no SQL either, until plan step
    ``balance:X-bi-6-5`` deleted the rule with the relationship.  A
    transfer's own pricing graph is
    :func:`transfer_pricing_load_options`, taken by the loaders that select
    ``budget.transfers``.

    **The per-ROW chains were a true N+1 and the per-DEFINITION ones are not**:
    a template's collections are identity-mapped, so 44 templates served 452
    rows on the 2026-08-12 production clone, while ``Transaction.transfer`` was
    one query per shadow.  That asymmetry is why this stopped being a paragraph
    of advice at plan step X-au-g-2c-2.  Before that step a shadow OWNED its
    figure, so ``amount_rule`` answered ``OWN`` off the column and never touched
    the relationship; from it a shadow was DERIVED -- **350 of them on
    production, measured 2026-09-01 at stamp ``a4c6f1d92b73``** -- so every
    surface that loaded one walked to its parent, and a loader that forgot paid
    per row, until plan step ``balance:X-bi-6-4d-2`` deleted the shadows and
    then the entry.

    Returns:
        A tuple of SQLAlchemy loader options, splatted into ``Query.options``.
    """
    return load_options(PRICING[Transaction])


def transfer_pricing_load_options() -> tuple:
    """Return the loader options a caller resolving MANY transfers should apply.

    :data:`PRICING`'s transfer graph as options (plan step **X-bi-6a**; its
    half, composed under ``Transaction.transfer``, until plan step
    ``balance:X-bi-6-4d-2``), split out because the parent is loaded in its
    own right: a still-projected transfer's two legs are DERIVED from the
    parent row rather than read off its shadow rows (ruling **R-BAL13**), so
    the loaders that feed a cash fold, a loan's forward plan and the
    investment contribution feeds select from ``budget.transfers`` and price
    each row as a transfer.  What that pricing walks, per row:

    * ``Transfer.template`` -> ``settings`` -- rule 4's refinement asks whether
      a loan payment's settings row hangs off the definition;
    * ``Transfer.template`` -> ``amount_versions`` -- rule 3 and rule 4's
      MANUAL arm price the definition's series as of the transfer's due date;
    * ``Transfer.pay_period`` -- rule 4's DERIVE arm dates the installment from
      the parent's period start
      (:func:`app.services.loan_loaders.installment_for` reads it eagerly, not
      only on its no-``due_date`` fallback), and the loan partition sorts on
      it.

    The first two are one entry composing the definition's half of the graph
    (:data:`DEFINITION`) since plan#2733; the set named the same four paths
    before and after (``Transfer.template``, its two relationships and the
    period; walked, 2026-11-02).  The amount model applies it itself since
    plan#4093, as :func:`pricing_load_options` says; the cash fold's
    transfer loader stopped applying it at plan step plan#4541, its plan
    door loading what it prices.

    ONE spelling of a transfer's pricing graph, and since plan step
    ``balance:X-bi-6-4d-2`` the one path to it.  :func:`pricing_load_options`
    composed exactly this tuple under ``Transaction.transfer``, the path a
    shadow took to its parent, so the two paths could not name different
    relationships; that step deleted the shadows, and then that entry, which
    loaded nothing once no row named a transfer.

    Returns:
        A tuple of SQLAlchemy loader options, splatted into ``Query.options``
        on a select rooted at :class:`~app.models.transfer.Transfer`.
    """
    return load_options(PRICING[Transfer])


def settlement_load_options() -> tuple:
    """Return the load a reader of a SETTLED row's RECORD needs: its entries.

    **The record is the row's entries** (plan step ``balance:X-bi-4b-1``,
    ruling **R-BAL80**): ``row_valuation.settled_figure`` sums them for every
    settled row, and ``status_seam.recorded_settlement`` / ``honoured_correction``
    read the covering movement among them.  A settled-only reader -- the loan
    ledger's event stream and its confirmed history, the asset and investment
    contribution passes -- prices nothing and so takes no pricing load, but it
    values every row through the record, so it takes THIS; through ``X-bi-4a``
    those readers stated ``options=()`` because the record was the row's own
    two columns, and the first cut of 4b-1 left them so, at one
    ``transaction_entries`` SELECT per settled payment on the loan walk (six
    on the production Mortgage, measured by that leaf's adversarial review).
    :func:`valuation_load_options` reads the same node, so the entries load
    has ONE spelling.

    Returns:
        A tuple of SQLAlchemy loader options, splatted into ``Query.options``
        or handed to a loader's ``options=``.
    """
    return load_options((_ENTRIES,))


def valuation_load_options() -> tuple:
    """Return the loads a CONTRIBUTION pass needs: pricing, plus the entries.

    :data:`VALUATION`'s transaction graph as options.  :func:`pricing_load_options`
    covers what the amount RULES read off a transaction row -- what a row's
    amount IS.  A pass that asks what a row is WORTH reads one more
    relationship on top: ``Transaction.entries``, for the envelope reservation
    (``cash_ledger._amounts._entry_aware_amount``) and for every settled row's
    record (``row_valuation.settled_figure``, which sums them since plan step
    ``balance:X-bi-4b-1``; a ``purchases``-basis close's before it) --
    :func:`settlement_load_options`, the one spelling of that load.

    **It is a separate function rather than more of the one above, because the
    two questions have two answers** -- the same split
    :mod:`app.services.cash_ledger._amount_source` and
    :mod:`app.services.cash_ledger._amounts` already are.  A caller that only
    resolves amounts (the grid's quick-edit fragment, a single-row render)
    should not pay for a purchase load it never reads.

    **It exists because two loaders came to state the same set** (plan step
    X-au-g-2c-2): ``routes/grid/page.py``'s window loader and
    ``cash_ledger._facts``'s fold loader both want entries beside the pricing
    relationships, and spelling that twice is what ``duplicate-code`` reported
    the moment the second one gained the pricing half.  The gate was right --
    two loaders feeding one valuation is one decision, not two.  Both applied
    :func:`period_load_option` beside it from plan#4093.  The fold's loader
    applies neither since plan step plan#4541 (ruling plan#4568): the fold
    prices its plan through ``cash_ledger.planned_deltas``, which loads
    what it reads over :data:`PROJECTION`, so the grid's row loader is the
    one left.

    Returns:
        A tuple of SQLAlchemy loader options, splatted into ``Query.options``.
    """
    return load_options(VALUATION[Transaction])
