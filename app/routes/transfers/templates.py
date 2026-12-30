"""
Shekel Budget App -- Transfer route package: template management.

CRUD for recurring transfer templates: list, create, edit and update, plus
the update-acceptance gate and the regenerate-and-commit step.  Every URL and
endpoint name is preserved verbatim from the pre-split
``app/routes/transfers.py``.

What happens to the ``budget.transfers`` ROWS a template stands for --
materializing them on create, and carrying an edit onto a non-repeating
template's single Transfer -- is the sibling module
:mod:`app.routes.transfers._instances`, split out at plan step R2e-3 when this
one reached the 1,000-line module cap.  The template's LIFECYCLE doors --
archive, unarchive and hard-delete -- are :mod:`app.routes.transfers.lifecycle`,
split out at plan step R7d-g-2 (ruling **R-R84**) when it reached the cap
again.
"""

import logging
from decimal import Decimal
from typing import Any

from flask import Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.services.card_line_left import write_the_days_they_had
from app.services.definition_accounts import (
    accounts_of,
    as_the_item_holds_them,
    left_by,
)
from app.utils.auth_helpers import get_or_404, require_owner
from app.utils.dates import display_today
from app.utils.digit_strings import integer_arg
from app.extensions import db
from app.models.category import Category
from app.models.transfer_template import TransferTemplate
from app.models.account import Account
from app.services import (
    card_payoff,
    category_service,
    template_amount_service,
    transfer_service,
)
from app.services.card_terms import configured_card_ids
from app.services.money_writer import HandEdit
from app.services.off_schedule import by_hand_off_schedule
from app.services.pay_calendar import DerivedPeriod, calendar_for
from app.services.recurrence import (
    RecurrenceSpec,
    RecurrenceSubmission,
    RowsComeOn,
    authorable_cadences,
)
from app.services.recurring_definition import rows_an_edit_adds
from app.routes._commit_helpers import (
    STALE_EDITING_MESSAGE,
    StaleConflictContext,
    handle_stale_conflict,
    handle_stale_form_conflict,
)
from app.routes._edit_form_amount import (
    edit_form_amount,
    refuse_a_typed_worked_out_amount,
    say_which_later_entry_went,
    state_the_typed_amount,
    takes_effect_on,
)
from app.services.balance_at import BalanceContext
from app.routes._coming_dates import coming_dates_fragment
from app.routes import _deleted_months
from app.routes._recurrence_regenerate import PreEditTemplateState
from app.routes._recurrence_form_helpers import (
    author_recurrence_for_create,
    resolve_recurrence_rule_for_update,
)
from app.routes._recurrence_form_refusals import (
    RecurrenceFormContext,
    StrandingCheck,
    refuse_stranding_save,
)
from app.routes._recurrence_form_render import (
    create_form_recurrence_state,
    edit_form_recurrence_state,
)
from app.routes._form_errors import load_form_or_redirect
from app.routes._redirect_target import RedirectTarget
from app.schemas.validation import RECURRENCE_SUBMISSION_KEY
from app.routes._loan_destination import (
    loan_destination_locks,
    loan_destination_locks_for_edit,
    settle_destination_for_update,
    settle_first_occurrence,
)
from app.routes._next_due import settle_loan_dates_for_update
from app.routes._standing_payment import (
    regenerate_or_refuse,
    sync_loan_payment_start_or_refuse,
)
from app.routes._transfer_creation_helpers import (
    TRANSFER_TEMPLATE_KIND,
    flush_template_or_namedup_redirect,
)
from app.routes.transfers._bp import transfers_bp
from app.routes.transfers._form_accounts import (
    accounts_for_a_new_transfer,
    accounts_for_an_edit,
)
from app.routes.transfers._instances import (
    TRANSFER_NAME_TAKEN_MESSAGE,
    create_one_time_transfer,
    materialize_initial_transfers,
    propagate_to_non_repeating_transfers,
)
from app.routes.transfers._helpers import (
    card_payment_lock,
    due_date_repeat_refusal,
    named_unit,
    refused_or_next_due_settled,
    _create_schema,
    _update_schema,
    _user_owns,
)

logger = logging.getLogger(__name__)

# Field allowlist for the transfer-template update route: which submitted
# form fields may be written back to the template via setattr.
#
# The amount (the form's ``amount``, ``default_amount`` until plan step X-bp)
# is deliberately absent since plan step X-au-a: the amount is a dated SERIES,
# a definition's only price since X-bp dropped the column, and
# ``template_amount_service.set_amount`` states a change to it.
#
# ``archived_on`` is deliberately absent since plan step R7d-g-3 (plan ledger
# row **REC-525**), for the reason the transaction twin
# (``routes/templates/crud.py``) has always stated: the day is owned by the
# dedicated archive / unarchive routes, which pair it with the
# projected-row cleanup this route does not perform and, since plan step
# R7d-g-2, with the promotion of the loan's next standing payment (ruling
# **R-R85**).  No update schema declares it (``BaseSchema`` drops unknown
# keys), so the entry was dead -- and allowlisting it invited a future
# schema field to archive a template through this door with neither.
_TEMPLATE_UPDATE_FIELDS = {"name", "category_id", "sort_order"}


