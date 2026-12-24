"""
Shekel Budget App -- Recurring route package: the unified Recurring surface.

The ``/templates`` page itself: every active recurring definition a user has --
income, expense AND transfer templates -- in one list, plus the page-wide
Monthly / Per-paycheck unit toggle, the words that say and change what happens to
an expense's leftover money, and the collapsed Archived drawer.  It reads
BOTH template kinds and shapes them through one producer
(:mod:`app.services.recurring_view`), which is why it is not part of the
recurring-TRANSACTION CRUD module beside it.

The loaders here are the surface's own inputs: the producer takes plain data
(its docstring states that contract), so the queries that feed it live at the
route boundary rather than inside it.
"""

import logging

from flask import Response, abort, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.models.user import UserSettings
from app.routes._form_errors import load_form_or_redirect
from app.routes._recurrence_regenerate import PreEditTemplateState
from app.routes._redirect_target import RedirectTarget
from app.routes.templates._bp import templates_bp
from app.routes.templates._edit import cash_back_item_refusal, save_the_edit
from app.routes.templates._leftover import current_payday
from app.schemas.validation import TemplateLeftoverSchema
from app.services import recurring_view
from app.services.balance_at import BalanceContext
from app.utils.auth_helpers import get_or_404, require_owner
from app.utils.dates import display_today
from app.utils.error_fragments import designed_error

logger = logging.getLogger(__name__)


# Form values the unit-preference toggle submits, mapped to the stored
# boolean.  Any other value is ignored (the toggle only ever sends one of
# these two), so a hand-crafted request cannot force an unexpected state.
_UNIT_MONTHLY = "monthly"
_UNIT_PER_PAYCHECK = "per_paycheck"

_leftover_schema = TemplateLeftoverSchema()


def _load_active_transaction_templates(user_id):
    """Load the user's active RECURRING income and expense templates, partitioned.

    One query for the definitions, split by transaction type so the producer
    receives the income and expense sections separately.  ``sort_order,
    name`` fixes the tie-break order the producer then re-sorts by monthly
    cost.

    **The page's statements do not grow per definition.**  The account, the
    category, the rule and the type are ``lazy="joined"`` on the model and
    ride on that one query.  The price history and the salary link are
    ``lazy="select"``, and since plan step X-bp the producer prices every
    definition on the read pass's day from them
    (``obligations_aggregator.todays_price``, ruling#2693).  This query
    loads neither since task#4236: the producer prices the page's
    definitions in one set, and the amount model's doors load what they
    price themselves, one batched statement per input for the whole set
    (ruling#4162).  It applied the pricing options here from task#2733,
    measured then at two statements per definition without them, while the
    producer priced one definition at a time.  No loader on this page
    applies them.

    **Definitions WITH a rule only, since plan step ``balance:X-bi-7b``**
    (ruling **R-BAL23**: *the Recurring list shows definitions with a rule*).
    A rule-less transaction definition is a ONE-OFF's -- the grid popover is
    its whole lifecycle -- and listing it here would give every one-off a
    second door and, once bank import mints one per envelope, fill this page
    with lines that repeat nothing.  Asked of each loaded definition through
    the one accessor (``recurs``) rather than restated in the ``WHERE``: the
    rule rides on the template's joined load, so the filter costs no query.
    The Archived drawer is NOT filtered (:func:`_load_archived_rows`): an
    archived one-off's row is soft-deleted, so that drawer's Unarchive is the
    only door left to it.
    """
    income_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
    expense_id = ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
    templates = [
        template for template in (
            db.session.query(TransactionTemplate)
            .filter(
                TransactionTemplate.user_id == user_id,
                TransactionTemplate.is_active.is_(True),
            )
            .order_by(TransactionTemplate.sort_order, TransactionTemplate.name)
            .all()
        )
        if template.recurs
    ]
    income = [t for t in templates if t.transaction_type_id == income_id]
    expense = [t for t in templates if t.transaction_type_id == expense_id]
    return income, expense


