"""
Shekel Budget App -- Analytics Routes

Analytics dashboard whose six nav pills lazy-load one HTMX partial each:
Calendar, Spending, Statements, Taxes (the Slice-4 shell collapse), How
close (step#7101, ruling#7896), which a finished paycheck's end balance on
Budget opens too, and Budgets (step#7650, ruling#7920), which a line on
Recurring opens.  The Statements pill groups the two confirmed-ledger reports
(Income Statement and Balance Sheet, Build-Order Step 5, via
``ledger_report_service``) behind one internal toggle.  The Spending pill
(Slice 3) replaced the Variance and Trends pills and the Taxes pill (Slice 2)
replaced Year-End; the retired ``/analytics/variance``, ``/analytics/trends``,
and ``/analytics/year-end`` URLs now redirect to the main page
(``retired_tab``) so old bookmarks do not 404.  Each tab pill pushes its own URL
and a direct (non-HTMX) GET renders the shell with that tab active rather than
redirecting to Calendar (D13).  No analytics export remains -- the last one, the
calendar month/year CSV, was removed with P-AN4.
"""

import calendar as cal_mod
from datetime import date, datetime, timezone

from flask import (
    Blueprint, abort, redirect, render_template, request, url_for,
)
from flask_login import current_user
from marshmallow import ValidationError

from app.routes import (
    _budgets_view,
    _how_close_view,
    _tax_returns_view,
    analytics_view,
)
from app.routes._low_balance import low_balance_threshold
from app.utils.auth_helpers import full_page_redirect, get_or_404, require_owner
from app.utils.dates import display_today, to_display_date
from app.utils.digit_strings import integer_arg
from app.utils.error_fragments import designed_error

from app.enums import TaxReturnKindEnum
from app.extensions import db
from app.models.account import Account
from app.models.pay_period import PayPeriod
from app.models.user import UserSettings
from app.schemas.validation import RefundDaysSchema
from app.services import (
    calendar_service,
    ledger_report_service,
    spending_report_service,
    tax_report_service,
    tax_return_offer,
    tax_return_outlook,
)
from app.services.account_resolver import resolve_grid_account
from app.services.balance_at import BalanceContext
from app.services.budget_check import budget_check
from app.services.calendar_service import CalendarAccountNotResolvableError
from app.services.how_close_report import how_close_report, still_to_come

analytics_bp = Blueprint("analytics", __name__)

_refund_days_schema = RefundDaysSchema()


def _validate_owned_or_abort(model, pk):
    """Validate that ``pk`` references a record owned by ``current_user``.

    Used at the top of analytics route handlers to enforce the
    project security response rule: "404 for both 'not found' and
    'not yours.'"  Without this guard the underlying services
    silently fall back to default data on a cross-user
    ``account_id`` (calendar) or read victim metadata into the
    response window label on a cross-user ``period_id`` (income
    statement), bypassing the access boundary documented in the
    project's auth-helper contract.

    Delegates the existence + ownership check to
    :func:`app.utils.auth_helpers.get_or_404`, which already emits
    the structured ``resource_not_found`` (INFO) and
    ``access_denied_cross_user`` (WARNING) audit events the SOC
    dashboards rely on.  This wrapper adds the abort so the route
    body can stay flat (``_validate_owned_or_abort(...)`` as a
    one-liner instead of an explicit ``if record is None: abort``
    branch in every handler).

    A ``pk`` of ``None`` means "query argument absent" -- bypass
    validation and let the caller's downstream logic supply a
    user-scoped default (e.g. the cash-flow set's primary, or the
    user's current pay period).  The caller MUST
    NOT attempt to use the return value when passing ``None``.

    Audit reference: F-039 + F-098 / commit C-30 of the
    2026-04-15 security remediation plan.

    Args:
        model: The SQLAlchemy model class to look up.  Must expose
            a ``user_id`` column (Pattern A in
            :mod:`app.utils.auth_helpers`).
        pk: The primary key value parsed from a query argument, or
            ``None`` when the argument was not supplied.

    Returns:
        The loaded record on a successful ownership check, or
        ``None`` when ``pk`` was ``None`` (no validation performed).

    Raises:
        werkzeug.exceptions.NotFound: When ``pk`` references a
            non-existent row OR a row owned by a different user.
            Both branches produce the same 404 so the client cannot
            distinguish "no such row" from "not yours" by response
            shape.
    """
    if pk is None:
        return None
    record = get_or_404(model, pk)
    if record is None:
        abort(404)
    return record