@transfers_bp.route("/transfers")
@require_owner
def list_transfer_templates():
    """Redirect the retired /transfers list to the unified Recurring surface.

    Transfer templates are now listed and managed alongside recurring
    income and expenses on the unified ``/templates`` (Recurring) surface
    (Loop B).  This URL is kept as a redirect so old bookmarks -- and the
    transfer create/update routes' post-save redirects, which still target
    this endpoint -- land on the surface that replaced the standalone list.
    """
    return redirect(url_for("templates.list_templates"))


@transfers_bp.route("/transfers/new", methods=["GET"])
@require_owner
def new_transfer_template():
    """Display the transfer template creation form.

    **The start-period ``<select>`` and its preselection come off ONE calendar
    derivation** (plan step C2-f3a).  They were
    ``pay_period_service.get_all_periods`` and ``get_current_period`` -- two
    reads of ``budget.pay_periods`` for one form, the second of them SQL with
    no ``ORDER BY`` (ledger row **P19**) resolved against the process clock
    (row **P49**).  The day is ``display_today()``, the owner's civil day and
    the one ``routes/_period_options.period_move_options`` already reads for
    the sibling ``<select>`` on the edit popover; a create form and an edit
    popover disagreeing about which paycheck is current would be visible on
    consecutive clicks.

    **The offer set is still EVERY saved period, closed ones included**, which
    is deliberately NOT ``period_move_options``' narrowed rule: this form
    places the first occurrence of a definition being created, and back-dating
    a one-time transfer into a closed paycheck is a legitimate thing to author
    where MOVING an existing row backwards is the workflow ledger row **P46**
    is about.  Stated because the two ``<select>``s now sit one derivation
    apart and the difference is a policy rather than an oversight.
    """
    # A quick-action link names an account: the Accounts page's menu as
    # ``account``, which side it stands on being the form's to say, and a
    # savings goal's as ``to_account``.
    form_accounts = accounts_for_a_new_transfer(
        current_user,
        linked=request.args.get("account", type=integer_arg),
        linked_to=request.args.get("to_account", type=integer_arg),
    )
    categories = category_service.list_active_categories(current_user.id)
    calendar = calendar_for(current_user.id)
    periods = calendar.saved()
    current_period = calendar.period_containing(display_today())

    return render_template(
        "transfers/form.html",
        template=None,
        form_accounts=form_accounts,
        categories=categories,
        # One value for every recurrence control (see the transaction-template
        # twin).  A CREATE form locks nothing on the SERVER -- there is no
        # template yet to ask ``is_standing_loan_payment`` about -- but this
        # form offers every active account as a destination, so the definition
        # it is about to create may be a loan payment.  Which accounts derive
        # which bound rides to the browser below and ``recurrence_form.js``
        # locks the "Starts on" row for any loan and the "Ends" row for a loan
        # holding no payment yet; the derivation and the refusal are the
        # route's (``settle_first_occurrence``), so the locks are affordances
        # rather than the enforcement.  The edit form ships the same value
        # computed for its definition (plan step R7d-f-5).
        recurrence=create_form_recurrence_state(authorable_cadences()),
        loan_locks=loan_destination_locks(current_user.id),
        # Which destinations have statement due dates to repeat on: the fact
        # each one's <option> carries for ``recurrence_form.js``, from the
        # predicate the doors refuse with (plan step credit_card:CC-6).
        due_date_cards=configured_card_ids(form_accounts.destinations),
        # Which destinations are cards with a payment of their own, a transfer
        # into which is an extra payment the form says so beside
        # (task#4046); and no card payment's lock, which only its own edit form
        # carries.
        card_ids_with_a_payment=card_payoff.card_ids_with_a_payment(
            form_accounts.destinations,
        ),
        card_payment_lock=None,
        periods=periods,
        current_period=current_period,
        # A template that does not exist yet has no amount history; passed so
        # the shared form never references an undefined value.
        amount_history_rows=[],
        form_amount=None,
    )


