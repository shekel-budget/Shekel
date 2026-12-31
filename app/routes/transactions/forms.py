"""
Shekel Budget App -- Transaction route package: read-only HTMX partials.

The GET routes that return display / edit / create form fragments for the
grid: the display cell, the quick-edit and full-edit popovers, and the
quick-create / full-create / empty-cell placeholders.  None of these
mutate state.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

from flask import render_template, request
from flask_login import current_user

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.ref import Status
from app.models.category import Category
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import (
    category_service,
    definition_delete,
    movement_account,
    pay_period_service,
    planned_rows_books,
    status_seam,
    transaction_service,
)
from app.services.account_resolver import resolve_cash_flow_set
from app.services.card_item import CARD_ITEM_WORDS, CardItemWords, item_kind_of
from app.services.card_today import date_left_by_a_move
from app.services.cash_flow_set import CashFlowSet
from app.services.balance_at import BalanceContext
from app.services.deleted_month_return import could_come_back
from app.services.cash_ledger import (
    AmountBasis,
    carried_on,
    carries_by_key,
    own_amounts_by_key,
)
from app.services.money_moved import (
    NamedMatch,
    matches_of,
    payments_of,
    purchases_of,
)
from app.services.pay_calendar import DerivedPeriod, FiledRow
from app.services.paycheck_leftover_service import paycheck_answer
from app.services.scenario_resolver import get_baseline_scenario
from app.services.unplanned_answer import answer_on, answer_to_add
from app.services.unplanned_paycheck import unplanned_paycheck
from app.utils.auth_helpers import require_owner
from app.utils.balance_predicates import is_cancelled
from app.utils.dates import display_today
from app.utils.digit_strings import integer_arg
from app.routes._period_options import period_move_options
from app.routes._paid_panel import row_undo
from app.routes._refused_press import RedrawnCard
from app.routes._render_helpers import (
    amounts_against,
    fragment_basis,
    paycheck_shown,
    render_transaction_cell,
)
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._field_updates import the_date_must_stay
from app.routes.transactions._helpers import (
    _changed_day_records_nothing,
    _get_owned_transaction,
    _resolve_owned_fks,
    _resolve_owned_period,
)


@transactions_bp.route("/transactions/<int:txn_id>/cell", methods=["GET"])
@require_owner
def get_cell(txn_id):
    """HTMX partial: return the display-mode cell content for a transaction."""
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_transaction_cell(txn)


@transactions_bp.route("/transactions/<int:txn_id>/quick-edit", methods=["GET"])
@require_owner
def get_quick_edit(txn_id):
    """HTMX partial: return the minimal inline amount input."""
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    own = _own_budget(txn, fragment_basis(txn))
    return render_template(
        "grid/_transaction_quick_edit.html",
        txn=txn,
        # What the row's OWN figure is NOW, which is what the field must be
        # primed with (plan step X-au-c2b; its own rather than its total since
        # plan step balance:X-ax, :class:`_OwnBudget`).  It read
        # ``txn.estimated_amount``, the COLUMN: on a derived row that is
        # empty, so the field would open BLANK and a save would book whatever
        # the user typed over a figure they never saw.  Priming it with the
        # resolved figure also makes the save honest -- typing the same number
        # back is a no-op, where accepting a blank would not be.
        #
        # A MAP the template indexes, not the scalar this first published: an
        # adversarial review measured that a missing scalar renders
        # ``value=""`` in SILENCE while a missing map raises, and these two
        # forms are the surfaces where an empty figure is POSTED BACK.  A
        # fallback that ships a blank into a save is the shape this whole step
        # exists to delete, so it may not survive on the edit doors.
        own_budgets=own.own,
        carried_in=own.carried,
    )


@transactions_bp.route("/transactions/<int:txn_id>/full-edit", methods=["GET"])
@require_owner
def get_full_edit(txn_id):
    """HTMX partial: return the full edit popover form.

    A transfer's popover is the TRANSFER's door (``transfers.get_full_edit``)
    since leaf ``X-bi-6-1``: the grid draws a transfer as a leg read off its
    parent and the leg's cell asks that door with its ``leg_account_id``.
    This door answered the transfer form for a SHADOW row until then; a
    shadow is no row this blueprint admits now
    (:func:`~app.routes.transactions._helpers._get_owned_transaction`).
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    return render_full_edit(txn, page_refusal=None)