def _tab_shell_if_not_htmx(active_tab: str, **asked: int | None):
    """Return the analytics shell for a direct (non-HTMX) tab GET, else None.

    D13 (analytics tabs as navigation): a tab endpoint is a real URL.  A
    direct browser navigation to it -- a fresh load, a refresh, or a
    bookmark -- carries no ``HX-Request`` header, so instead of redirecting
    to the Calendar default it renders the full shell with ``active_tab``
    pre-selected; the shell then auto-loads that tab's partial.  An HTMX tab
    request returns ``None`` so the caller renders its ``_``-partial as
    before.

    Callers MUST run any ownership validation (e.g.
    :func:`_validate_owned_or_abort`) before calling this, so a cross-user id
    still 404s on a direct navigation rather than being served the shell.

    Args:
        active_tab: The shell's active-tab discriminator -- one of
            ``"calendar"``, ``"spending"``, ``"statements"``, ``"taxes"``,
            ``"how_close"``, ``"budgets"``.
            A display-only string (no business logic keys off it), matching
            the ``active_statement`` idiom the Statements toggle already uses.
        **asked: What the address asked of the tab, by query parameter, which
            the shell's own load asks again: a link from another page opens
            the tab on what it names.  One that is ``None`` is not asked.

    Returns:
        A rendered-shell response for a non-HTMX request, or ``None`` when
        the request is an HTMX tab load.
    """
    if request.headers.get("HX-Request"):
        return None
    return render_template("analytics/analytics.html", active_tab=active_tab, asked=asked)


@analytics_bp.route("/analytics")
@require_owner
def page():
    """Render the main analytics page with its lazy-loaded tab pills.

    The page contains a nav-pills bar with five pills: Calendar, Spending,
    Statements, Taxes (the Slice-4 shell collapse) and How close
    (step#7101).  The Statements pill
    groups the Income Statement and Balance Sheet behind an internal toggle;
    the Spending pill replaced the retired Variance and Trends pills (Slice
    3) and the Taxes pill replaced Year-End (Slice 2).  The Calendar tab
    auto-loads on page visit via HTMX (``active_tab="calendar"``); the others
    load on click.  Each pill pushes its own URL, and a direct GET to a tab
    endpoint renders this shell with that tab active (D13).
    """
    return render_template("analytics/analytics.html", active_tab="calendar", asked={})


@analytics_bp.route("/analytics/calendar")
@require_owner
def calendar_tab():
    """HTMX partial: calendar tab with month detail or year overview.

    Query parameters:
        view: 'month' (default) or 'year'.
        year: Calendar year (default: current year).
        month: Calendar month 1-12 (default: current month).
        account_id: The BALANCE account, with the meaning the grid's
            ``?account_id=`` has since plan step ``credit_card:CC-4-3``: the
            day cells hold the paycheck's rows across the owner's cash-flow
            set (checking and its cards, ruling R-CC16) and this names the
            member whose balance line renders; an owned cash-flow account
            outside the set is its own single-account calendar; a refused
            id 404s (below).  Absent, the set's primary.

    A direct (non-HTMX) request renders the analytics shell with the
    Calendar tab active (D13), which then auto-loads this partial.
    """
    # ``today`` is the user's wall-clock day (display timezone), not the
    # server's UTC day: the month default, the today marker, and the
    # elapsed-vs-remaining split all follow the user's calendar per the
    # timezone display policy.
    today = to_display_date(datetime.now(timezone.utc))
    view = request.args.get("view", "month")
    year = request.args.get("year", today.year, type=integer_arg)
    month = request.args.get("month", today.month, type=integer_arg)
    account_id = request.args.get("account_id", None, type=integer_arg)

    # F-039 / commit C-30: a cross-user or non-existent account_id
    # must 404 before any service call.  The underlying
    # ``calendar_service._resolve_account`` falls back to the user's
    # default checking account when ownership fails, which would
    # otherwise mask the IDOR probe behind a normal-looking 200
    # rendered against the requester's own data.
    _validate_owned_or_abort(Account, account_id)

    year = max(2000, min(2100, year))
    month = max(1, min(12, month))

    # D13: a direct (non-HTMX) hit renders the shell with Calendar active --
    # after the ownership guard above, so a cross-user account_id still 404s
    # before any page is served -- and the shell auto-loads this partial.  An
    # HTMX tab request falls through to render the partial below.
    shell = _tab_shell_if_not_htmx("calendar")
    if shell is not None:
        return shell

    settings = db.session.query(UserSettings).filter_by(
        user_id=current_user.id,
    ).first()
    threshold = settings.large_transaction_threshold if settings else 500

    # The settings row this route already holds is the saved-default layer
    # the set's primary reads (plan step CC-4-3): passed down rather than
    # loaded a second time inside the service.
    try:
        if view == "year":
            return _render_year_view(year, account_id, threshold, settings)
        data = calendar_service.get_month_detail(
            user_id=current_user.id, year=year, month=month,
            account_id=account_id, large_threshold=threshold, today=today,
            user_settings=settings,
        )
        return _render_month_view(data, year, month, low_balance_threshold(), today)
    except CalendarAccountNotResolvableError:
        # F-2: 404 matches the project security rule ("404 for both 'not
        # found' and 'not yours'", app/utils/auth_helpers.py).  It named a
        # CSV branch above as sharing it until task#3529; plan step
        # P-AN4 had removed that export.
        abort(404)


