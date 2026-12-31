"""
Shekel Budget App -- Dashboard: the shared bill query and bill dict.

The ONE Projected-expense item load the dashboard's two bill surfaces
read (the still-due totals, the balance account's items alone, and the
due-soon list, every item, both in :func:`~._pulse.compute_pulse_section`)
-- the set's own rows and the
expense legs of its transfers since leaf ``balance:X-bi-6-1b`` -- plus the
render-ready bill dict those items become, with the E-21 single-base entry
progress.  Defined here once rather than per producer, so the item set, the
eager loads and the Projected / expense / not-deleted filter cannot drift
apart.

Pure aggregation -- no Flask imports, no database writes.
"""

from decimal import Decimal

from sqlalchemy.orm import joinedload

from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.cash_flow_set import (
    CashFlowSet,
    Paychecks,
    PlanBand,
    PlanScope,
    load_plan_items,
)
from app.services.hand_paid_bills import HandPaidMark
from app.services.money_moved import purchases_of, recorded_load
from app.services.planned_and_spent import PlannedAndSpent
from app.services.saved_money_day import money_day_of
from app.services.transfer_legs import PlanItem, cell_key, parent_of


# ── Shared bill query and render-ready bill dict ───────────────────


def _query_unpaid_expense_rows(
    cash_flow: CashFlowSet,
    balance_ctx: BalanceContext,
    period_ids: list[int],
) -> list[PlanItem]:
    """Load the unpaid (Projected) expense items for a set of periods.

    The single load the dashboard's bill surfaces share -- the still-due
    totals and the due-soon list (both in
    :func:`~._pulse.compute_pulse_section`) -- so the item set, the
    eager-loads and the Projected / expense / not-deleted filter are defined
    exactly once rather than copied per producer (DRY).

    **The items are the PAYCHECK's across the owner's cash-flow set --
    checking and its cards -- not one account's** (developer ruling
    ``credit_card:R-CC16``, plan step CC-4-3), and since leaf
    ``balance:X-bi-6-1b`` (ruling **R-BAL86**) they are the set's OWN rows
    plus one LEG per transfer, read off the parent in ``budget.transfers``
    rather than off a shadow row: :func:`~app.services.cash_flow_set
    .own_rows_clause` selects every member's plan rows and no shadow, and
    each transfer the set touches in these periods is drawn from the side
    :func:`~app.services.cash_flow_set.leg_accounts_shown` names (ruling
    ``R-CC23``: once, from the balance line's side, when both endpoints are
    members).  It was ``Transaction.account_id == account_id``, then the
    paycheck-rows clause that carried the near-side shadow in as an expense
    row; the loader keeps both properties and selects no shadow row.

    **A transfer's EXPENSE leg is a bill; its income leg is not**
    (:func:`~app.services.transfer_legs.expense_legs`, the one spelling the
    Spending report shares).  The Gate B4b ruling read "a transfer-out shadow
    is an obligation the paycheck still owes on the member it leaves"; a leg
    states the same thing from its side rather than from a row's type: the
    from-side leg (money leaves) is kept, the to-side leg (money arrives)
    dropped.  A payment from the
    balance account to a card is therefore one obligation, on the balance
    line's side; a card -> checking transfer is none (the set shows it from
    the balance line, where it is an income leg); a transfer with one
    endpoint outside the set (card -> savings) shows from its member
    endpoint, as a checking -> savings transfer always has.

    **The due-soon list draws every item; the still-due totals count only
    the balance account's** (ruling#3524, task#3528):
    :meth:`~app.services.cash_flow_set.CashFlowSet.is_on_balance_account`
    answers no for a bill on the card, and the card's payment out of checking is
    what the totals count for it.

    **The dashboard's scope, stated once** (**step#2130**): the
    set, the scenario, these paychecks, still projected, expenses only --
    which :func:`~app.services.cash_flow_set.load_plan_items` takes from the
    pass's one answer to what is unpaid (step#5219), the bills and the
    transfers alike.  An empty period list loads nothing and
    issues no statement.

    Loading the purchases and joining the template avoid N+1 lookups when a
    consumer checks ``tracks_purchases`` or iterates purchases for the
    entries-aware still-due / progress computation.  Nothing is loaded beside a
    transfer: what its price reads the amount model's door loads (task#4569).

    Args:
        cash_flow: The owner's cash-flow set, whose members' items to load.
        balance_ctx: The dashboard's read pass, which says what is still unpaid.
        period_ids: The pay period ids to load items for.  An empty list
            yields an empty result.

    Returns:
        The unpaid items: the matching :class:`Transaction` rows by id, with
        ``category``, ``template`` and its purchases eager-loaded, then the expense
        legs of the matching transfers.
    """
    return load_plan_items(
        PlanScope(
            cash_flow=cash_flow,
            ctx=balance_ctx,
            window=Paychecks(tuple(period_ids)),
            band=PlanBand.PROJECTED,
            expenses_only=True,
            money_on=(),
        ),
        (
            joinedload(Transaction.category),
            joinedload(Transaction.template),
            recorded_load(),
        ),
    )