def render_full_edit(txn, *, page_refusal, read_pass=None):
    """Render the full-edit popover for *txn* from its current state.

    **ONE render for the popover's GET and for its REDRAW** (plan step
    ``credit_card:CC-5-4a-5``, ruling **R-CC128**, developer 2026-10-04,
    "Redraw all"): a delete refused as out of date, over its dialog's
    purchases (ruling **R-CC131**), answers
    with this same card, drawn from what is true now, with the refusal above
    it, so every box and every caption on the redrawn card, and what it posts
    back, come from one moment.  Two
    renders would be two answers to what the card shows.

    Args:
        txn: The row, owner-established by the caller
            (:func:`~app.routes.transactions._helpers._get_owned_transaction`).
        page_refusal: :attr:`~app.exceptions.PageOutOfDate.facts` for a
            redraw, else ``None``.
        read_pass: The owner's pass of an answer that draws more than this card, opened
            after whatever the door wrote; ``None`` opens the card's own.

    Returns:
        The rendered ``grid/_transaction_full_edit.html``.
    """
    statuses = db.session.query(Status).all()
    # Pay periods power the in-popover period-move selector.  Only the
    # current and future periods are offered -- moving an expense into an
    # already-closed period is not a supported workflow -- but the row's
    # own period is always included so a transaction that currently sits
    # in a past period stays selected (and is not silently re-pointed at
    # the first current period on save).  Periods are per-user; the PATCH
    # handler re-checks ownership of the submitted id (F-029).
    # ONE derivation for this render, threaded -- the shape of ledger row
    # **P68**, closed by C2-f3c (two derivations of one owner's calendar in
    # one render, nothing holding the two equal; **P69** is its open
    # sibling): the
    # ``<select>`` below is built from it and so is the card's context line,
    # which names the row's OWN paycheck.  Asking twice would be two answers to
    # one question with nothing holding them equal.
    #
    # **The row is loaded BEFORE the calendar is derived**, and each
    # ``require_period`` caller owes its own statement of that order.  That
    # method documents TWO states that reach its refusal and BOTH are closed
    # here, which a first draft of this comment did not say -- it argued only
    # the first and read as a proof (adversarial review, 2026-08-31).
    #
    #   * **A picture from more than one moment** (finding **N-358**).  This
    #     door is a GET, so ``db_transaction`` binds it to ``REPEATABLE READ,
    #     READ ONLY`` -- both reads see one snapshot.  It is not a fragment
    #     that splits its own transaction: no ``write_transaction`` block runs
    #     on this path, which is what makes the GET argument sound where it is
    #     unsound on ``/grid``.
    #   * **A row filed in ANOTHER owner's pay period -- and the leg that
    #     closes it MOVED, exactly as this comment predicted it would.**
    #     ``_get_owned_transaction`` scoped on ``txn.pay_period.user_id``, so
    #     the calendar built from ``current_user.id`` below and the owner of
    #     the period the row names were the same BY CONSTRUCTION.  That door
    #     reads ``txn.user_id`` since plan step ``pay_calendar:C13-b`` and no
    #     longer proves anything about the row's PERIOD's owner -- and it does
    #     not have to: ``fk_transactions_owner_period`` (plan step ``C13-a``)
    #     makes a row whose paycheck belongs to someone else UNSTORABLE, so
    #     the equality this leg used to establish by asking is now a fact the
    #     schema will not let be false.  The leg is replaced, not lost.
    #
    # **One read pass for the render** (task#3095): the line saying a card is
    # left in credit reads its balance on a pass, and a pass derives the
    # owner's calendar for itself (``BalanceContext.calendar``) and prices the
    # row (``amounts_against``), so this render takes its one calendar and
    # the row's amounts from that pass rather than deriving each a second
    # time beside it.  Still after the row: the pass derives nothing until
    # asked.
    ctx = BalanceContext.build(current_user.id) if read_pass is None else read_pass
    calendar = ctx.calendar()
    periods = period_move_options(calendar, txn.pay_period_id)
    # The pass's one basis (memoized on it), two questions: what the row is
    # worth, and its own budget.
    amounts = amounts_against(txn, ctx.amounts())
    own = _own_budget(txn, ctx.amounts())
    # A PLACED row's item is edited HERE (ruling **R-BAL23**): its category
    # list and whether it may be made to repeat (:func:`_item_controls`).
    item_controls = _item_controls(txn)
    # The two ``is_last_row_of_its_definition`` readers below share ONE read:
    # the refusal's merchant-rule arm and the dialog's pair sentence want the
    # same answer, and the delete verb threads it the same way.
    last_row_of_definition = definition_delete.is_last_row_of_its_definition(txn)
    # The OWNER's accounts (this door is owner-only, so ``txn.user_id`` is
    # the requester), read once for their two readers: the "Paid from" picker
    # and the cards a Credit press could mean (task#3056).
    owner = movement_account.owner_accounts(txn.user_id)
    tender_accounts, tender_account_id = _tender_picker(txn, owner)
    credit_cards = movement_account.credit_cards(txn, owner)
    return render_template(
        "grid/_transaction_full_edit.html",
        card_id=full_edit_dom_id(txn.id),
        # The paycheck whose cell opened the card, so its Save lands there.
        shown_in=paycheck_shown(txn, ctx),
        card_item=item_controls.card_item,
        # A cancelled envelope draws its purchase list only where it holds one.
        holds_purchases=bool(purchases_of(txn)),
        # Where the money set aside for one-time expenses went (ruling#7572); ``None`` for
        # every other row.
        unplanned=unplanned_paycheck(txn, ctx),
        # What a one-time expense says of that money, in one line of words
        # (ruling#7574); ``None`` for a row that is not asked.
        unplanned_answer=answer_on(txn, ctx),
        # What this envelope's paycheck does with money left over, for the card's
        # two buttons; ``None`` where it offers none (step#6530).
        paycheck_answer=paycheck_answer(txn),
        # A date a move left on a card opens its box (ruling#2991).
        date_left_by_a_move=date_left_by_a_move(txn, calendar),
        # And whether the browser may let that box be emptied (step#6885).
        the_date_must_stay=the_date_must_stay(txn),
        page_refusal=page_refusal,
        # **What a paid row's page says of undoing it** (step#6229): what the
        # act is called, the payment it takes away, the bank line that payment is
        # matched to, which locks all of it (ruling#7314, ruling#7558), and why it
        # would be refused where it would.  ``None`` for a row that is not paid, whose
        # body is the planned one.
        undo=row_undo(txn, amounts.money[txn.id]),
        # **Why a cancelled row may not be planned again**, or ``None``: the
        # reason its card gives where Undo cancel would stand (ruling#6686),
        # and what the save's status door would refuse the press with.
        set_back_refusal=(
            planned_rows_books.revert_refusal(txn) if is_cancelled(txn) else None
        ),
        # **What the card holds once the payment has left it, when that is in
        # credit** (task#3095, ruling#3955): the card's balance today with the
        # payment left out, so a payoff already marked Paid shows as money the
        # card keeps.  ``None`` for no bill paid on a card, or a card left at
        # or below $0.00.
        left_in_credit=_left_in_credit(txn, ctx),
        # **Whether a settle would record $0.00**, so the card says there is
        # nothing to put on a credit card before Credit is pressed
        # (task#3056): what is left of the row's plan, which is what a settle stating no
        # figure books.  The card asks it only where Credit is offered.
        paid_records_nothing=amounts.money[txn.id].left == 0,
        txn=txn,
        categories=item_controls.categories,
        # The row's OWN paycheck, as the DERIVED value (plan step C4-a-5).  The
        # card printed ``txn.pay_period.label`` -- the ORM row's accessor, which
        # formats the STORED ``end_date`` -- while the ``<select>`` beside it
        # printed the derived one, so on a period whose stored end has gone
        # stale (findings **P12** / **P28**) one paycheck was labelled two ways
        # inside one card.  ``PayPeriod.label`` is deleted with this step, so
        # the wrong source is unreachable rather than merely unused.
        period=calendar.require_period(FiledRow.for_row(txn)),
        # **What the Credit press shows** (task#3056): whether
        # Credit is offered at all (``credit_offered``, the one predicate the
        # cell's C key and palette stamps ask too, task#3114); the
        # day it puts the row on the card, in its "Money moved on" box for
        # the owner to correct (``credit_day``); the cards it could mean, for
        # the card it names, the picker it offers with two or more, or the ask
        # to add one with none
        # (``credit_cards``, the producer the press itself asks).
        credit_offered=transaction_service.credit_offered(txn, credit_cards),
        credit_on=transaction_service.credit_day(txn),
        # What that box says when the day in it is changed and Save would leave
        # the bill unpaid: the door's own sentence, for the script to hold the
        # press with (step#5160).
        changed_day_records_nothing=_changed_day_records_nothing(txn),
        credit_cards=credit_cards,
        # See ``get_quick_edit`` for why the Estimated field is primed with the
        # RESOLVED amount rather than the column, and why it is a MAP.
        #
        # The Estimated field and what is carried on top of it.  See
        # ``get_quick_edit`` for why the field is primed with a RESOLVED figure
        # rather than the column, and why it is a MAP.
        own_budgets=own.own,
        carried_in=own.carried,
        # This card reads both maps of :class:`RenderAmounts`: ``budgets``, the
        # row's whole plan, is what an undone row is planned at again, and ``settled``
        # primes a paid row's amount box.  A draft of plan step
        # X-au-c3 drew that Actual box gated on ``locked`` and then deleted it as
        # unreachable -- every ``is_settled`` status is also ``is_immutable``,
        # so it rendered ``disabled`` on 100% of the rows it appeared on.
        # Being disabled WAS the defect: a lock protects a budget decision, and
        # what the bank took is an observation.
        budgets=amounts.budgets,
        settled=amounts.settled,
        # What the balance still expects of it, which the delete's question says: $50.00 of a
        # $120.00 bill with $70.00 paid, and what an envelope's purchases have left of it.
        still_to_come=amounts.money[txn.id].left,
        statuses=statuses,
        periods=periods,
        # The settle-day correction's bounds (rulings R-EJ / R-EL) -- see the
        # transfer branch above for why the clock is the display one and why the
        # floor comes from the seam's own function.
        today=display_today(),
        settle_day_min=pay_period_service.earliest_recordable_day(
            current_user.id,
        ),
        # Pre-hint (grid audit D2): the status dropdown disables transitions
        # the row cannot take.  ``offerable_status_ids`` is the state machine's
        # answer narrowed by the row's TYPE -- the map admits both Paid and
        # Received from Projected because it grades the status and never sees
        # ``transaction_type_id``, and exactly one of them is what an income or
        # an expense row settles as (plan step X-ap).
        allowed_status_ids=transaction_service.offerable_status_ids(txn),
        # Ruling **R-FF**: an amount is drawn where there is a payment to state one of.
        # An envelope closed on its purchases holds none, and closing one records none.
        # A row of a card's own item is its entries even once it holds none
        # (step#1038), so it offers no box either.
        amount_correctable=not (
            item_controls.card_item is not None
            or transaction_service.states_no_amount(txn)
        ),
        # **Why this row may NOT be deleted, or ``None``** (plan step
        # ``bank_import:X-gb``).  The card renders the delete control exactly
        # when this is ``None`` and prints the sentence when it is not, and
        # ``delete_transaction`` re-asks the same function as the
        # crafted-request backstop -- the layering every guard in
        # ``_gates`` uses, with the rule in the service and the screen
        # displaying its answer.
        delete_refusal=transaction_service.deletion_refusal(
            txn, last_row_of_definition=last_row_of_definition,
        ),
        # **What deleting it would take besides the row itself**
        # (:class:`~app.services.transaction_service.RowDeletion`), by the SAME
        # function the door's own verb calls over the SAME row.
        delete_preview=transaction_service.preview_deletion(
            txn, last_row_of_definition=last_row_of_definition,
        ),
        # The purchases under it that a bank line is matched to, which keep it from
        # being deleted: the reason stands in the button's place (ruling#7558).
        matched_purchases=_matched_purchases(txn),
        # Whether a repeating item's month, once deleted, is on its item's page to bring
        # back: the question says how (**ruling#7231**), or that it is for good
        # (**ruling#7240**).
        deleted_comes_back=txn.recurs and could_come_back(txn, ctx),
        # Money on a card did not leave "your account": the dialog says it
        # was spent (task#5095).
        has_money_on_a_card=movement_account.has_money_on_a_card(txn, owner),
        # **What the delete takes out of a LATER paycheck** (plan step
        # ``balance:X-ax``, **ruling#3979**): the unspent budget Carry
        # Forward Unpaid rolled on from this envelope goes with it, off a row
        # the dialog would otherwise never mention.  ``None`` for a row whose
        # delete moves no other paycheck.  Reopen's question says it too:
        # reopening the envelope undoes the same carry (**ruling#4901**).
        carried_on=carried_on(txn, ctx.amounts()),
        # **The "Paid from" picker** (plan step ``credit_card:CC-5-3``): the
        # accounts a payment under this row may have been paid from
        # -- the row's own first, then every account of the
        # OWNER's that holds cash (ruling#3227), and on a paid row the
        # owner's cards too (ruling#6496; the SAME tuple its gate asks,
        # ``movement_account.payment_accounts``) -- and which one to preselect: what the row
        # RECORDS as its tender (a paid row's payment's account, else the
        # row's own; ``status_seam.tender_account_id_of``), so an untouched
        # Save posts an echo the door drops.  The card
        # renders it only when there is a choice (ruling **R-CC34**).
        # Resolved for the OWNER (``txn.user_id``; this door is owner-only,
        # so the two coincide), as every picker is.
        tender_accounts=tender_accounts,
        tender_account_id=tender_account_id,
    )