@analytics_bp.route("/analytics/taxes")
@require_owner
def taxes_tab():
    """HTMX partial: the Taxes tab (the two refunds, W-2 preview, Schedule A).

    Renders :func:`app.services.tax_report_service.compute_tax_report` for
    one tax year: the federal and the state figure, each with what the plan
    holds for it or what came of it, and the offer to count them (step#7648),
    the rate/timing chips, the
    year-to-date card (each job's measured figures, linked to the pay stub
    they were read from, step#2637), the assumptions card, the derivation
    ledger, the hybrid W-2 preview, and the Schedule A check.  A year with a
    paycheck missing gets the year-to-date card alone, with why and the pay
    stub that would answer it (step#7663, ruling#7705).  A user with no
    active salary profile gets the empty state.

    Query parameters:
        year: Tax year (default: the display-timezone current year),
            clamped to [2000, 2100] like the sibling tabs.

    A direct (non-HTMX) request renders the shell with the Taxes tab active
    (D13), which then auto-loads this partial.
    """
    shell = _tab_shell_if_not_htmx("taxes")
    if shell is not None:
        return shell
    today = display_today()
    return _render_taxes(
        BalanceContext.build(current_user.id, as_of=today), _tax_year_asked(today),
    )


@analytics_bp.route("/analytics/taxes/refunds")
@require_owner
def refund_form():
    """HTMX partial: the form that counts the refunds in the balances to come (step#7648).

    One day for each refund the plan does not count yet.  A day is in the address where the
    owner changed one, and the form comes back saying what that day counts now, or why it
    cannot.  With nothing left to offer, another tab having counted them, the page goes back
    to the Taxes tab.

    Query parameters:
        year: The tax year the tab shows, as :func:`taxes_tab`'s.
        federal_on, state_on: The day picked for a refund, each optional.
    """
    shell = _tab_shell_if_not_htmx("taxes")
    if shell is not None:
        return shell
    today = display_today()
    ctx = BalanceContext.build(current_user.id, as_of=today)
    offer = _refund_offer(ctx, _refund_days(request.args))
    year = _tax_year_asked(today)
    if offer is None:
        return full_page_redirect(url_for("analytics.taxes_tab", year=year))
    return render_template("analytics/_taxes_refund_form.html", offer=offer, year=year)


@analytics_bp.route("/analytics/taxes/refunds", methods=["POST"])
@require_owner
def count_refunds():
    """Count the refunds in the plan, each from the day picked, and draw the tab (step#7648).

    A day that cannot be counted from draws the form again with why beside it, and nothing is
    written.  A press with nothing left to add writes nothing and shows the tab as it is.

    Query parameters:
        year: The tax year the tab shows, as :func:`taxes_tab`'s.
    """
    today = display_today()
    ctx = BalanceContext.build(current_user.id, as_of=today)
    offer = _refund_offer(ctx, _refund_days(request.form))
    year = _tax_year_asked(today)
    if offer is None:
        return _render_taxes(ctx, year)
    if offer.is_refused:
        return designed_error(
            render_template("analytics/_taxes_refund_form.html", offer=offer, year=year),
            422, retarget="#refund-offer", reswap="outerHTML",
        )
    tax_return_offer.count_refunds(offer, ctx)
    db.session.commit()
    # A new pass: the one above answered before the items were there.
    return _render_taxes(BalanceContext.build(current_user.id, as_of=today), year)


