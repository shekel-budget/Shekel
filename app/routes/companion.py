"""
Shekel Budget App -- Companion View Routes

Mobile-first companion interface for viewing budgeted transactions,
tracking spending progress via entries, and marking transactions
as Paid.  The companion sees only transactions from templates
flagged ``companion_visible=True`` belonging to their linked owner.

Period navigation allows browsing past and future pay periods.
Entry CRUD is handled by the entries blueprint, which already
supports companion access via ``_get_accessible_transaction``.

Rendering pipeline (mobile-first v3 plan Commit 13):

  * ``companion_service.get_visible_transactions`` returns everything one
    render needs off the linked owner's ONE derived pay calendar: the
    visibility-filtered transactions, the period itself as a
    ``DerivedPeriod``, and the paychecks either side of it for the
    navigation header (plan step **C2-f2b**).  ``_period_neighbours`` lived
    here until that step and asked the last two itself, which meant loading
    the owner's whole calendar a second time.
  * ``grid_view_service.build_row_keys`` collapses those into
    one row per (category, template) for income + expense
    sections; ``grid_view_service.build_matched_by_row_period``
    builds the per-cell match dict.
  * ``entry_service.build_entry_sums_dict`` produces the unified
    entry aggregate (credit, total, count, left, over,
    over_budget, pct) consumed by the mobile progress bar.
  * ``companion/_paycheck.html`` renders the cards via the owner's own
    ``render_row_card`` with ``can_edit`` false, which drops Open Full,
    says what is left of an envelope and asks before one is closed
    (ruling#7349).  It shared the whole panel round them with the owner's
    phone page, ``grid/_mobile_this_period.html``, until step#7082, whose
    tidier page left nothing of that panel in common but the cards.

``/companion/coming-up`` is the other page: everything still to come, by
paycheck (``companion_service.get_coming_up``).
"""

import logging

from flask import Blueprint, redirect, render_template, url_for
from flask_login import current_user

from app import ref_cache
from app.enums import RoleEnum
from app.extensions import db
from app.models.category import Category
from app.services import companion_service, grid_view_service, transaction_service
from app.services.movement_account import owner_accounts
from app.services.cash_ledger import (
    baseline_amount_basis,
    amounts_by_key,
    settled_amounts_by_key,
)
from app.services.entry_service import build_entry_lists_dict, build_entry_sums_dict
from app.utils.dates import display_today
from app.exceptions import NotFoundError

logger = logging.getLogger(__name__)

companion_bp = Blueprint("companion", __name__, url_prefix="/companion")

# How many paychecks "Coming up" shows before "Show the whole year": what the
# mockup they picked from showed (ruling#7349), about a phone's screen and a half.
_PAYCHECKS_SHOWN = 3


def _companion_or_redirect():
    """Check if current user is a companion; redirect owners to grid.

    Returns:
        None if the current user is a companion, or a redirect
        Response if they are an owner.
    """
    companion_role_id = ref_cache.role_id(RoleEnum.COMPANION)
    if current_user.role_id != companion_role_id:
        return redirect(url_for("grid.index"))
    return None