# ``_is_entry_tracked`` used to live here and is DELETED (pay-calendar plan
# step C2-f2e).  It was ``return txn.tracks_purchases`` -- a pass-through in
# front of the model property whose OWN docstring calls itself "the single
# source of truth for the 'is this an envelope / entry-capable row?' question
# across services, routes, and templates".  Its stated purpose was to keep this
# module's two readers from re-deriving the check inline "and so drift apart",
# and that purpose was already false: ``_pulse._row_still_due`` prices the same
# rows and reads ``txn.tracks_purchases`` directly, so there were two spellings
# and the centralising one covered neither of the surfaces that could disagree.
# A second door in front of a single source of truth is not centralisation; it
# is one more thing that can be pointed somewhere else.  All three sites read
# the property now.


def txn_to_bill_dict(
    txn: PlanItem, mark: HandPaidMark | None, contribution: Decimal, money: PlannedAndSpent,
) -> dict:
    """Build a bill dict for the dashboard bills template from a plan item.

    Used by :func:`~._pulse._due_soon` to produce one
    render-ready dict per due-soon bill.

    **The item is a row or a transfer leg** (leaf ``balance:X-bi-6-1b``),
    and every question below is one both shapes answer -- a leg reads its
    ``name``, ``due_date``, ``category`` and ``tracks_purchases`` off its
    parent, the last as ``False`` -- so there
    is no branch here on which it is.  The key ``id`` is its identity,
    :func:`~app.services.transfer_legs.cell_key` (a row's id, a leg's
    ``(transfer id, account id)``).  No key says which shape the item is:
    ``is_transfer`` did, read by no template or app code, until plan step
    ``balance:X-bi-6-5``'s fourth leaf deleted it (finding#2016,
    **ruling#2094**).

    Expects txn.template and txn.purchases to be accessible -- callers
    dealing with collections should eager-load them via selectinload
    /joinedload to avoid N+1 queries.

    E-21 / MED-03 / F-028 / F-056: for entry-tracked (envelope) bills
    the ``amount`` field is set from the row's resolved BUDGET so it shares
    the same declared base as ``entry_over_budget`` (built from the same
    figure in :func:`_entry_progress_fields`).  Non-entry-tracked rows show what
    the row CONTRIBUTES, and the money set aside for one-time expenses what is LEFT of
    it (:func:`_amount_listed`).

    **That contribution arrives as an ARGUMENT** (plan step X-au-c2).  It
    read ``txn.effective_amount``, a model property that could not answer
    for a row whose amount is DERIVED -- such a row stores no figure, and
    resolving a paycheck needs the owner's whole pay-period set, which no
    per-row property can hold.  The caller resolves the whole row set
    ONCE through :func:`app.services.cash_ledger.contributions_by_key` and
    indexes it here, so the paycheck engine runs once per read pass
    rather than once per bill (finding **N-228**).

    Args:
        txn: The row or transfer leg to convert.
        mark: How it stands for its owner to pay by hand, from
            :func:`~app.services.hand_paid_bills.mark_of`, which the Budget grid asks too;
            ``None`` for an item they do not, which a page never calls out (step#7066).
        contribution: What this row contributes, from the caller's
            :func:`~app.services.cash_ledger.contributions_by_key` map --
            ``0`` for a row that contributes nothing, the entered
            figure a SETTLED row RECORDED as moved, else the row's resolved
            amount.  Read only for a non-entry-tracked row; an envelope
            answers on its E-21 budget base instead.
        money: What the row's amount RESOLVES to, the E-21 declared base, and
            what was used of it, from the caller's
            :func:`~app.services.cash_ledger.money_by_key` map.  An ARGUMENT rather
            than a read of ``txn.estimated_amount`` since plan step X-au-c2b, for the reason
            the contribution beside it is one: under the amount model a derived
            row stores no figure in that column, and this is the second of the
            two questions a caller must resolve for a whole row set at once.

    Returns:
        Dict matching the bills template contract, including the
        entry progress fields from _entry_progress_fields.  ``money_day`` is the
        day its money moves (:mod:`app.utils.money_day`), which is ``due_date``
        but for a bill due on a day the bank is closed.
    """
    bill = {
        "id": cell_key(txn),
        "name": txn.name,
        "amount": _amount_listed(txn, contribution, money),
        "due_date": txn.due_date,
        "money_day": money_day_of(parent_of(txn)),
        "category_group": txn.category.group_name if txn.category else None,
        "category_item": txn.category.item_name if txn.category else None,
        "mark": mark,
    }
    bill.update(_entry_progress_fields(txn, money))
    return bill