def _settle_create_references(
    data: dict[str, Any],
    submission: RecurrenceSubmission,
    start_period_id: int | None,
) -> tuple[DerivedPeriod | None, RecurrenceSubmission | Response]:
    """Refuse, or settle, everything the create payload REFERS to.

    One step rather than three consecutive guards, and the reason is the route
    rather than the count: each of these asks whether a submitted reference is
    the current user's to use, and the last one READS the destination it has
    just checked.  Splitting them across the route left three
    ``return redirect`` arms in a function whose own docstring records the
    single-return FK loop it already grew for the same reason -- and plan step
    R7c-b's fourth arm pushed it past pylint's ``too-many-return-statements``.
    Decomposing is this project's answer to that count, never a disable.

    Four things, in the one order they can be asked in:

    1. **Every user-scoped FK is the owner's** (commit C-27 / F-043).  A
       single-return loop so a future FK adds a row rather than an arm; the
       message-per-FK detail rides on the label.
    2. **The pay period a NON-REPEATING transfer lands in** is the owner's too,
       and this is the ONE place the request asks (plan step
       ``pay_calendar:C13-b``).  It was ``_user_owns(PayPeriod, ...)`` -- fetch
       the row by primary key, compare its ``user_id`` -- and the one-time
       transfer's materializer then did the same again on the row this one
       had already cleared.  Now the owner's derived CALENDAR is asked once,
       where an id another user holds is simply ABSENT, and the RESOLVED
       period is threaded to :func:`~._instances.create_one_time_transfer`,
       which re-fetches nothing.  ``transfer_service`` still asks its own
       tier's question, which is the guarantee a caller skipping this route
       cannot escape.
       Owner-checked at the route since plan step R7b-4: the check used to live
       inside the recurrence-form helper (``recurrence_spec_from_form``
       since plan step R-F6), because the same ``<select>``
       was ALSO the recurrence's "First paycheck" and a cross-user period would
       have shifted this owner's generation timing.  The recurrence takes a
       DATE now, so the field has one job and one owner.  Guarded on presence
       rather than folded into the loop, because it is OPTIONAL: a repeating
       transfer submits no period at all.  Resolved unconditionally when
       present, so a crafted POST pairing a foreign period with a repeating
       cadence is refused rather than ignored.
    3. **A loan destination's first occurrence is DERIVED where the
       definition would be its standing payment**, settled before the rule
       is built so nothing is authored and then replaced (plan step R7c-b,
       developer ruling 2026-08-15; the ``bind_rule_to_loan`` that replaced
       it went at plan step R7d-g-2, ruling **R-R85**); a stop stated for
       such a loan is REFUSED there too (plan step R7d-f-3, ruling
       **R-R60**); and a SECOND transfer's owner-typed start is refused at
       or before the loan's origination (ruling **R-R81**).  It runs LAST
       because it reads the destination's loan parameters, which step 1 has
       just proved are the owner's -- reading them first would be an IDOR.
    4. **A repeat on a card's due dates pays a configured card**
       (:func:`~app.routes.transfers._helpers.due_date_repeat_refusal`, plan
       step credit_card:CC-6).  Asked after step 1 for the same reason and
       just before step 3, which would otherwise read the unit as a cadence
       a loan's contract can start.

    Args:
        data: The validated payload, read for the references it names.
        submission: What the form stated about the recurrence
            (:class:`~app.services.recurrence.RecurrenceSubmission`), already
            popped from *data* by the caller; step 3 settles it.
        start_period_id: The submitted pay period, already popped from *data*
            by the caller, or ``None``.

    Returns:
        ``(start_period, settled)``.  *start_period* is the resolved
        :class:`~app.services.pay_calendar.DerivedPeriod` the caller threads to
        :func:`~._instances.create_one_time_transfer`, or ``None`` when
        the submission named no period.  *settled* is the submission the
        create authors from once every reference checks out (step 3's,
        with a loan's derived start stated in it), else the redirect the
        caller returns verbatim.

    Raises:
        PayCalendarError: When the owner holds no pay schedule, from the
            calendar this resolves against.  Uncaught, as at every other
            caller: the form that posts here rendered the owner's periods to
            choose from (ruling **R-PC42** supplies the handler).
    """
    for model, pk, label in (
        (Account, data.get("from_account_id"), "source account"),
        (Account, data.get("to_account_id"), "destination account"),
        (Category, data.get("category_id"), "category"),
    ):
        if not _user_owns(model, pk):
            flash(f"Invalid {label}.", "danger")
            return None, redirect(url_for("transfers.new_transfer_template"))

    start_period = None
    if start_period_id is not None:
        start_period = calendar_for(current_user.id).period_by_id(
            start_period_id,
        )
        if start_period is None:
            flash("Invalid start period.", "danger")
            return None, redirect(url_for("transfers.new_transfer_template"))

    refused = due_date_repeat_refusal(
        named_unit(submission), data["to_account_id"],
    )
    if refused is not None:
        flash(refused, "danger")
        return None, redirect(url_for("transfers.new_transfer_template"))

    return start_period, settle_first_occurrence(
        submission,
        to_account_id=data["to_account_id"],
        redirect=RedirectTarget("transfers.new_transfer_template"),
    )