def _build_partial_context(
    view: companion_service.CompanionPageRead,
) -> dict:
    """Assemble the ``companion/_paycheck.html`` context for one paycheck.

    Centralises the rendering inputs shared by :func:`index` and
    :func:`period_view`: row-key generation, cell-match dict, and
    entry-sums dict.  Builds the linked owner's category list for
    row-key grouping; ``build_row_keys`` needs the full category
    set (active + archived) so transactions on archived categories
    still render in their original group.

    Args:
        view: The page's :class:`~app.services.companion_service.CompanionPageRead`.

    Returns:
        Dict with the keys the partial reads, ready to unpack into
        ``render_template``, and ``is_current`` for the buttons above it.
    """
    transactions = view.transactions
    owner_id = current_user.data_owner_id
    all_categories = (
        db.session.query(Category)
        .filter_by(user_id=owner_id)
        .order_by(Category.group_name, Category.item_name)
        .all()
    )
    income_row_keys = grid_view_service.build_row_keys(
        transactions, all_categories, is_income_section=True,
    )
    expense_row_keys = grid_view_service.build_row_keys(
        transactions, all_categories, is_income_section=False,
    )
    matched_by_row_period = grid_view_service.build_matched_by_row_period(
        income_row_keys, expense_row_keys, [view.period], transactions,
    )
    # The read pass's OWN basis, built for the LINKED OWNER: the companion is
    # looking at their schedule, so the salary profiles and loans that price
    # these rows are the owner's (plan step X-au-c2b).  One basis for the whole
    # page, and both builders below read the same map, so a card's amount and
    # its progress numerator cannot come from two derivations.
    #
    # It resolves the SAME scenario ``get_visible_transactions`` scoped its
    # query to -- the owner's baseline -- which is what makes the pins right
    # rather than merely present.  Both go through
    # ``cash_ledger.baseline_amount_basis``, which resolves the pin and RAISES
    # on a missing baseline, so an owner without one meets the application's
    # ONE designed answer (ruling R-BW) instead of two surfaces disagreeing
    # about whether they can price anything.
    budgets = amounts_by_key(
        transactions, baseline_amount_basis(owner_id),
    )
    # What each row's money DID, beside what its amount IS (plan step X-au-c3).
    # The card macro reads BOTH maps -- a settled row shows the figure it
    # RECORDED and an unsettled one shows its plan -- so the companion, which
    # shares that macro, publishes both for exactly the reason the owner grid
    # does.  It needs no basis: a settlement record is the row's own, and
    # reading one consults no producer.
    settled = settled_amounts_by_key(transactions)
    # **The OWNER's accounts, whoever is looking** (plan step
    # ``credit_card:CC-5-2``, task#3232): a companion records the owner's purchase
    # (ruling R-CC11), and the purchase door gates the account against the
    # ROW's owner, so the add-purchase picker a companion sees is the owner's --
    # the linked owner's accounts, never the companion's own (none) -- and so are
    # the cards "on CC" is asked of.
    accounts = owner_accounts(owner_id)
    entry_sums = build_entry_sums_dict(transactions, budgets, accounts)
    # Pre-render context for the inline envelope entries list -- see
    # app/routes/grid/_rows.py::_build_entry_lists for the rate-limit
    # rationale.  Companion shares the macro with owner mobile
    # (mobile-first v3 plan Commit 13), so it needs the same context shape.
    #
    # **The span map holds exactly ONE paycheck** (pay-calendar plan step
    # C4-a-3), and that is a property of the query rather than of this page's
    # size: ``get_visible_transactions`` filters
    # ``Transaction.pay_period_id == period.period_id``, so every row here is
    # in the period the page is titled with.  Building the map from the period
    # the read already answered is what keeps this route off a SECOND
    # ``calendar_for`` derivation -- ``companion_service`` derives one to
    # answer the three questions on this record and deliberately does not hand
    # it out (the design review of plan step C2-f2b), so asking for a whole
    # calendar here to look up a period we are already holding would be a
    # redundant read for no new answer.
    entry_lists = build_entry_lists_dict(
        transactions, budgets, {view.period.period_id: view.period},
        accounts,
        # The COMPANION is looking, never the owner whose rows these are, so
        # no purchase list here names the owner's bank lines (rulings
        # R-CC130 / R-CC132, plan step ``credit_card:CC-5-4a-5``).
        current_user.id,
    )
    return {
        "income_row_keys": income_row_keys,
        "expense_row_keys": expense_row_keys,
        "matched_by_row_period": matched_by_row_period,
        "budgets": budgets,
        "settled": settled,
        # No marker to draw: only a transfer's side can carry one (a card's
        # payment), and the companion is shown no transfer.
        "payment_notes": {},
        "entry_sums": entry_sums,
        "entry_lists": entry_lists,
        # Which closed envelope is theirs to reopen, or why it is not
        # (step#7082, ruling#7345).
        "reopen_refusals": transaction_service.companion_reopen_refusals(
            transactions,
        ),
        # The USER's civil day, never the process's.  This reaches
        # ``grid/_transaction_entries.html``'s date pickers as their ``max``,
        # and ``entry_service._reject_future_purchase_date`` judges what they
        # post against ``display_today()`` (ruling R-M).  With ``date.today()``
        # here -- which is what this passed until plan step C2-f2b -- the two
        # clocks disagree on any process not pinned to ``America/New_York``,
        # and the form offered a date its own server rejects.
        "today": display_today(),
        # On another paycheck's page "This paycheck" is the way back to it.
        "is_current": view.period.covers(display_today()),
    }


@companion_bp.route("/")
def index():
    """Companion landing page: current period's visible transactions.

    Redirects owner users to the grid.  For companions, loads the
    current pay period's transactions (filtered by companion
    visibility), computes the shared row-key + match-dict +
    entry-sums context, and renders the companion view.
    """
    redir = _companion_or_redirect()
    if redir is not None:
        return redir

    try:
        view = companion_service.get_visible_transactions(current_user.id)
    except NotFoundError:
        # No current period or misconfigured companion -- show empty view.
        return render_template(
            "companion/index.html",
            transactions=[],
            period=None,
            prev_period=None,
            next_period=None,
        )

    return render_template(
        "companion/index.html",
        transactions=view.transactions,
        period=view.period,
        prev_period=view.previous,
        next_period=view.next_period,
        **_build_partial_context(view),
    )


@companion_bp.route("/period/<int:period_id>")
def period_view(period_id):
    """Navigate to a specific pay period's visible transactions.

    Same logic as ``index`` but with an explicit period_id.
    Redirects owner users to the grid.  Returns 404 if the
    period does not exist or does not belong to the companion's
    linked owner.

    Args:
        period_id (int): The pay period ID to display.
    """
    redir = _companion_or_redirect()
    if redir is not None:
        return redir

    try:
        view = companion_service.get_visible_transactions(
            current_user.id,
            period_id=period_id,
        )
    except NotFoundError:
        return "Not found", 404

    return render_template(
        "companion/index.html",
        transactions=view.transactions,
        period=view.period,
        prev_period=view.previous,
        next_period=view.next_period,
        **_build_partial_context(view),
    )


@companion_bp.route("/coming-up")
def coming_up():
    """Everything still to come for a companion, by paycheck (step#7082, ruling#7349).

    Priced by the one call the paycheck pages use, over one read pass, so an
    envelope reads the same here and on the page its row opens.  An envelope
    already bought from says what is left of it, as its card does.
    Redirects owner users to the grid.
    """
    redir = _companion_or_redirect()
    if redir is not None:
        return redir

    try:
        ahead = companion_service.get_coming_up(current_user.id)
    except NotFoundError:
        # No current period or misconfigured companion, as on the landing page.
        return render_template("companion/coming_up.html", soon=None, later=None)

    owner_id = current_user.data_owner_id
    rows = [txn for paycheck in ahead for txn in paycheck.rows]
    budgets = amounts_by_key(rows, baseline_amount_basis(owner_id))
    return render_template(
        "companion/coming_up.html",
        soon=ahead[:_PAYCHECKS_SHOWN],
        later=ahead[_PAYCHECKS_SHOWN:],
        budgets=budgets,
        entry_sums=build_entry_sums_dict(rows, budgets, owner_accounts(owner_id)),
    )