@analytics_bp.route("/analytics/spending")
@require_owner
def spending_tab():
    """HTMX partial: the Spending tab (S14 "months lead" cockpit, D7).

    Renders :func:`app.services.spending_report_service.compute_spending_report`
    for one calendar month: one pulse canvas (spent hero, vs-prior /
    vs-average / payment-timing chips, and the trailing-12 emphasis month
    chart with click-to-navigate bars), the merged "Where It Went" ledger
    with its By size / By change lens on a month-over-month basis, and the
    Estimate Surprises rail.  The surface is MEASURED (money recorded as
    spent across the owner's cash-flow set -- the primary grid account and its
    cards, plan step ``credit_card:CC-4-3``); the balance account's name and
    the measured basis are labeled on screen.  A user with no grid-eligible
    account or no baseline scenario gets the empty state.

    The producer accepts pay-period / month / year windows, but S-P2 exposes
    only the calendar-month picker (the S-P1 gate ruling).  The default is the
    most recent COMPLETED month (the prior calendar month); a partial current
    month would mislabel an incomplete total.  Forward navigation is capped at
    the current month: what is already recorded for a later month's plans is
    shown when that month comes.

    Query parameters:
        month: Calendar month 1-12 (default: the prior month), clamped to
            [1, 12] like the sibling tabs.
        year: Calendar year (default: the prior month's year), clamped to
            [2000, 2100].

    A direct (non-HTMX) request renders the shell with the Spending tab
    active (D13), which then auto-loads this partial.
    """
    today = to_display_date(datetime.now(timezone.utc))
    default_year, default_month = analytics_view.prev_month(
        today.year, today.month,
    )
    month = request.args.get("month", default_month, type=integer_arg)
    year = request.args.get("year", default_year, type=integer_arg)
    month = max(1, min(12, month))
    year = max(2000, min(2100, year))

    shell = _tab_shell_if_not_htmx("spending")
    if shell is not None:
        return shell

    window = spending_report_service.SpendingWindow(
        window_type="month", month=month, year=year,
    )
    report = spending_report_service.compute_spending_report(
        BalanceContext.build(current_user.id), window,
        user_settings=current_user.settings,
    )

    return render_template(
        "analytics/_spending.html",
        report=report,
        year=year,
        month=month,
        display=(
            analytics_view.build_spending_display(report)
            if report is not None else None
        ),
        chart_json=(
            analytics_view.serialize_spending_chart(report)
            if report is not None else None
        ),
        **analytics_view.build_spending_nav(today, year, month),
    )


@analytics_bp.route("/analytics/how-close")
@require_owner
def how_close_tab():
    """HTMX partial: how close a finished paycheck came to what Shekel had shown (step#7101).

    How far what checking came to is from what a forecast written before showed for that day,
    whether that is close by the owner's two settings, what every other forecast of it showed,
    the finished paychecks around it, and what made the difference
    (:func:`app.services.how_close_report.how_close_report`).  Before any finished paycheck has
    an answer, it says when the first one will.

    Query parameters:
        period_id: The paycheck, one that has an answer; the last that does where none is named.
        at: Which forecast to compare with, counted from the newest: 0, -1 for the one before
            it, and so on; the one three months before where it is absent.  The slider's own
            value, and the same for every paycheck the tab shows.

    A direct (non-HTMX) request renders the shell with this tab active, which then loads this
    partial with the same parameters.  A paycheck with no answer is a 404, as one of another
    owner's is.
    """
    period_id = request.args.get("period_id", type=integer_arg)
    at = request.args.get("at", type=integer_arg)
    _validate_owned_or_abort(PayPeriod, period_id)
    shell = _tab_shell_if_not_htmx("how_close", period_id=period_id, at=at)
    if shell is not None:
        return shell
    ctx = BalanceContext.build(current_user.id, as_of=display_today())
    report = how_close_report(
        ctx, current_user.settings, period_id, None if at is None else max(-at, 0),
    )
    if report is None:
        if period_id is not None:
            abort(404)
        return render_template(
            "analytics/_how_close_not_yet.html",
            to_come=still_to_come(ctx, current_user.settings),
        )
    return render_template(
        "analytics/_how_close.html",
        shown=_how_close_view.how_close_shown(report),
        period_id=report.chosen.paycheck.period_id,
        before=report.before,
        after=report.after,
        at=at,
        **_how_close_view.settings_said(current_user.settings),
    )


