"""
Shekel Budget App -- Transfer route package: a new transfer.

The form a new transfer is typed in and the door it is posted to, repeating or not, split out
of the sibling module :mod:`app.routes.transfers.templates` at step#7072 when that module
stood at the 1,000-line cap.  A pure move first: every definition, URL and endpoint name is as
it was.  What a transfer that does not repeat makes, and the transfers a repeating one makes,
are :mod:`app.routes.transfers._instances`.
"""

from decimal import Decimal
from typing import Any

from flask import Response, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.models.transfer_template import TransferTemplate
from app.routes._form_errors import load_form_or_redirect
from app.routes._loan_destination import loan_destination_locks, settle_first_occurrence
from app.routes._recurrence_form_helpers import author_recurrence_for_create
from app.routes._recurrence_form_render import create_form_recurrence_state
from app.routes._redirect_target import RedirectTarget
from app.routes._transfer_creation_helpers import flush_template_or_namedup_redirect
from app.routes.transfers._bp import transfers_bp
from app.routes.transfers._form_accounts import accounts_for_a_new_transfer
from app.routes.transfers._goal_boxes import form_boxes, goals_of_a_new_transfer
from app.routes.transfers._helpers import (
    _create_schema,
    _user_owns,
    due_date_repeat_refusal,
    named_unit,
)
from app.routes.transfers._instances import (
    TRANSFER_NAME_TAKEN_MESSAGE,
    create_one_time_transfer,
    materialize_initial_transfers,
)
from app.schemas.validation import RECURRENCE_SUBMISSION_KEY
from app.services import card_payoff, category_service, template_amount_service
from app.services.card_terms import configured_card_ids
from app.services.definition_accounts import as_the_item_holds_them
from app.services.pay_calendar import DerivedPeriod, calendar_for
from app.services.recurrence import (
    RecurrenceSpec,
    RecurrenceSubmission,
    RowsComeOn,
    authorable_cadences,
)
from app.utils.auth_helpers import require_owner
from app.utils.dates import display_today
from app.utils.digit_strings import integer_arg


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
    # savings goal's as ``to_account``, with the goal itself (step#7072).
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
        goal_boxes=form_boxes(
            form_accounts, None, linked_goal=request.args.get("to_goal", type=integer_arg),
        ),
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

    # Which goals of each account it is for, where the form asked (step#7072): columns of
    # the definition, and of the one transfer a one-time one is.
    goals = goals_of_a_new_transfer(
        data, amount, redirect=RedirectTarget("transfers.new_transfer_template"),
    )
    if isinstance(goals, Response):
        return goals
    data |= goals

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