def _amount_listed(
    txn: PlanItem, contribution: Decimal, money: PlannedAndSpent,
) -> Decimal:
    """Return the amount a due list draws for one bill.

    An envelope is listed at its budget, with what was bought of it beside that.  The
    money set aside for one-time expenses is listed at what is left of it alone
    (ruling#7572): the expenses that came out of it stand in the same list under their own
    names, so its whole amount beside theirs would be the same money twice.

    Args:
        txn: The row or transfer leg.
        contribution: What it contributes, for one that takes no purchases.
        money: The row's figures.
    """
    if parent_of(txn).takes_one_time_expenses:
        return money.left
    return money.planned if txn.tracks_purchases else contribution


def _entry_progress_fields(txn: PlanItem, money: PlannedAndSpent) -> dict:
    """Build the spending half of a bill dict: what was bought, and whether it is too much.

    ``entry_over_budget`` is read off the row's
    :class:`~app.services.planned_and_spent.PlannedAndSpent` (step#6232), the one
    value the grid's cell and the forecast read, against the row's RESOLVED
    amount.  :func:`txn_to_bill_dict` draws the amount cell on that same amount,
    so the bill's two figures and its colour share one base (E-21 / MED-03).

    Args:
        txn: The row or transfer leg to inspect, what was recorded for it loaded
            by the caller; a leg tracks no purchases.
        money: The row's figures, its resolved amount the E-21 base, worked out
            once for the whole row set by the caller.

    Returns:
        ``is_tracked`` (whether the item takes purchases in its paycheck),
        ``entry_total`` (what was spent on it) and ``entry_over_budget``.  The
        total is ``None`` where the item takes no purchases or holds none, which
        an envelope closed on one payment does not either: the page then shows
        the bill's amount alone, as it does for the money set aside for one-time
        expenses, whose amount is already what is left.
    """
    is_tracked = txn.tracks_purchases
    if (
        not is_tracked or not purchases_of(txn)
        or parent_of(txn).takes_one_time_expenses
    ):
        return {
            "is_tracked": is_tracked,
            "entry_total": None,
            "entry_over_budget": False,
        }
    return {
        "is_tracked": True,
        "entry_total": money.spent,
        "entry_over_budget": money.over > 0,
    }