@analytics_bp.route("/analytics/budgets")
@require_owner
def budgets_tab():
    """HTMX partial: which budgets are not what they really come to (step#7650, ruling#7920).

    Each repeating expense's amount, and the money set aside for one-time expenses, beside what
    its finished rounds came to (:func:`app.services.budget_check.budget_check`), with an
    amount to use where they say one; and what the owner keeps cancelling.

    A direct (non-HTMX) request renders the shell with this tab active.
    """
    shell = _tab_shell_if_not_htmx("budgets")
    if shell is not None:
        return shell
    ctx = BalanceContext.build(current_user.id, as_of=display_today())
    return render_template(
        "analytics/_budgets.html",
        shown=_budgets_view.budgets_shown(
            budget_check(ctx), ctx.calendar().cadence.periods_per_year,
        ),
    )


@analytics_bp.route("/analytics/variance")
@analytics_bp.route("/analytics/trends")
@analytics_bp.route("/analytics/year-end")
@require_owner
def retired_tab():
    """Redirect a retired Analytics tab URL to the main page (Slice 4).

    The Variance and Trends pills were folded into Spending (Slice 3) and
    the Year-End pill into Taxes (Slice 2); the Slice-4 shell collapse
    removes their nav pills entirely.  These three URLs (and their former
    ``?format=csv`` exports) now 302 to ``/analytics`` so an old bookmark or
    external link lands on the current page instead of 404ing.  All the
    surviving analytics data lives on the current pills (Calendar,
    Spending, Statements, Taxes).
    """
    return redirect(url_for("analytics.page"))


@analytics_bp.route("/analytics/income-statement")
@require_owner
def income_statement_tab():
    """HTMX partial: confirmed-ledger income statement (Statements pill).

    Reads the worked-out ledger's Income and Expense lines into a
    revenue / cost statement over one window
    (:func:`app.services.ledger_report_service.compute_income_statement`),
    for the baseline scenario only (the deferred multi-scenario policy is
    R8's).  Grouped with the Balance Sheet behind the Statements pill's
    internal toggle; ``active_statement="income"`` marks this half active.

    Query parameters:
        window: 'pay_period' (default), 'month', or 'year'.
        period_id: Pay period ID (for the pay_period window).
        month: Month number 1-12 (for the month window).
        year: Calendar year (for the month/year windows).

    A direct (non-HTMX) request renders the shell with the Statements tab
    active (D13), which then auto-loads this partial (the Statements pill's
    income-statement default).

    **THIS RENDER DERIVES THE OWNER'S PAY CALENDAR ONCE, AND ASKS IT EVERY
    "which paycheck" QUESTION** (plan step C2-f3a, ledger rows **P19** and
    **P49**).  It asked FOUR separate reads of ``budget.pay_periods`` before,
    each answering a question the one derivation answers: which period is
    current (``pay_period_service.get_current_period`` -- SQL whose ``.first()``
    carried NO ``ORDER BY``), the whole list for the ``<select>``, the earliest
    period for the year list, and the chosen period's dates for the heading
    label, that last one issued a second time inside
    ``ledger_report_service``.  Measured on the arch fixture: four statements
    naming ``budget.pay_periods`` and zero calendar derivations, against two
    statements and one derivation now.

    **The day is the OWNER'S civil day**, not the container's.  Every one of
    those reads defaulted to ``date.today()``, which is the process clock;
    ``display_today()`` is the clock the user's own screen is in and the one
    ``routes/_period_options.period_move_options`` already uses for the same
    question.  The two agree only because the image pins
    ``TZ=America/New_York`` (the 2026-06-12 parity audit's finding M01), so
    this removes a dependence on a deployment setting rather than a live
    defect -- and it fixes CI, a script and a bare ``flask run`` on a
    non-Eastern host, where the pin does not reach.
    """
    # IDOR (the same route-boundary guard the calendar uses for
    # ``account_id``): validate a user-supplied ``period_id`` before
    # ``_resolve_window_params`` reads it.  The statement's money queries
    # are user-scoped (a foreign period yields an empty report), but the
    # service reads the period for its window LABEL un-scoped, so a foreign
    # ``period_id`` would otherwise leak the victim's period dates.
    #
    # **It stays a ``get_or_404`` and is deliberately NOT answered from the
    # calendar below**, though the calendar knows the owner's period ids and
    # could.  ``_validate_owned_or_abort`` delegates to
    # ``auth_helpers.get_or_404``, which EMITS the structured
    # ``resource_not_found`` (INFO) and ``access_denied_cross_user`` (WARNING)
    # events the SOC dashboards read; a membership test against the calendar
    # would refuse identically and record nothing.  The audit trail is the
    # reason this read is not one of the four collapsed below.
    _validate_owned_or_abort(
        PayPeriod, request.args.get("period_id", type=integer_arg),
    )

    # D13: a direct navigation renders the shell (Statements active) after the
    # ownership guard, so a foreign period_id still 404s; the report below is
    # then only computed for the actual HTMX partial render.
    shell = _tab_shell_if_not_htmx("statements")
    if shell is not None:
        return shell

    # **The derivation is BELOW the early return, and an adversarial review of
    # this step is why**: it sat above, so every direct navigation -- the
    # bookmark this D13 branch exists for -- paid two queries and a derivation
    # over the owner's whole payday set and threw the value away, then the
    # auto-loaded partial derived it again.  That is the shape
    # ``pay_calendar._loader.cadence_for``'s docstring already records as a
    # defect: resolving BEFORE a producer's early return.  It also moved a
    # ``PayCalendarError`` (ledger row **P35**, closed at plan step C4-b-2)
    # off the shell render, where a legacy owner would have met a 500 on a page
    # that reads no pay-period data at all.  The ORDER is kept on its first
    # reason -- the wasted derivation -- which never depended on that row.
    today = display_today()
    # One read pass, on the owner's day: its calendar is the ``<select>``'s and
    # the statement's, a card's books are its fold's, and the statement stops
    # at its day (ruling#4580, task#4583).
    balance_ctx = BalanceContext.build(current_user.id, as_of=today)
    calendar = balance_ctx.calendar()

    window_type, period_id, month, year = _resolve_window_params(
        calendar, today,
    )
    window = ledger_report_service.StatementWindow(
        window_type=window_type, period_id=period_id, month=month, year=year,
    )
    report = ledger_report_service.compute_income_statement(balance_ctx, window)

    periods = calendar.saved()
    available_years = _get_available_years(calendar, today.year)
    return render_template(
        "analytics/_income_statement.html",
        report=report,
        window_type=window_type,
        period_id=period_id,
        month=month,
        year=year,
        periods=periods,
        available_years=available_years,
        active_statement="income",
    )