@transfers_bp.route("/transfers", methods=["POST"])
@require_owner
def create_transfer_template():
    """Create a new transfer template with optional recurrence rule.

    Route-boundary FK ownership checks (commit C-27 / F-043 of the
    2026-04-15 security remediation plan): every user-scoped FK
    accepted from the form -- ``from_account_id``, ``to_account_id``,
    ``category_id``, and the optional ``start_period_id`` -- is verified
    against ``current_user.id`` before the row is persisted, by
    :func:`_settle_create_references`.  That helper also settles a LOAN
    destination's derived first occurrence, which is why the three steps are
    one call: it reads the destination it has just proved is the owner's.  The
    period is resolved THERE and threaded down, so
    :func:`~._instances.create_one_time_transfer` re-fetches nothing --
    the one-time materializer re-verified the same row a second time until
    plan step ``pay_calendar:C13-b``.  A repeating submission's period, when
    a crafted POST names one, is refused there if foreign and otherwise
    never read.  The flash +
    redirect UX matches the existing template-form pattern; the security
    response rule (404 for both not-found and not-yours) is preserved
    indirectly by re-rendering the same form page rather than confirming
    whether the FK exists for someone else.
    """
    payload = load_form_or_redirect(
        _create_schema, RedirectTarget("transfers.new_transfer_template"),
    )
    if isinstance(payload, Response):
        return payload
    data = payload

    start_period_id = data.pop("start_period_id", None)
    # What the form stated about the recurrence: the schema consumed every
    # recurrence key into ONE submission (plan step R7e), popped here so the
    # TransferTemplate constructor below receives no stray kwarg.
    start_period, settled = _settle_create_references(
        data, data.pop(RECURRENCE_SUBMISSION_KEY), start_period_id,
    )
    if isinstance(settled, Response):
        return settled

    # The spec the settled submission authors, or NONE when the form says
    # "Does not repeat": the one-time transfer since plan step R2e-3 -- a
    # definition with no rule, the same shape a one-time transaction template
    # has always had -- and the create form's DEFAULT selection.
    #
    # The route dereferenced ``rule.id`` unguarded until R2e-3, on a comment
    # claiming ``recurrence_pattern`` was ``required`` on
    # ``TransferTemplateCreateSchema``.  It is not: the field is
    # ``allow_none``, so any POST omitting or emptying it reached
    # ``AttributeError: 'NoneType' object has no attribute 'id'`` -- a 500
    # (defect **D13**), measured on both the absent and the empty spelling.
    spec = settled.authored(current_user.id)

    # The form's Amount is ``amount`` since plan step X-bp, which is not a
    # column: it is the price the definition's series opens at, its only
    # price.
    amount = data.pop("amount")

    # A one-time transfer is made whole by its service producer, the one the
    # Transfer button on a bank line calls too (task#5266); a repeating one
    # is built here and fanned out.  Each returns a redirect Response on a
    # refusal, propagated verbatim, or ``None`` to commit.
    if spec is None:
        refusal = create_one_time_transfer(data, amount, start_period)
    else:
        refusal = _create_repeating_transfer(data, amount, spec)
    if refusal is not None:
        return refusal

    db.session.commit()
    flash(f"Transfer '{data['name']}' created.", "success")
    return redirect(url_for("transfers.list_transfer_templates"))


def _create_repeating_transfer(
    data: dict[str, Any], amount: Decimal, spec: RecurrenceSpec,
) -> Response | None:
    """Build a REPEATING transfer's definition and fan it out across every period.

    The create form's repeating half, its own function since task#5266
    handed "Does not repeat" to
    :func:`~._instances.create_one_time_transfer`: the definition is written
    and its name checked by the flush, the rule authored onto it, the
    first price stated, and the transfers generated.  Nothing here is
    committed; :func:`create_transfer_template` commits on ``None``.

    Args:
        data: The validated payload, its recurrence keys, period and amount
            already popped: the definition's columns, each reference proved
            the owner's by :func:`_settle_create_references`.
        amount: The price the form stated.
        spec: The cadence the settled submission authors.

    Returns:
        A redirect ``Response`` on a refusal (a taken name, a rule the write
        door refuses, a transfer the service refuses), the pending create
        rolled back; ``None`` on success.
    """
    template = TransferTemplate(
        user_id=current_user.id,
        **as_the_item_holds_them(data),
    )
    db.session.add(template)

    namedup_redirect = flush_template_or_namedup_redirect(
        redirect=RedirectTarget("transfers.list_transfer_templates"),
        name_dup_message=TRANSFER_NAME_TAKEN_MESSAGE,
    )
    if namedup_redirect is not None:
        return namedup_redirect

    # **The definition comes FIRST and the rule is authored onto it** (plan
    # step R-F6): a recurrence rule carries its owner's FK now, so it cannot be
    # written before there is an owner.  AFTER the name-collision flush
    # specifically -- the helper flushes, and a flush before
    # ``flush_template_or_namedup_redirect``'s ``try`` would surface
    # ``uq_transfer_templates_user_name`` as an unhandled ``IntegrityError``
    # where the user gets a "name already exists" redirect today.
    rule = author_recurrence_for_create(
        spec, template,
        redirect=RedirectTarget("transfers.new_transfer_template"),
    )
    if isinstance(rule, Response):
        return rule

    # State the first price, which opens the definition's series (plan step
    # X-au-a).  The series is this definition's only price: no transfer it
    # makes stores a figure, and plan step X-bp dropped the template's
    # ``default_amount`` copy (rulings **R-IY**, **R-BAL16**), so the
    # constructor above carries none.  A template whose series never opened
    # makes transfers ``_stated_amount`` REFUSES.
    template_amount_service.open_series(template, amount)

    # The recurrence-engine fan-out, its rows dated from the "Starts on" day
    # the form stated (ruling#4837); a service rejection comes back as the
    # redirect this returns.
    return materialize_initial_transfers(
        template, comes_on=RowsComeOn(spec.stated_day),
    )