def _load_active_transfer_templates(user_id):
    """Load the user's active transfer templates, ordered for display.

    Without what pricing reads, for the reason
    :func:`_load_active_transaction_templates` gives.
    """
    return (
        db.session.query(TransferTemplate)
        .filter(
            TransferTemplate.user_id == user_id,
            TransferTemplate.is_active.is_(True),
        )
        .order_by(TransferTemplate.sort_order, TransferTemplate.name)
        .all()
    )


def _load_archived_rows(user_id, ctx):
    """Shape the Archived drawer's rows for both template kinds.

    Returns ``(archived_transactions, archived_transfers)`` as
    ``recurring_view.ArchivedRow`` tuples; the unified page renders both under
    one collapsed Archived section with Unarchive actions.  Archived rows carry
    no monthly equivalent, no next date and no share -- they are inactive and
    excluded from every total -- but they DO carry how the definition repeated,
    which since plan step R7a is a producer's answer rather than a phrase a
    template assembles from the rule's columns.

    Args:
        user_id: The owner.
        ctx: The read pass, built once by the caller and shared with the
            active-section producer -- the cadence phrase is measured against
            its calendar and a loan payment's stop is folded in its scenario,
            and building a second pass for the drawer would be a second
            resolution point in one request.
    """
    # Each drawer row shows today's price (``todays_price``), priced as one
    # set per kind, which loads what it reads (task#4236).
    archived_transactions = (
        db.session.query(TransactionTemplate)
        .filter(
            TransactionTemplate.user_id == user_id,
            TransactionTemplate.is_active.is_(False),
        )
        .order_by(TransactionTemplate.sort_order, TransactionTemplate.name)
        .all()
    )
    archived_transfers = (
        db.session.query(TransferTemplate)
        .filter(
            TransferTemplate.user_id == user_id,
            TransferTemplate.is_active.is_(False),
        )
        .order_by(TransferTemplate.sort_order, TransferTemplate.name)
        .all()
    )
    return (
        recurring_view.build_archived_rows(archived_transactions, ctx),
        recurring_view.build_archived_rows(archived_transfers, ctx),
    )


def _load_recurring_view(user_id, ctx):
    """Build the unified Recurring display model for a user.

    Shared by the full-page ``list_templates`` render and the
    ``set_unit_preference`` HTMX toggle, so both paths produce identical
    figures from one code path.  The toggle only re-picks which unit the
    template displays; it does not open a second money path.

    Args:
        user_id: The owner.
        ctx: The read pass, taken as an argument rather than built here so the
            full-page render shares ONE with the Archived drawer.  The route
            builds it (plan step R7d-d; a producer below the route takes the
            pass and never builds one), and its default ``as_of`` is the
            ``date.today()`` this surface has always measured "now" at.
    """
    income_templates, expense_templates = _load_active_transaction_templates(
        user_id,
    )
    transfer_templates = _load_active_transfer_templates(user_id)
    return recurring_view.build_view(
        income_templates=income_templates,
        expense_templates=expense_templates,
        transfer_templates=transfer_templates,
        ctx=ctx,
    )


@templates_bp.route("/templates")
@require_owner
def list_templates():
    """Render the unified Recurring surface.

    One page for every recurring definition -- income, expense, and
    transfer templates -- replacing the retired ``/transfers`` list and
    ``/obligations`` page.  ``recurring_view.build_view`` produces the
    summary band (the /obligations monthly kernel), the three grouped
    sections with per-section subtotals, and per row the monthly +
    per-paycheck equivalents, engine-backed next date, and share of section
    committed total.  ``show_per_paycheck`` seeds which unit the page-wide
    toggle shows first, read from the user's stored preference.
    """
    user_id = current_user.id
    # ONE read pass for the whole page: the active sections measure every
    # cadence and next date against its schedule and fold every loan payment's
    # stop in its scenario, and so does the Archived drawer.
    ctx = BalanceContext.build(user_id)
    view = _load_recurring_view(user_id, ctx)
    archived_transactions, archived_transfers = _load_archived_rows(
        user_id, ctx,
    )

    settings = current_user.settings
    show_per_paycheck = bool(settings and settings.recurring_show_per_paycheck)

    return render_template(
        "templates/list.html",
        view=view,
        archived_transactions=archived_transactions,
        archived_transfers=archived_transfers,
        show_per_paycheck=show_per_paycheck,
        payday=current_payday(ctx.calendar(), display_today()),
    )