@analytics_bp.route("/analytics/balance-sheet")
@require_owner
def balance_sheet_tab():
    """HTMX partial: confirmed-ledger balance sheet as of a date.

    Reads the worked-out ledger's position as of ``as_of``
    (:func:`app.services.ledger_report_service.compute_balance_sheet`):
    Assets, Liabilities, and Equity sections with a derived
    retained-earnings line and a two-part trial-balance tie-out, for the
    baseline scenario only.  Grouped with the Income Statement behind the
    Statements pill's internal toggle; ``active_statement="balance"`` marks
    this half active.

    Query parameters:
        as_of: ISO date (YYYY-MM-DD); defaults to the owner's today
            (``display_today()``) and is clamped to [2000-01-01, today].

    A direct (non-HTMX) request renders the shell with the Statements tab
    active (D13), which then auto-loads the Statements pill's income-statement
    default; the internal toggle reaches this balance sheet.
    """
    # D13: a direct navigation renders the shell (Statements active); the
    # balance sheet below is only computed for the actual HTMX partial render.
    shell = _tab_shell_if_not_htmx("statements")
    if shell is not None:
        return shell

    # The owner's civil day (ruling R-M), not the process clock this read until
    # task#4583: the as-of picker stops at it, and so does the ledger the
    # sheet folds (ruling#4580).
    today = display_today()
    as_of = _resolve_as_of_param(request.args.get("as_of"), today)
    report = ledger_report_service.compute_balance_sheet(
        BalanceContext.build(current_user.id, as_of=today), as_of,
    )

    return render_template(
        "analytics/_balance_sheet.html",
        report=report,
        as_of=as_of,
        today=today,
        active_statement="balance",
    )


# ── Calendar helpers ────────────────────────────────────────────────