@transfers_bp.route("/transfers/<int:template_id>/edit", methods=["GET"])
@require_owner
def edit_transfer_template(template_id):
    """Display the transfer template edit form."""
    template = get_or_404(TransferTemplate, template_id)
    if template is None:
        abort(404)

    form_accounts = accounts_for_an_edit(template)
    # Its own category too when it has since been archived, offered only to
    # keep: see ``templates.edit_template``.
    categories = category_service.list_categories_for_edit(
        current_user.id, template.category,
    )
    # The form's ONE read pass (plan step R7d-f); the recurrence controls and
    # the destination locks take the standing identity off its loan-resolution
    # memo, the second for free, and a loan-tracking payment is priced by it.
    pass_ctx = BalanceContext.build(current_user.id)
    # The owner's day, once, for the history panel and the Amount box; see
    # the transaction twin (task#2732).
    today = display_today()

    return render_template(
        "transfers/form.html",
        template=template,
        form_accounts=form_accounts,
        categories=categories,
        # The EDIT controls' starting state: see ``templates.edit_template``.
        # Since plan step R2e-3 this form offers the same empty "Does not
        # repeat" option the transaction form does, and it is FIRST -- so a
        # cadence left unselected would default to the DESTRUCTIVE clear, not
        # to a wrong cadence.  ``edit_form_cadence`` is what selects it.
        recurrence=edit_form_recurrence_state(
            template, pass_ctx, authorable_cadences(),
        ),
        # What the script may lock as the destination changes, computed for
        # THIS definition the way ``settle_destination_for_update`` decides it
        # (plan step R7d-f-5, ruling **R-R79**), and whether the destination
        # may change at all (ruling **R-R76**: the disabled control's help).
        loan_locks=loan_destination_locks_for_edit(template, pass_ctx),
        due_date_cards=configured_card_ids(form_accounts.destinations),
        card_ids_with_a_payment=card_payoff.card_ids_with_a_payment(
            form_accounts.destinations,
        ),
        # A card's worked-out payment pays its card only and repeats as its
        # card's page sets it (task#4046): the form shows its
        # destination disabled and its repeat in words, with no control, and
        # the two values above go unread for it.  ``None`` for every other
        # definition.
        card_payment_lock=card_payment_lock(template, pass_ctx),
        # A LOAN PAYMENT's stop is the loan's payoff, resolved through the
        # composed door: its control renders disabled and displays that.
        periods=[],
        current_period=None,
        # The amount's dated history (plan step X-au-a), precomputed into
        # display rows.  Empty for a DERIVE-mode loan payment, whose amount
        # the loan works out, even where it holds a series from a manual era.
        amount_history_rows=template_amount_service.build_amount_history(
            template, today,
        ),
        # The Amount box or the worked-out line; see the transaction twin.
        form_amount=edit_form_amount(template, pass_ctx, today),
        deleted=_deleted_months.deleted_months(template, pass_ctx),
    )


@transfers_bp.route("/transfers/<int:template_id>/coming-dates", methods=["GET"])
@require_owner
def coming_dates(template_id):
    """Fragment: what is due next once this edit form is saved (ruling#5860)."""
    template = get_or_404(TransferTemplate, template_id)
    if template is None:
        abort(404)
    return coming_dates_fragment(template, _update_schema)


@transfers_bp.route(
    "/transfers/<int:template_id>/deleted-months/<int:record_id>/bring-back",
    methods=["POST"],
)
@require_owner
def bring_back_a_month(template_id, record_id):
    """Plan one deleted month of a transfer again (ruling#7230); answers its list."""
    template = get_or_404(TransferTemplate, template_id)
    if template is None:
        abort(404)
    return _deleted_months.bring_back_a_month(template, record_id)


