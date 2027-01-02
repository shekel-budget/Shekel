"""
Shekel Budget App -- The window a bill, an envelope or a deposit opens on the grid.

One window for all three, unpaid, paid, on a card or skipped (step#7758, ruling#7757):
the name and when it is due, the amount, the act it was opened for, and the rest behind
Edit, Move and three dots.  What can be done with the item, and why not, is
:mod:`app.services.item_acts`'s one list; this module reads what that list and the
window's boxes need, and ``templates/item_window/_row.html`` draws them.

**One render for the window's opening and for every redraw**: a press refused as out of date
(ruling **R-CC128**, "Redraw all"), and a purchase added, changed or deleted
(``routes.entries``), which changes what the window says of closing, skipping and undoing the
envelope and not its list alone.  So every box on it and everything it posts back come from
one moment.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from flask import render_template
from flask_login import current_user

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.routes._grid_cells import box_drawn
from app.routes._paid_panel import row_undo
from app.routes._period_options import near_paychecks, period_move_options
from app.routes._popup_act import changed_day_records_nothing
from app.routes._purchase_list import purchase_list_of
from app.routes._refused_press import RedrawnCard
from app.routes._render_helpers import amounts_against, cell_shown, fragment_of
from app.routes.transactions._field_updates import the_date_must_stay
from app.routes.transactions._helpers import _get_owned_transaction
from app.services import (
    category_service,
    definition_delete,
    definition_edit,
    item_acts,
    movement_account,
    pay_period_service,
    planned_rows_books,
    status_seam,
    transaction_service,
)
from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext
from app.services.card_today import date_left_by_a_move
from app.services.cash_ledger import (
    AmountBasis,
    carried_on,
    carries_by_key,
    own_amounts_by_key,
)
from app.services.deleted_month_return import could_come_back
from app.services.figure_notes import figure_notes_by_key
from app.services.money_moved import (
    matches_of,
    movement_figure_for,
    payments_of,
    purchases_of,
)
from app.services.pay_calendar import FiledRow
from app.services.paycheck_leftover_service import paycheck_answer
from app.services.purchase_row import is_held_by_a_carry, is_one_shekel_runs
from app.services.transfer_legs import cell_key
from app.services.unplanned_answer import answer_on
from app.services.unplanned_paycheck import unplanned_paycheck
from app.utils.balance_predicates import is_cancelled
from app.utils.dates import display_today


@dataclass(frozen=True)
class PurchaseNotice:
    """What the answer to a purchase says at the window's top.

    Attributes:
        says: The sentence.
        refused: Whether the purchase was refused, and nothing saved; otherwise it was saved
            and the sentence is what that leaves.
    """

    says: str
    refused: bool


def window_dom_id(txn_id: int) -> str:
    """Return the ``id`` of a row's window: its root's, and what a redraw replaces.

    Args:
        txn_id: The row's id.
    """
    return f"txn-full-edit-{txn_id}"


def redraw_window(txn_id: int, facts: str) -> RedrawnCard | None:
    """Re-read a row after a refused press and draw its window again (ruling **R-CC128**).

    The caller has rolled the press back
    (:func:`app.routes._refused_press.answer_refused_press`), so the row is read as it
    stands.

    Args:
        txn_id: The row the press named.
        facts: :attr:`~app.exceptions.PageOutOfDate.facts`, said at the window's top.

    Returns:
        The window, or ``None`` when the row is no longer the requester's to draw.
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return None
    return RedrawnCard(window_dom_id(txn_id), render_window(txn, page_refusal=facts))