def _render_month_view(data, year, month, low_balance, today):
    """Render the month detail calendar view from resolved MonthSummary data.

    Builds a 7-column Sun-Sat calendar grid (each day carrying its projected
    end-of-day balance) and passes the low-balance threshold through for the
    flow strip line and the below-threshold cell coloring.  The caller
    resolves ``data`` via :func:`calendar_service.get_month_detail` (with
    ``today``) so the fetch and its 404 handling stay in the route.

    ``month_end_balance`` is the RUNNING end-of-day balance on the month's
    last calendar day (``daily.daily_balances``), not the period-flat
    ``MonthSummary.projected_end_balance`` scalar -- the P1 as-built ruling:
    the month-end tile must agree with the flow strip's right end (the two
    differ when the month ends mid-period).
    """
    # Build calendar grid (Sunday-start weeks).
    weeks = analytics_view.build_calendar_weeks(year, month, data, today)

    # Compute prev/next month navigation.
    if month == 1:
        prev_month, prev_year = 12, year - 1
    else:
        prev_month, prev_year = month - 1, year

    if month == 12:
        next_month, next_year = 1, year + 1
    else:
        next_month, next_year = month + 1, year

    month_name = cal_mod.month_name[month]

    # Direct indexing, not .get(): the daily-series producer guarantees a
    # key for every day of the range, so a missing last day is a producer
    # defect that must fail loud (KeyError), not silently hide the chip --
    # the same contract the flow-strip serializer relies on.
    days_in_month = cal_mod.monthrange(year, month)[1]
    month_end_balance = (
        data.daily.daily_balances[days_in_month]
        if data.daily is not None else None
    )

    return render_template(
        "analytics/_calendar_month.html",
        data=data,
        weeks=weeks,
        year=year,
        month=month,
        month_name=month_name,
        prev_month=prev_month,
        prev_year=prev_year,
        next_month=next_month,
        next_year=next_year,
        low_balance_threshold=low_balance,
        today=today,
        month_end_balance=month_end_balance,
        account_name=data.account_name,
        flow_strip_json=analytics_view.serialize_flow_strip(
            data, low_balance, today, year, month,
        ),
    )


def _render_year_view(year, account_id, threshold, settings):
    """Render the year overview with 12 month cards."""
    data = calendar_service.get_year_overview(
        user_id=current_user.id,
        year=year,
        account_id=account_id,
        large_threshold=threshold,
        user_settings=settings,
    )

    # Attach month names to each MonthSummary for template display.
    month_cards = []
    for ms in data.months:
        month_cards.append({
            "summary": ms,
            "name": cal_mod.month_name[ms.month],
        })

    return render_template(
        "analytics/_calendar_year.html",
        data=data,
        month_cards=month_cards,
        year=year,
    )


# ── Window helpers ─────────────────────────────────────────────────
# ``_resolve_window_params`` parses the Income Statement tab's window
# selector (the Variance tab that once shared it is retired).


def _resolve_window_params(calendar, today):
    """Parse and apply defaults for the window query parameters.

    The ``window`` / ``period_id`` / ``month`` / ``year`` parsing for the
    Income Statement tab, which discriminates a pay-period / month / year
    window (building a ``StatementWindow`` over the result).  Applies the
    defaults: a bare ``pay_period`` window resolves the user's current
    period (falling back to their most recent, then to a month window when
    the user has no periods at all); a bare ``month`` / ``year`` window fills
    *today*'s fields.  A calendar ``month`` / ``year`` is range-clamped here
    (month to 1-12, year to 2000-2100, the ``calendar_tab`` convention) so a
    hand-crafted out-of-range value cannot reach ``date()`` /
    ``calendar.monthrange()`` in the statement service and raise; the clamp
    is a no-op for the in-range defaults and for the ``pay_period`` window
    (whose ``month`` / ``year`` stay ``None``).

    **Both period reads come off the CALENDAR the caller derived** (plan step
    C2-f3a).  ``period_containing`` is the SAVED-only search, which is exactly
    what ``pay_period_service.get_current_period`` answered -- not
    ``span_containing``, whose projection past the horizon carries
    ``period_id = None`` and would put a ``None`` into ``StatementWindow`` that
    reads as "no window chosen".  The fall-through to a MONTH window for an
    owner with no periods at all is preserved and is why ``None`` here must
    stay a real answer.

    Args:
        calendar: The render's :class:`~app.services.pay_calendar.PayCalendar`,
            derived once by the caller.
        today: The owner's civil day (``display_today()``), supplied by the
            caller so this page holds ONE clock.

    Returns:
        Tuple of (window_type, period_id, month, year); ``month`` and
        ``year`` are either ``None`` or in the clamped ranges above.
    """
    window_type = request.args.get("window", "pay_period")
    if window_type not in ("pay_period", "month", "year"):
        window_type = "pay_period"

    period_id = request.args.get("period_id", type=integer_arg)
    month = request.args.get("month", type=integer_arg)
    year = request.args.get("year", type=integer_arg)

    if window_type == "pay_period" and period_id is None:
        current = calendar.period_containing(today)
        if current is None:
            saved = calendar.saved()
            current = saved[-1] if saved else None
        if current is not None:
            period_id = current.period_id
        else:
            window_type = "month"
            month = today.month
            year = today.year
    if window_type == "month":
        if month is None:
            month = today.month
        if year is None:
            year = today.year
    if window_type == "year" and year is None:
        year = today.year

    # Range-clamp the calendar fields (a no-op for defaults and for a
    # pay_period window's None fields) so neither tab's service constructs
    # an out-of-range date from a hand-crafted query string.
    if month is not None:
        month = max(1, min(12, month))
    if year is not None:
        year = max(2000, min(2100, year))

    return window_type, period_id, month, year