@transfers_bp.route("/transfers/<int:template_id>", methods=["POST"])
@require_owner
def update_transfer_template(template_id):
    """Update a transfer template and regenerate future transfers.

    Optimistic locking (commit C-18 / F-010): the edit form ships
    ``version_id`` as a hidden input.  When the submitted value
    differs from the row's current counter, the handler short-
    circuits with a flash + redirect so the audit trail records
    only the winner.  ``StaleDataError`` raised at flush time --
    e.g. by a concurrent transfer-template edit that races past
    the form-side check -- is caught and converted to the same
    flash + redirect.

    **The destination is settled BEFORE the recurrence is resolved** (plan
    step R7d-f-4, plan ledger row **REC-521**): an edit that makes this
    definition a recurring transfer into a loan -- a cadence added to a
    one-time transfer into one, or a repeating transfer moved onto one --
    takes the create door's two loan-destination rules through
    :func:`~app.routes._loan_destination.settle_destination_for_update`,
    which states in the submission the derived first occurrence and the
    closing bound the write carries; and a loan's standing payment cannot be
    moved off its loan at all (ruling **R-R76**).  The FK ownership check
    therefore runs FIRST, because that settle reads the destination's loan
    terms.
    """
    template = get_or_404(TransferTemplate, template_id)
    if template is None:
        abort(404)

    payload = load_form_or_redirect(
        _update_schema,
        RedirectTarget(
            "transfers.edit_transfer_template", {"template_id": template_id},
        ),
    )
    if isinstance(payload, Response):
        return payload
    data = payload

    # Stale-form check (commit C-18 / F-010).  Routed through the
    # F-26 helper so the pre-flush optimistic-locking guard shares a
    # single implementation with the parallel transaction-template
    # update route.
    submitted_version = data.pop("version_id", None)
    if template.changed_since(submitted_version):
        return handle_stale_form_conflict(
            StaleConflictContext(
                logger=logger,
                log_label="update_transfer_template",
                log_id=template_id,
                flash_message=STALE_EDITING_MESSAGE.format(
                    noun="recurring transfer",
                ),
                redirect=RedirectTarget(
                    "transfers.edit_transfer_template",
                    {"template_id": template_id},
                ),
            ),
            submitted=submitted_version,
            current=template.version_id,
        )

    # Dropped, not read: an EDIT never re-materialises the one-time Transfer
    # this field places, so the only thing a submitted value could do here is
    # reach the field-update loop as a stray kwarg.  It is still on THIS
    # schema (plan step R7b-4 moved it there from the shared recurrence
    # mixin), so a submission can still carry it and the pop is still needed.
    data.pop("start_period_id", None)
    # What the form stated about the recurrence, which the schema's
    # ``@post_load`` consumed every recurrence control into (plan step R7e):
    # each field stated, cleared or not mentioned -- a disabled control, or a
    # partial update, which the helpers read as "leave the stored one alone".
    submission = data.pop(RECURRENCE_SUBMISSION_KEY)

    # Route-boundary FK ownership (commit C-27 / F-043), asked BEFORE anything
    # below reads or writes: the field loop writes the submitted FKs, and the
    # destination settle just under this reads the submitted destination's
    # loan terms, which read of a foreign loan would be an IDOR (it stood
    # after the recurrence step until plan step R7d-f-4, when that step
    # began reading the destination).  And, since plan step R7d-f-5, the pair
    # the write would LEAVE may not be one account -- the schema grades only
    # a submission carrying both keys, and a pinned definition's form posts
    # no destination (``_first_template_fk_refusal`` says why).
    #
    # **A second refusal stood here until plan step R10-b**: a template that
    # neither had nor has a recurrence rule could not change its source or
    # destination ACCOUNT while the Transfer it created was still live, because
    # the shadow-safe propagation door accepted amount, name and category and
    # not the two account columns (plan step R2e-3).  That was a limit of the
    # door rather than a rule about transfers -- a RECURRING template with the
    # identical edit had it applied, by a sweep that destroyed and rebuilt every
    # generated row -- so one edit meant two different things depending on
    # whether the transfer repeated.  ``transfer_service.update_transfer`` can
    # move an unpaid transfer between accounts now, and a definition's edit
    # reaches no paid one, so the refusal has no cause left
    # and :func:`propagate_to_non_repeating_transfers` states the accounts with
    # the rest of the definition; a transfer holding the owner's records (a
    # note) is retained there rather than moved
    # (``transfer_recurrence.propagate_to_unruled_template``).
    edit_form = RedirectTarget(
        "transfers.edit_transfer_template", {"template_id": template_id},
    )
    #
    # Then a card's worked-out payment states no part of its repeat here: its
    # card's page sets it, and its form renders no recurrence control
    # (task#4046), so a submission stating one is refused as its destination's
    # move is.
    #
    # Then what the date typed in "Next due" does to the transfers there are,
    # settled before anything below reads the submission (ruling#5860).
    #
    # ONE read pass for the pre-write side (plan step R7d-f): the destination
    # settle's standing-payment identity and the refusals' both read its
    # loan-resolution memo.  Regeneration afterwards builds its own, as a
    # writer must.
    pass_ctx = BalanceContext.build(current_user.id)
    by_hand = HandEdit.before(template)
    submission = refused_or_next_due_settled(
        template, data, submission, pass_ctx=pass_ctx, redirect=edit_form,
    )
    if isinstance(submission, Response):
        return submission
    # The template's before-image, captured BEFORE anything overwrites it
    # (plan step R2e-1).  ``had_recurrence_rule`` is what lets the
    # regeneration below tell "the user just cleared the recurrence" -- which
    # must sweep the instances the deleted rule generated -- from "this
    # template never recurred", which must not: a RULE-LESS transfer
    # template's single Transfer is an ordinary auto-generated row, so a
    # rename would otherwise delete it -- which is exactly what a
    # ``Once``-ruled transfer suffered until plan step R2e-3 made it
    # rule-less (defect D16).  ``series`` is what the save says it dropped an entry
    # from, and which one it was says whether the amount below is a new schedule's
    # (task#6205).
    before = PreEditTemplateState(
        series=template_amount_service.series_image(template),
        series_number=template_amount_service.current_series(template),
        had_recurrence_rule=template.recurs,
        # The two accounts it moves money between before the save: the chooser asks
        # whether its rows changed by hand move when the save changes either
        # (ruling#3230, task#6540).
        accounts=accounts_of(template),
        category_id=template.category_id,
        # What this save says of the rows it adds to a card, handed to the
        # refusal and the regeneration alike (task#4849).
        comes_on=rows_an_edit_adds(template, pass_ctx, submission, display_today()),
        # The save asks about none of these again (task#6204).
        by_hand_off_schedule=by_hand_off_schedule(template, pass_ctx),
    )
    # What the stranded-row refusal reads of the definition as it STANDS --
    # the rows its unarchive would restore -- asked before the settle or the
    # recurrence step below touches it (rulings R-PC93, R-PC95).
    stranding = StrandingCheck.before_the_edit(
        template, pass_ctx, before.comes_on,
    )
    # The pre-write recurrence step, in two halves that share one refusal.
    # FIRST what the destination the edit LEAVES decides about the rule's
    # bounds (plan step R7d-f-4): the submission comes back settled, the
    # derived first occurrence and the closing bound the write states in it
    # (rulings **R-R76**, **R-R77**), and the loan's date where the save changes
    # how often a payment the loan dates repeats (step#5216).  THEN re-point,
    # rebuild, or clear the recurrence rule from the settled submission (F-24): the helper
    # dispatches the existing-rule (mutate in place) vs no-existing-rule
    # (build + link) branches.
    #
    # Ahead of both, a typed amount on a derive-mode loan payment is refused:
    # it states no price, and its form shows no Amount box (ruling#2694).
    refusal = refuse_a_typed_worked_out_amount(template, data, edit_form)
    if refusal is None:
        settled = settle_destination_for_update(
            template, data, submission, pass_ctx=pass_ctx, redirect=edit_form,
        )
        if not isinstance(settled, Response):
            settled = settle_loan_dates_for_update(
                template, data, settled, pass_ctx=pass_ctx, redirect=edit_form,
            )
        refusal = settled if isinstance(settled, Response) else (
            resolve_recurrence_rule_for_update(
                template,
                ctx=RecurrenceFormContext(submission=settled, redirect=edit_form),
                pass_ctx=pass_ctx,
                accounts=left_by(template, data),
            )
        )
    if refusal is not None:
        return refusal

    _apply_update_fields(
        template, data, pass_ctx.calendar(), begins=settled.begins_at,
    )

    # State the amount as a change to the dated series (plan step X-au-a), a new
    # schedule's own where this save changes how often it repeats (task#6205).  Which
    # transfers the regeneration below reaches decides nothing about money: it writes a
    # DECLARATION, and every transfer reads the series it names on its own due date
    # (plan step X-au-f-2, finding N-247).
    takes_effect = state_the_typed_amount(template, data, before)

    # Flush template changes first so name-uniqueness violations are caught
    # before regeneration dirties the session with transfer deletes/creates.
    namedup_redirect = flush_template_or_namedup_redirect(
        redirect=RedirectTarget(
            "transfers.edit_transfer_template",
            {"template_id": template_id},
        ),
    )
    if namedup_redirect is not None:
        return namedup_redirect

    return _regenerate_and_commit_template(
        template, before, takes_effect, stranding, by_hand,
    )