def _left_in_credit(
    txn: Transaction, ctx: BalanceContext,
) -> "transaction_service.LeftInCredit | None":
    """Return the card a paid *txn* would leave in credit with its payment gone, or ``None``.

    Asked of a bill one payment paid.  With several each is asked for itself, on its own line.

    Args:
        txn: The row the card is drawn for.
        ctx: The page's read pass.
    """
    payments = payments_of(txn) if txn.status.is_settled else []
    if len(payments) != 1:
        return None
    return transaction_service.payment_leaves_in_credit(txn, payments[0], ctx)


class _ItemControls(NamedTuple):
    """What the full-edit card offers for editing a PLACED row's item.

    Attributes:
        categories: The category select's options, empty for a row that is
            not placed.
        card_item: The words of the card's own item it is (its Cash back,
            Interest or Fees; step#1038, step#1247), or ``None`` for any
            other, whose every control reads what that item is: its category
            files the card's money to come too, and it never stops tracking
            its entries, never repeats and takes no typed Actual.
    """

    categories: list[Category]
    card_item: "CardItemWords | None"


def _item_controls(txn: Transaction) -> _ItemControls:
    """Return what the full-edit card offers for editing *txn*'s item.

    A PLACED row's item is edited on the card (ruling **R-BAL23**; the
    controls **R-BAL36**): its category select offers the definition's own
    edit form's list (``list_categories_for_edit``): the owner's ACTIVE
    categories, an archived one not being a selectable target, plus the row's
    own category when THAT is archived, so an untouched save posts the
    category the row has rather than the first option a browser selects when
    the rendered one is missing.  A first draft copied the transfer branch's
    raw query and offered archived categories; found by adversarial review.
    Loaded only for such a row; every other row's category is its
    definition's (edited on the template form) or, until the family's
    cutover, a legacy row's own, which the popover has never offered.

    What happens to money left over and *Make this repeat* are offered for a
    placed row, but not for a row of a card's own item, which is its
    entries and never repeats (step#1038): the PATCH door and the item's edit
    form refuse each.

    Args:
        txn: The row, owner-established by the caller.

    Returns:
        The :class:`_ItemControls`: none for a row that is not placed, at no
        query.
    """
    if not txn.is_placed:
        return _ItemControls(categories=[], card_item=None)
    kind = item_kind_of(txn.template_id)
    return _ItemControls(
        categories=category_service.list_categories_for_edit(
            current_user.id, txn.category,
        ),
        card_item=None if kind is None else CARD_ITEM_WORDS[kind],
    )