@templates_bp.route("/templates/unit-preference", methods=["POST"])
@require_owner
def set_unit_preference():
    """Persist the Recurring surface's Monthly / Per-paycheck unit choice.

    The page-wide unit toggle POSTs ``unit=monthly`` or
    ``unit=per_paycheck``; the choice is stored on the user's settings so
    it survives across devices and sessions (the producer renders both
    units regardless -- this only sets which one shows first).  Any other
    ``unit`` value is ignored.

    Response shape depends on the caller.  An HTMX toggle (``HX-Request``
    header) gets the re-rendered ``_recurring_body`` fragment in the
    EFFECTIVE unit, swapped live into ``#recurring-body`` -- money is
    formatted once, server-side, so the toggle never recomputes a figure in
    JS.  A plain (no-JS) POST redirects back to the list, which then
    re-renders in the stored unit.

    An unrecognized ``unit`` leaves the stored preference untouched; the
    response still matches the caller (a fragment in the unchanged unit for
    HTMX, a redirect otherwise), so an HTMX request never receives a
    redirect it would follow and swap the whole page into the body.
    """
    unit = request.form.get("unit")
    if unit in (_UNIT_MONTHLY, _UNIT_PER_PAYCHECK):
        settings = current_user.settings
        if settings is None:
            settings = UserSettings(user_id=current_user.id)
            db.session.add(settings)
        settings.recurring_show_per_paycheck = unit == _UNIT_PER_PAYCHECK
        db.session.commit()

    if request.headers.get("HX-Request"):
        return _render_body("templates/_recurring_body.html")
    return redirect(url_for("templates.list_templates"))


def _render_body(partial: str) -> str:
    """Return *partial*, the page's figures and rows drawn from what is stored now.

    For the answers swapped into ``#recurring-body``.  The Archived drawer is not
    part of it, so no rows are read for one.

    Args:
        partial: The template: the body alone, or the body and what a save had to say.
    """
    settings = current_user.settings
    ctx = BalanceContext.build(current_user.id)
    return render_template(
        partial,
        view=_load_recurring_view(current_user.id, ctx),
        show_per_paycheck=bool(settings and settings.recurring_show_per_paycheck),
        payday=current_payday(ctx.calendar(), display_today()),
    )


@templates_bp.route("/templates/<int:template_id>/leftover-answer", methods=["POST"])
@require_owner
def set_leftover_answer(template_id: int) -> ResponseReturnValue:
    """Change what happens to an expense's leftover money, from this paycheck on.

    The menu under the expense's name on the page (step#6530, ruling#6635 "3C").
    It states one field of the edit form and is saved by the form's own act
    (:func:`~app.routes.templates._edit.save_the_edit`), so the rows it reaches and
    the reasons it can be refused are the form's.  **"This paycheck" is the current
    one when it is pressed**; the form is where a later one is picked.

    The body is drawn again either way, from what is then stored, with whatever the
    save flashed beside it: a refused press leaves the words as they were and says
    why.

    Args:
        template_id: The item's id.  One that is not the owner's is a 404.

    Returns:
        The body; at 422 where nothing was saved.
    """
    template = get_or_404(TransactionTemplate, template_id)
    if template is None:
        abort(404)
    stated = cash_back_item_refusal(template) or load_form_or_redirect(
        _leftover_schema, RedirectTarget("templates.list_templates"),
    )
    saved = stated if isinstance(stated, Response) else save_the_edit(
        template, stated, display_today(),
    )
    body = _render_body("templates/_recurring_answer.html")
    if isinstance(saved, PreEditTemplateState):
        return body
    return designed_error(body, 422)