def _apply_update_fields(template, data, calendar, *, begins):
    """Write the allowlisted fields of *data* onto *template*.

    The update route's field loop, over :data:`_TEMPLATE_UPDATE_FIELDS` --
    the columns a submission may set directly; the amount, the rule and
    ``archived_on`` each have their own door.  The accounts have theirs too, since they are
    dated (step#5218, :func:`~app.services.transfer_service.write_definition_sides`), once each
    payment on the due dates of a card it leaves has its day written
    (:func:`~app.services.card_line_left.write_the_days_they_had`), and with them which goals
    of each its transfers are for, from the day the amount beside them starts
    (:func:`~app.services.definition_goals.goals_left_by`, step#7072).  Its own
    function since plan step ``pay_calendar:C18-a`` gave the route one more value to hold
    (its :class:`~app.routes._recurrence_form_refusals.StrandingCheck`),
    past pylint's local-variable threshold.

    Args:
        template: The owner-checked :class:`TransferTemplate` being edited.
        data: The validated payload, the recurrence keys already popped.
        calendar: The owner's pay calendar.
        begins: The place the save's own dates start at, or ``None`` where it states none.
    """
    accounts = left_by(template, data)
    write_the_days_they_had(template, accounts, calendar, begins=begins)
    transfer_service.write_definition_sides(
        template, accounts, data, of=accounts.newest,
        starts=takes_effect_on(data) if template.recurs else None,
    )
    for field, value in data.items():
        if field in _TEMPLATE_UPDATE_FIELDS:
            setattr(template, field, value)