class _MatchedPurchases(NamedTuple):
    """The purchases under a row that a bank line is matched to.

    Attributes:
        count: How many of its purchases are.
        matches: The matches they are in, each once, by the day its line posted.
    """

    count: int
    matches: tuple[NamedMatch, ...]


def _matched_purchases(txn: Transaction) -> "_MatchedPurchases | None":
    """Return which of *txn*'s purchases a bank line is matched to, or ``None``.

    Args:
        txn: The row the card is drawn for.

    Returns:
        The :class:`_MatchedPurchases`, or ``None`` where no line is matched to any.
    """
    found = matches_of([purchase.side.id for purchase in purchases_of(txn)])
    if not found:
        return None
    each_once = {match.match_id: match for match in found.values()}
    return _MatchedPurchases(
        count=len(found),
        matches=tuple(sorted(
            each_once.values(),
            key=lambda match: (match.line.posted_on, match.match_id),
        )),
    )


class _CarriedIn(NamedTuple):
    """One "+ $X carried from <paycheck>" line beside an amount box.

    Attributes:
        amount: What the envelope carried in, above zero.
        payday: The start of the paycheck it was carried from.
    """

    amount: Decimal
    payday: date


class _OwnBudget(NamedTuple):
    """What an edit form's amount box states, and what sits on top of it.

    **An amount typed on a row holding carried money is the row's OWN budget**
    (plan step ``balance:X-ax``, **ruling#3978**).  The box opened on the
    row's TOTAL until then: on an envelope worth ``$257.60``, ``$100.00`` of it
    its own and ``$157.60`` carried in, a Save stating ``$257.60`` as the own
    figure would have counted the carried money twice (``$415.20``).  So the
    box and the rendered figure posted beside it are the own figure, the carry
    is said beside them, and the cell shows the total.

    Both are maps the template indexes, for the reason :func:`get_quick_edit`
    states: a missing map raises where a missing scalar posts a blank.

    Attributes:
        own: ``{row id: the row's own amount}``.
        carried: ``{row id: the lines to say beside it}``, earliest paycheck
            first; empty when nothing is carried in.
    """

    own: dict[int, Decimal]
    carried: dict[int, tuple[_CarriedIn, ...]]