def render_window(
    txn: Transaction, *, page_refusal: str | None = None,
    purchase_notice: PurchaseNotice | None = None, read_pass: BalanceContext | None = None,
) -> str:
    """Return *txn*'s window, from its current state.

    **One read pass for the render** (task#3095): the row's paycheck, its amounts, its
    purchases and what a card is left with are all read on it, so nothing is derived twice
    and no two parts of the window can answer from different moments.  The row is loaded
    before the pass's calendar, which therefore holds its paycheck; the request is a GET, or
    follows a commit or a rollback, so both are read from one picture.

    Args:
        txn: The row, owner-established by the caller
            (:func:`~app.routes.transactions._helpers._get_owned_transaction`).
        page_refusal: Why the press this redraws was refused as out of date, or ``None``.
        purchase_notice: What the purchase this answers is answered with, or ``None``.
        read_pass: The owner's pass of an answer that draws more than the window, opened
            after what the request wrote; ``None`` opens the window's own.
    """
    ctx = BalanceContext.build(current_user.id) if read_pass is None else read_pass
    calendar = ctx.calendar()
    amounts = amounts_against(txn, ctx.amounts())
    own = own_budget(txn, ctx.amounts())
    owner = movement_account.owner_accounts(txn.user_id)
    periods = period_move_options(calendar, txn.pay_period_id)
    # ``None`` for a row that is not paid.
    undo = row_undo(txn, amounts.money[txn.id])
    last_row = definition_delete.is_last_row_of_its_definition(txn)
    reads = item_acts.RowReads(
        money=amounts.money[txn.id],
        credit_cards=movement_account.credit_cards(txn, owner),
        purchases=purchase_list_of(txn, ctx) if txn.tracks_purchases else None,
        unplanned=unplanned_paycheck(txn, ctx),
        paid=None if undo is None else item_acts.PaidReads(undo.refusal, undo.matches),
        set_back_refusal=(
            planned_rows_books.revert_refusal(txn) if is_cancelled(txn) else None
        ),
        delete=item_acts.DeleteReads(
            refusal=transaction_service.deletion_refusal(
                txn, last_row_of_definition=last_row,
            ),
            matched=_matched_purchases(txn),
        ),
    )
    return render_template(
        "item_window/_row.html",
        txn=txn, card_id=window_dom_id(txn.id), page_refusal=page_refusal,
        purchase_notice=purchase_notice,
        # No purchase is open in a window just drawn (`routes.entries.list_entries` opens one).
        editing_id=None,
        # The cell that opened the window, so its Save lands there, and whether it holds more
        # than this one, whose list the window leads back to (step#6532).
        cell=cell_shown(txn, ctx),
        in_a_box=box_drawn(fragment_of(txn, ctx)).box.lists_what_is_in_it,
        acts=item_acts.row_acts(txn, reads),
        purchase_list=reads.purchases, unplanned=reads.unplanned, undo=undo,
        figures=reads.money, budgets=amounts.budgets, settled=amounts.settled,
        own_budgets=own.own, carried_in=own.carried,
        period=calendar.require_period(FiledRow.for_row(txn)), periods=periods,
        near_paychecks=near_paychecks(periods, txn.pay_period_id),
        today=display_today(),
        settle_day_min=pay_period_service.earliest_recordable_day(current_user.id),
        **_edit_boxes(txn, ctx),
        **_payment_boxes(txn, owner, reads, ctx),
        **_deletion(txn, owner, last_row=last_row, ctx=ctx),
    )


def _edit_boxes(txn: Transaction, ctx: BalanceContext) -> dict[str, Any]:
    """Return what the window says and its Edit offers of the item, not of its payment.

    Args:
        txn: The row.
        ctx: The render's pass.
    """
    return {
        # Why its amount is what it is, where Shekel worked it out and has a word to say.
        "figure_notes": figure_notes_by_key([txn], ctx)[cell_key(txn)],
        **_name_boxes(txn),
        # What a one-time expense says of the money set aside for them, in one line of
        # words (ruling#7574), and what this envelope's paycheck does with money left over
        # (step#6530): ``None`` for a row that is asked neither.
        "unplanned_answer": answer_on(txn, ctx),
        "paycheck_answer": paycheck_answer(txn),
        # A date a move left on a card opens its box (ruling#2991), and whether the browser
        # may let that box be emptied (step#6885).
        "date_left_by_a_move": date_left_by_a_move(txn, ctx.calendar()),
        "the_date_must_stay": the_date_must_stay(txn),
    }