def _regenerate_and_commit_template(
    template, before, takes_effect, stranding, by_hand,
):
    """Regenerate a transfer template's future transfers, then commit.

    FIRST brings the standing payment of the destination the edit LEAVES
    onto the loan's contract (plan step R7d-g-2, ruling **R-R85**; the same
    entry helper every lifecycle door calls, and the one write this function
    makes before regenerating).  The edit it is for: a transfer moved onto the
    loan, which kept its own dates until here.  A change of how often it
    repeats has the loan's date already (step#5216,
    ``_next_due.settle_loan_dates_for_update``).  For
    every other edit the producer finds the start in step, or no loan at
    all, and writes nothing: a rename costs it one lookup.  Its one refusal
    is the window CHECK's (ruling **R-R82**), worded whole, and it sends the
    user back to the edit form.

    THEN refuses a save that would STRAND a still-projected transfer of this
    definition -- one answering an occurrence the books drop, the later
    opening of its two accounts, or sitting inside the books of the accounts
    it sits on (ruling **R-PC99**) -- whatever field the edit changed (plan
    step ``pay_calendar:C18-a``, rulings **R-PC90** / **R-PC91**;
    :func:`app.services.planned_rows_books.definition_edit_refusal`), because
    a maintain pass reaching a dropped transfer retires it -- the one below,
    for a paycheck it reaches (``an_edits_reach``) -- and one inside the
    books is counted twice.  The regeneration below is part of the state
    the save leaves, so the refusal reads that pass's own preview
    (:data:`~app.routes._transfer_creation_helpers.TRANSFER_TEMPLATE_KIND`'s
    ``preview_fn``) and asks a transfer it rewrites where the rewrite moves
    it (the round-7 review's M1).  AFTER the sync, because
    the sync can move the rule's first occurrence, and that moves which
    occurrences the save would leave: graded before it, the refusal would
    read a rule the save does not keep.  AFTER the conflict chooser's answers
    too, which are part of the state the save leaves, so it is handed to the
    regeneration to be asked between the two (task#4809).  A refusal
    rolls the whole pending write back, the sync's and the answers included.

    Then re-runs ``transfer_recurrence.regenerate_for_template`` against the
    baseline scenario, diverting to the recurrence-conflict chooser when an
    amount change would overwrite hand-edited upcoming transfers, then
    commits.  Optimistic-lock and name-uniqueness failures at flush time are
    converted to the same flash + redirect the form-side guards produce, so a
    concurrent edit never surfaces as a 500.

    Args:
        template: The TransferTemplate whose field changes are already staged
            in the session.
        before: The template's pre-edit state
            (:class:`~app.routes._recurrence_regenerate.PreEditTemplateState`)
            -- its ``had_recurrence_rule`` gates the sweep; see
            :func:`~app.routes._recurrence_regenerate.regenerate_or_conflict_chooser`.
        takes_effect: When the edit does; an amount it stated gates the chooser.
        stranding: The route's
            :class:`~app.routes._recurrence_form_refusals.StrandingCheck`,
            built before the edit: the rows the definition's unarchive would
            restore as it stood.  The refusal builds its own read pass after
            the sync, and the regeneration its own after that.
        by_hand: The save as seen before its first write, for the date undoing a
            match reads where a match made the item's one transfer (step#7253).

    Returns:
        A ``Response`` -- the chooser, or the edit form on a stale-data or
        name-duplicate conflict, or a redirect to the template list on
        success.
    """
    # Read before the commit below: a failed one leaves the row unreadable.
    template_id = template.id
    edit_form = RedirectTarget(
        "transfers.edit_transfer_template", {"template_id": template_id},
    )
    # The standing payment's sync first, before the stranded-row refusal handed
    # to the regeneration below: the sync may move the rule's first occurrence,
    # and the refusal grades the rule the save would leave (the edit is whole and
    # flushed by now).  ``rows_follow=False``: the pass below is the one that
    # brings this definition's rows along, and the standing payment is the only
    # definition the sync can move from this door (see the helper).
    refused = sync_loan_payment_start_or_refuse(
        template.newest_to_account_id, redirect=edit_form, rows_follow=False,
    )
    if refused is not None:
        return refused

    # A template that neither has nor had a rule does not regenerate at all
    # (the gate below returns before touching a row -- that is what closes
    # defect D16), so its already-created Transfer is reached HERE or nowhere.
    if not before.had_recurrence_rule and not template.recurs:
        refused = propagate_to_non_repeating_transfers(
            template, refiled=template.category_id != before.category_id,
        )
        if refused is not None:
            return refused

    # Regenerate future transfers, diverting to the conflict chooser when an
    # amount change would overwrite hand-edited upcoming instances -- and,
    # since plan step R7d-g-2, translating the transfer service's own refusal
    # of a row (a source moved onto a loan or a credit card, which the
    # service models no transfer out of) into this form's flash rather than a
    # 500 (``_standing_payment.regenerate_or_refuse``).
    diverted = regenerate_or_refuse(
        template, before, takes_effect, redirect=edit_form,
        refuse=lambda: refuse_stranding_save(
            template, stranding, edit_form,
            kind=TRANSFER_TEMPLATE_KIND, takes_effect=takes_effect,
        ),
    )
    # The chooser short-circuits (its pending edit is already rolled back),
    # and so does a refusal.
    if diverted is not None:
        return diverted
    if before.had_recurrence_rule and not template.recurs:
        transfer_service.undate_transfers_of_a_stopped_repeat(template)

    try:
        by_hand.record()
        db.session.commit()
    except StaleDataError:
        return handle_stale_conflict(StaleConflictContext(
            logger=logger,
            log_label="update_transfer_template",
            log_id=template_id,
            flash_message=STALE_EDITING_MESSAGE.format(
                noun="recurring transfer",
            ),
            redirect=RedirectTarget(
                "transfers.edit_transfer_template",
                {"template_id": template_id},
            ),
        ))
    except IntegrityError:
        db.session.rollback()
        flash("A recurring transfer with that name already exists.", "warning")
        return redirect(url_for("transfers.edit_transfer_template", template_id=template_id))
    # An edit that ended the recurrence removed this template's upcoming
    # projected transfers; "updated." alone would report a destructive change
    # as a routine one.
    #
    # **"were removed" was unqualified until plan step R10-b**, and an
    # adversarial review of that step caught it: the maintain pass RETAINS a
    # projected transfer carrying the owner's own records, and flashes its own
    # notice beside this one -- so the two sentences contradicted each other on
    # a single save.  This one now says what it can promise, and the retained
    # notice says which rows it did not reach.  **One left over from a paycheck
    # that has ended stays too** (task#5092, ruling#4960): it is still
    # owed, whether or not the transfer goes on repeating.
    if before.had_recurrence_rule and not template.recurs:
        flash(
            f"'{template.name}' no longer repeats. Its upcoming projected "
            "transfers were removed, except any you have records against or "
            "left over from a paycheck that has ended; settled and hand-edited "
            "ones were kept.",
            "success",
        )
    else:
        flash(f"Recurring transfer '{template.name}' updated.", "success")
    say_which_later_entry_went(template, before, takes_effect)
    return redirect(url_for("transfers.list_transfer_templates"))