def _own_budget(txn: Transaction, basis: AmountBasis) -> _OwnBudget:
    """Return *txn*'s own amount and the money carried into it, for an edit form.

    An envelope that spent its whole budget is linked too
    (**ruling#3976**) and carries nothing, so it has no line to say.

    Args:
        txn: The row the form edits.
        basis: The form's basis (:func:`~app.routes._render_helpers.fragment_basis`).

    Returns:
        The :class:`_OwnBudget`, one entry per map.

    Raises:
        AmountUnresolvable: From the amount model, for a row or an envelope
            carried into it whose rule cannot answer.
    """
    lines = sorted(
        (
            _CarriedIn(carry.amount, carry.source.pay_period.start_date)
            for carry in carries_by_key([txn], basis)[txn.id]
            if carry.amount > 0
        ),
        key=lambda line: line.payday,
    )
    return _OwnBudget(
        own=own_amounts_by_key([txn], basis), carried={txn.id: tuple(lines)},
    )


def full_edit_dom_id(txn_id):
    """Return the ``id`` of a row's full-edit card -- what a redraw replaces.

    Spelled once for the card's root (``card_id``) and the redraw that
    targets it (:func:`redraw_full_edit`, ruling **R-CC128**).

    Args:
        txn_id: The row's id.

    Returns:
        The DOM id.
    """
    return f"txn-full-edit-{txn_id}"