def _name_boxes(txn: Transaction) -> dict[str, Any]:
    """Return what the window needs to say which row of the grid *txn* is in.

    Args:
        txn: The row.
    """
    names_its_row = txn.is_placed and not is_held_by_a_carry(txn)
    return {
        # Whether a name or category typed here can put it in another row (step#6532).
        "names_its_row": names_its_row,
        # The owner's active ones, and the row's own when that is archived, so an untouched
        # save posts the category the row has.
        "categories": category_service.list_categories_for_edit(
            current_user.id, txn.category,
        ) if names_its_row else (),
        # How many the page that renames a whole one-time row would change; none for an item
        # that repeats, which is renamed on its own page, or one Shekel runs itself, whose
        # every row a name typed here changes.
        "purchases_in_row": (
            0 if txn.template.recurs or is_one_shekel_runs(txn)
            else definition_edit.purchases_in(txn.template)
        ),
    }


def _payment_boxes(
    txn: Transaction, owner: movement_account.OwnerAccounts,
    reads: item_acts.RowReads, ctx: BalanceContext,
) -> dict[str, Any]:
    """Return what the window says and asks of the row's payment.

    Args:
        txn: The row.
        owner: The row's owner's accounts.
        reads: What the window has read of the row.
        ctx: The render's pass.
    """
    card_item = None if reads.purchases is None else reads.purchases.card_item
    tender_accounts, tender_account_id = _tender_picker(txn, owner)
    return {
        "tender_accounts": tender_accounts,
        "tender_account_id": tender_account_id,
        "credit_cards": reads.credit_cards,
        # The words of the card's own item it is, its Cash back, Interest or Fees
        # (step#1038, step#1247), or ``None`` for any other row.
        "card_item": card_item,
        # A settle takes a typed amount, a day and an account only where it records one
        # payment: an envelope with purchases records their sum, each on its own account
        # (ruling **R-FF**), and so does a card's own item once it holds none (step#1038).
        # Nor is money back under a bill's name typed: its bank line said it (step#6532).
        "amount_correctable": not (
            card_item is not None
            or transaction_service.states_no_amount(txn)
            or any(movement_figure_for(txn, one.amount) < 0 for one in payments_of(txn))
        ),
        "late_on_a_card": _late_on_a_card(txn, reads.credit_cards),
        "changed_day_records_nothing": changed_day_records_nothing(txn.name),
        "changed_account_records_nothing": (
            status_seam.changed_account_records_nothing(txn.name)
        ),
        # What the card holds once the payment has left it, where that is in credit
        # (task#3095, ruling#3955).
        "left_in_credit": _left_in_credit(txn, ctx),
    }


def _left_in_credit(
    txn: Transaction, ctx: BalanceContext,
) -> transaction_service.LeftInCredit | None:
    """Return the card a paid row would leave in credit with its payment gone, or ``None``.

    Asked of a bill one payment paid (step#6239).

    Args:
        txn: The row.
        ctx: The render's pass.
    """
    payments = payments_of(txn) if txn.status.is_settled else []
    if len(payments) != 1:
        return None
    return transaction_service.payment_leaves_in_credit(txn, payments[0], ctx)


def _late_on_a_card(txn: Transaction, cards: tuple[Account, ...]) -> date | None:
    """Return the day a payment on a card is given when none is typed, where it is not today.

    A late bill goes on a card on its due day (``transaction_service.credit_day``) and leaves
    any other account today.  One box holds the day for both, so it is drawn empty and the
    window says what each would record: drawn with either, that day could not be chosen for
    the other.

    Args:
        txn: The row.
        cards: The cards "Put on credit card" could mean.

    Returns:
        The day, or ``None`` where no press here puts the row on a card, or it is not late.
    """
    lands_on_a_card = is_revolving(txn.account) or (
        bool(cards) and transaction_service.credit_offered(txn, cards)
    )
    day = transaction_service.credit_day(txn)
    if txn.tracks_purchases or not lands_on_a_card or day == display_today():
        return None
    return day