def _tax_year_asked(today):
    """Return the tax year the address names, *today*'s where it names none, within reason."""
    return max(2000, min(2100, request.args.get("year", today.year, type=integer_arg)))


def _refund_days(given):
    """Return the day picked for each refund *given* names, ``None`` where it is not a day.

    Args:
        given: The form or the address, whichever carries them.

    Returns:
        ``{the return: the day}``.  A return *given* does not name is not in it.
    """
    try:
        days = _refund_days_schema.load(given)
    except ValidationError as refused:
        # Each box is judged on its own, so one that is no day costs the other nothing.
        days = {**refused.valid_data, **dict.fromkeys(refused.messages)}
    return {
        kind: days[box] for kind in TaxReturnKindEnum if (box := f"{kind.value}_on") in days
    }


def _refund_offer(ctx, picked=None):
    """Return the refunds the owner can still count, in the account the Budget page is on."""
    return tax_return_offer.refund_offer(
        ctx, resolve_grid_account(ctx.user_id, current_user.settings), picked,
    )


def _render_taxes(ctx, year):
    """Draw the Taxes tab for tax year *year*, every part of it on the one read pass *ctx*."""
    report = tax_report_service.compute_tax_report(ctx, year)
    # The state of the filer's state return: none only with no active job, and no report.
    state_code = ctx.amounts().tax_years.state_code
    last_planned = tax_return_outlook.last_year_in_plan(ctx)
    return render_template(
        "analytics/_taxes.html",
        report=report,
        year=year,
        # Every year whose refund the owner can meet in the grid has its page.
        available_years=_get_available_years(
            ctx.calendar(), max(ctx.as_of.year, last_planned or ctx.as_of.year),
        ),
        display=(
            analytics_view.build_taxes_display(report)
            if isinstance(report, tax_report_service.TaxReport) else None
        ),
        returns=() if report is None else _tax_returns_view.returns_shown(
            tax_return_outlook.tax_return_outlooks(ctx, year), state_code,
        ),
        offer=_refund_offer(ctx),
    )


def _get_available_years(calendar, last_year):
    """Build the list of years for the year selector dropdown.

    Spans from the user's earliest pay period year through *last_year*, or
    just *last_year* if no periods exist.

    **It was its own ``ORDER BY start_date ... .first()`` query** until plan
    step C2-f3a, which is a fourth read of ``budget.pay_periods`` on a render
    that now derives the schedule once;
    :meth:`~app.services.pay_calendar.PayCalendar.opening_bound` is the same
    question and the same answer, and it is ``None`` for the same owner the
    query returned no row for.

    Args:
        calendar: The render's :class:`~app.services.pay_calendar.PayCalendar`.
        last_year: The last year offered: today's, or on the Taxes tab a later one
            whose refund is in the plan.

    Returns:
        List of year integers in descending order.
    """
    opening = calendar.opening_bound()
    start_year = opening.year if opening is not None else last_year
    return list(range(last_year, start_year - 1, -1))


# ── Balance sheet helpers ──────────────────────────────────────────


def _resolve_as_of_param(raw, today):
    """Parse the balance sheet ``as_of`` query arg to a clamped date.

    Args:
        raw: The raw ``as_of`` query value (an ISO ``YYYY-MM-DD`` string),
            or ``None`` when the argument was absent.
        today: The current date -- both the default and the upper clamp
            bound.

    Returns:
        The parsed date clamped to ``[2000-01-01, today]``; ``today`` when
        *raw* is absent or is not a valid ISO date (a future or pre-2000
        as-of is meaningless for the confirmed ledger, and a garbage value
        must degrade to today rather than raise).
    """
    floor = date(2000, 1, 1)
    if not raw:
        return today
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        return today
    return max(floor, min(today, parsed))