def redraw_full_edit(txn_id, facts):
    """Re-read a row after a refused press and draw its card again (ruling **R-CC128**).

    The transaction popover's half of
    :func:`app.routes._refused_press.answer_refused_press`, which has rolled
    the press back before calling this, so the row is read as it stands.

    Args:
        txn_id: The row the press named.
        facts: :attr:`~app.exceptions.PageOutOfDate.facts`, drawn above the
            card.

    Returns:
        The :class:`~app.routes._refused_press.RedrawnCard`, or ``None`` when
        the row is no longer the requester's to draw -- the ownership door's
        own answer (:func:`_get_owned_transaction`).
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return None
    return RedrawnCard(
        full_edit_dom_id(txn_id), render_full_edit(txn, page_refusal=facts),
    )


def _tender_picker(txn, owner):
    """Return ``(accounts, selected id)`` for the popover's "Paid from" picker.

    The accounts a payment under *txn* may NAME
    (:func:`~app.services.movement_account.payment_accounts` over the
    OWNER's accounts, the tuple Paid and the correction gate on) **plus the account the
    row RECORDS when that is no longer among them** -- an account the owner
    has since archived.  The same shape this route gives an archived category one
    block up, and for the same reason: a ``<select>`` whose preselected
    value is missing submits its FIRST option, so without this arm an
    untouched Save on a checking bill paid from a since-archived savings
    account would post checking, read as a CORRECTION (not the echo the
    door drops), re-point the payment onto checking and release both
    clearing links -- and the documented unlock path (Status = Projected)
    would be refused for a tender nobody changed.  Found by the neutral
    review of plan step ``credit_card:CC-5-3``, over a since-archived card.
    The recorded account never reaches the gate: an
    echo of it is dropped before the gate is asked
    (``status_seam.tender_for_status``).

    Args:
        txn: The row the popover is drawn for, with what moved for it loaded.
        owner: The row OWNER's
            :class:`~app.services.movement_account.OwnerAccounts`, read once
            by :func:`render_full_edit` for this picker and the Credit press.

    Returns:
        The accounts to offer and the id to preselect.
    """
    accounts = movement_account.payment_accounts(txn, owner)
    recorded_id = status_seam.tender_account_id_of(txn)
    if recorded_id not in {account.id for account in accounts}:
        accounts = (*accounts, db.session.get(Account, recorded_id))
    return accounts, recorded_id


# ---- the empty-cell family ------------------------------------------
#
# The three fragments a cell with no transaction in it can show -- the dash,
# the quick-create input, the full-create popover -- are all addressed by the
# same coordinate, so they resolve it through one function.


class _GridCell(NamedTuple):
    """The grid coordinate one of the three empty-cell fragments renders for.

    Produced by :func:`_resolve_grid_cell`, the query-string prefix that
    :func:`get_quick_create`, :func:`get_full_create` and
    :func:`get_empty_cell` share: all three read the same four ids and
    ownership-check the same three of them, and until plan step **C2-f3e**
    each wrote that out for itself.

    Attributes:
        category: The row's :class:`~app.models.category.Category`, proved to
            belong to the requester.
        period: The column's paycheck, as the owner's own calendar answered it --
            one this owner holds by construction rather than one a comparison let
            through.  Its ``budget.pay_periods`` id is what
            the two create forms POST back as ``pay_period_id``, so it is the
            paycheck any row created from this cell is funded by.
        account: The viewed :class:`~app.models.account.Account`, proved to
            belong to the requester.
        transaction_type_id: Income or expense.  A reference-table id and so
            not ownership-checked; that it is also unvalidated is one of the
            ``request.args.get(..., type=integer_arg)`` sites plan step
            ``balance:X-ah`` owns.
    """

    category: Category
    period: DerivedPeriod
    account: Account
    transaction_type_id: int


def _resolve_grid_cell():
    """Resolve and ownership-check the grid cell this request's query names.

    Plan step **C2-f3e**, closing ledger row **P51**.

    **The period is answered by the OWNER'S CALENDAR, and that is what makes
    the ownership check structural.**  It was a fourth
    :func:`_resolve_owned_fks` spec -- fetch ``budget.pay_periods`` by primary
    key, then compare ``row.user_id`` against the requester.  A calendar holds
    ONE owner's whole schedule and nothing else, so an id that is not in it is
    not this owner's, and a single lookup answers "no such period" and "not
    yours" with the identical 404 the security response rule asks for.  There
    is no comparison left for a later edit to drop.  This is the shape plan
    step C2-f2b put on ``grid.partials.phone_figures`` and plan
    step C2-f3c put on ``_resolve_carry_forward_context`` one module over.

    **It did NOT take the last ORM ``PayPeriod`` out of this blueprint, and a
    first draft of this paragraph claimed it did.**  Measured with
    ``tests._test_helpers.pay_periods_hydrated``: after C2-f3e
    ``/transactions/<id>/cell``, ``/quick-edit`` and ``/full-edit`` each still
    hydrated exactly one, because :func:`._helpers._get_owned_transaction`
    walked ``txn.pay_period.user_id`` -- one of the ELEVEN such comparisons
    ledger row **P75** counted, beside EIGHT more that fetched the row by
    primary key.  **Plan step ``pay_calendar:C13-b`` retired all nineteen**,
    and what it did to THESE three is documented where the hydration now
    happens: :func:`app.routes._render_helpers.render_transaction_cell`, which
    reads ``pay_period.start_date`` for the due caption and used to get it
    free off the ownership walk.  The count did not fall; the load MOVED, and
    that docstring carries the re-measurement.

    **What it costs, stated rather than glossed**, because the honest
    comparison is not free: a primary-key ``session.get`` becomes
    :func:`~app.services.pay_calendar.calendar_for`'s two queries and a
    derivation over the owner's whole payday set.  That is once per fragment
    request, where the page that offers the fragment already derives one per
    render, and the two cheap probes are ordered FIRST so a request naming a
    foreign category or account is refused before any of it runs.  No row
    count is quoted here on purpose: the owner's payday set GROWS as the
    rolling top-up extends the schedule, and eleven docstrings in this
    repository already state that moving number, ten of them at a value it has
    since passed.

    Returns:
        ``(cell, None)`` on success, or ``(None, (message, 404))`` on the
        first ownership failure -- a Flask response tuple the caller returns
        directly to HTMX.  The paycheck carried is the DERIVED one and never the
        id off the query string, so no unchecked value can reach a form
        even if a later edit moves the guard.

    Raises:
        PayCalendarError: The owner's paydays cannot define a calendar (see
            :func:`~app.services.pay_calendar.calendar_for`).  Uncaught, as it
            is at every other route that derives one: the grid page these
            fragments are swapped into derives its own calendar to render at
            all, so an owner who can reach this door has one that derives.
    """
    category_id = request.args.get("category_id", type=integer_arg)
    period_id = request.args.get("period_id", type=integer_arg)
    account_id = request.args.get("account_id", type=integer_arg)
    transaction_type_id = request.args.get(
        "transaction_type_id", type=integer_arg,
        default=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
    )

    # Ownership: prevent IDOR -- return the identical 404 for "does not exist"
    # and "belongs to another user" so an attacker cannot distinguish the two
    # cases and enumerate another user's category names.  See audit finding H1.
    objs, err = _resolve_owned_fks([
        (Category, category_id, "Not found"),
        (Account, account_id, "Not found"),
    ])
    if err is not None:
        return None, err

    # The lookup and its forensic half are ``_resolve_owned_period``'s since
    # plan step ``pay_calendar:C13-b``, which gave this shape a name so the
    # three WRITE doors could take it too.  They were silent -- they ran
    # through ``_resolve_owned_fks`` -- and now share this one's
    # ``log_refused_lookup`` call, which is that helper's own stated rule: an
    # owner-scoped lookup cannot tell "no such row" from "not yours", which is
    # the stronger security property and exactly why it must not also mean no
    # trail.  The body stays this blueprint's uniform ``"Not found"`` so a
    # fragment's 404 still says nothing about WHICH of its four ids was wrong.
    period, err = _resolve_owned_period(period_id, "Not found")
    if err is not None:
        return None, err

    return _GridCell(
        category=objs[Category],
        period=period,
        account=objs[Account],
        transaction_type_id=transaction_type_id,
    ), None


@transactions_bp.route("/transactions/new/quick", methods=["GET"])
@require_owner
def get_quick_create():
    """HTMX partial: return a quick-create input for an empty cell.

    Query params: category_id, period_id, account_id, transaction_type_id.
    """
    cell, err = _resolve_grid_cell()
    if err is not None:
        return err

    # Look up the baseline scenario for hidden fields.  Not part of the cell
    # coordinate: :func:`get_empty_cell` renders a dash for an owner who has
    # none, and answering it 400 would be a new refusal rather than a shared
    # one.
    scenario = get_baseline_scenario(current_user.id)
    if not scenario:
        return "No baseline scenario", 400

    return render_template(
        "grid/_transaction_quick_create.html",
        category=cell.category,
        # The ID, not the row -- the whole ``PayPeriod`` was being carried for
        # this one integer (plan step C2-f3e, ledger row **P51**), which left
        # the three create partials stating their period contract two ways.
        period_id=cell.period.period_id,
        account_id=cell.account.id,
        scenario_id=scenario.id,
        transaction_type_id=cell.transaction_type_id,
    )


@transactions_bp.route("/transactions/new/full", methods=["GET"])
@require_owner
def get_full_create():
    """HTMX partial: return the full create popover form.

    Query params: category_id, period_id, account_id, transaction_type_id.

    **The form offers an ACCOUNT PICKER over the owner's cash-flow set**
    (plan step ``credit_card:CC-4-2``, ruling **R-CC16**): the cell's
    ``account_id`` is the balance line of the grid that opened the popover,
    and the set it HEADS --
    :func:`~app.services.account_resolver.resolve_cash_flow_set` with that
    id as the override, the resolution ``/grid?account_id=`` makes -- is
    what the picker lists, that account selected.  A member heads the whole
    set (checking and its cards); an owned cash-flow account outside it
    (savings) heads a set of one.

    **An id the grid resolver would NOT put on the line -- a loan, an
    archived account, or any id for an owner with no grid-eligible account
    -- is the cell's own set of one, never the primary's set.**  This is a
    WRITE form: it carries the account it was opened with and the create
    door decides, exactly as it decides the quick-create's hidden input.
    The grid PAGE falls through to the primary for the same crafted URL,
    and a first draft copied that; the review named the difference (two
    create doors answering one id two ways) and the developer ruled
    2026-09-18: carry the id, let the door refuse -- a write never
    re-targets silently.  **What that door refuses today is narrower than
    the ruling's premise said**: a foreign account is 404 and an amortizing
    loan is 422 (``create._reject_transaction_on_loan``), but an ARCHIVED
    account is ADMITTED -- neither create door reads ``is_active`` -- so a
    crafted id for one lands a plan row on an account no grid surface loads.
    Pre-existing at both doors (the quick-create carried the same id
    before this step), found by CC-4-2's re-review, reported to the
    developer and the coordinator as a candidate ledger row rather than
    closed here.  Only a crafted URL reaches any of this: the empty cell
    names the page's balance line, which the resolver admitted.

    ONE member renders the hidden input the form always carried, so the
    pre-card popover is byte-identical.  The quick-create keeps its hidden
    default: it is the one-keystroke path.
    """
    cell, err = _resolve_grid_cell()
    if err is not None:
        return err

    scenario = get_baseline_scenario(current_user.id)
    if not scenario:
        return "No baseline scenario", 400

    cash_flow = resolve_cash_flow_set(
        current_user.id, current_user.settings, cell.account.id,
    )
    if cash_flow is None or cash_flow.balance.id != cell.account.id:
        cash_flow = CashFlowSet.single(cell.account)
    # No ``statuses``: the create form has no status control -- a new
    # transaction is born Projected (the create route assigns it), so there is
    # nothing for the user to pick.  Status changes happen later through the
    # mark-done / cancel / credit / full-edit actions on the saved row.
    return render_template(
        "grid/_transaction_full_create.html",
        category=cell.category,
        # The ID, not the row -- see :func:`get_quick_create`.
        period_id=cell.period.period_id,
        # The cell's own account in every case (the docstring's rule); the
        # set's balance is that account by construction above.
        account_id=cell.account.id,
        accounts=cash_flow.members,
        # What the new expense will say of Unplanned money (ruling#7574), ``None``
        # where it is not asked.
        unplanned_answer=answer_to_add(
            cell.account, cell.period,
            BalanceContext.build(current_user.id, as_of=display_today()),
            is_income=ref_cache.transaction_type_is_income(cell.transaction_type_id),
        ),
        scenario_id=scenario.id,
        transaction_type_id=cell.transaction_type_id,
    )


@transactions_bp.route("/transactions/empty-cell", methods=["GET"])
@require_owner
def get_empty_cell():
    """HTMX partial: return the empty cell placeholder.

    Used by Escape key to revert a quick-create form back to the dash.
    Query params: category_id, period_id, account_id, transaction_type_id.
    """
    cell, err = _resolve_grid_cell()
    if err is not None:
        return err

    return render_template(
        "grid/_transaction_empty_cell.html",
        category=cell.category,
        # IDS, not rows.  The partial builds one URL and reads nothing else off
        # either; its other render entry -- the desktop grid macro -- has only
        # a ``DerivedPeriod`` to give it since plan step C2-f2b.  The ACCOUNT
        # moved the same way here: both callers hold an ORM row, so it was not
        # the two-types defect **P51** records, but it was the same whole row
        # carried for one integer, and leaving it made the family's contract
        # false in its own header comment.
        period_id=cell.period.period_id,
        account_id=cell.account.id,
        txn_type_id=cell.transaction_type_id,
    )