def _deletion(
    txn: Transaction, owner: movement_account.OwnerAccounts, *,
    last_row: bool, ctx: BalanceContext,
) -> dict[str, Any]:
    """Return what the window's Delete says before it deletes the row.

    Args:
        txn: The row.
        owner: The row's owner's accounts.
        last_row: Whether it is the last of its item's.
        ctx: The render's pass.
    """
    return {
        # What goes with the row, by the function the delete's own verb calls.
        "delete_preview": transaction_service.preview_deletion(
            txn, last_row_of_definition=last_row,
        ),
        # Whether a repeating item's month can be brought back once deleted (ruling#7231,
        # ruling#7240).
        "deleted_comes_back": txn.recurs and could_come_back(txn, ctx),
        # Money on a card did not leave "your account" (task#5095).
        "has_money_on_a_card": movement_account.has_money_on_a_card(txn, owner),
        # What comes out of the later paycheck this envelope was carried into (ruling#3979),
        # which an undo takes back too (ruling#4901).
        "carried_on": carried_on(txn, ctx.amounts()),
    }


@dataclass(frozen=True)
class CarriedIn:
    """One "+ $X carried from <paycheck>" line beside an amount.

    Attributes:
        amount: What the envelope carried in, above zero.
        payday: The start of the paycheck it was carried from.
    """

    amount: Decimal
    payday: date


@dataclass(frozen=True)
class OwnBudget:
    """What an edit form's amount box states, and what sits on top of it.

    **An amount typed on a row holding carried money is the row's OWN budget**
    (**ruling#3978**).  On an envelope worth ``$257.60``, ``$100.00`` of it its own and
    ``$157.60`` carried in, a box opened on the total would count the carried money twice
    (``$415.20``).  So the box is the own figure, the carry is said beside it, and the cell
    shows the total.

    Both are maps the template indexes: a missing map raises, where a missing scalar would
    render a blank box and a save would post it back.

    Attributes:
        own: ``{row id: the row's own amount}``.
        carried: ``{row id: the lines to say beside it}``, earliest paycheck first; empty
            when nothing is carried in.
    """

    own: dict[int, Decimal]
    carried: dict[int, tuple[CarriedIn, ...]]


def own_budget(txn: Transaction, basis: AmountBasis) -> OwnBudget:
    """Return *txn*'s own amount and the money carried into it, for an edit form.

    An envelope that spent its whole budget is linked too (**ruling#3976**) and carries
    nothing, so it has no line to say.

    Args:
        txn: The row the form edits.
        basis: The form's basis (:func:`~app.routes._render_helpers.fragment_basis`).

    Raises:
        AmountUnresolvable: From the amount model, for a row or an envelope carried into it
            whose rule cannot answer.
    """
    lines = sorted(
        (
            CarriedIn(carry.amount, carry.source.pay_period.start_date)
            for carry in carries_by_key([txn], basis)[txn.id]
            if carry.amount > 0
        ),
        key=lambda line: line.payday,
    )
    return OwnBudget(
        own=own_amounts_by_key([txn], basis), carried={txn.id: tuple(lines)},
    )


def _tender_picker(
    txn: Transaction, owner: movement_account.OwnerAccounts,
) -> tuple[tuple[Account, ...], int]:
    """Return the accounts a payment under *txn* may name, and the one to select.

    **Plus the account the row RECORDS where that is no longer among them**, one archived
    since.  A list without its selected value submits its first option, so an untouched Save
    of a bill paid from an archived savings account would move the payment to checking.

    Args:
        txn: The row, with what moved for it loaded.
        owner: The row's owner's accounts.
    """
    accounts = movement_account.payment_accounts(txn, owner)
    recorded_id = status_seam.tender_account_id_of(txn)
    if recorded_id not in {account.id for account in accounts}:
        accounts = (*accounts, db.session.get(Account, recorded_id))
    return accounts, recorded_id


def _matched_purchases(txn: Transaction) -> item_acts.PurchaseMatches | None:
    """Return which of *txn*'s purchases a bank line is matched to, or ``None`` for none.

    Args:
        txn: The row.
    """
    bought = purchases_of(txn)
    found = matches_of([purchase.side.id for purchase in bought])
    if not found:
        return None
    each_once = {match.match_id: match for match in found.values()}
    return item_acts.PurchaseMatches(
        count=len(found), held=len(bought),
        matches=tuple(sorted(
            each_once.values(), key=lambda match: (match.line.posted_on, match.match_id),
        )),
    )
