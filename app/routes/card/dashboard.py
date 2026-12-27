"""
Shekel Budget App -- Card route package: the card's own page.

A credit card's page (step#1035; rulings #5541, #5542, #5543 and #5671): what
it owes and the payday that pays it, beside its latest statement's figures,
over a day-by-day path from that statement to its due date
(:func:`app.services.card_page.card_page_figures`, one value off one read
pass).  Below the band: this cycle's purchases beside the Payment and Card
terms summaries (ruling#5674); the short-statement warnings above
everything; and the anchored-cash surfaces a card shares with checking (the
reconcile panel, the Outstanding difference and the Balance history), each
from its own module's builder, so the two pages cannot come to disagree about
any of them.  The loan dashboard's shape (``app/routes/loan/dashboard.py``):
the page, a refresh fragment each for its band, its purchases and its Interest
section, and the hero the anchor editor reverts to.

``accounts.cash_detail`` sends a card here (a bookmark of its old address
still lands), and ``_acct_macros.detail_endpoint`` links a card here.
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask import redirect, render_template, request, url_for
from flask_login import current_user

from app.enums import CardPaymentModeEnum
from app.models.account import Account
from app.models.credit_card_params import CreditCardParams
from app.routes.accounts.history import balance_history_context
from app.routes.accounts.outstanding import outstanding_context
from app.routes.accounts.reconcile import (
    panel_id,
    reconcile_context,
    reconcile_statement,
)
from app.routes.card._bp import card_bp
from app.routes.card._helpers import load_card_or_404, load_configured_card_or_404
from app.routes.card._page import card_page_context, interest_context
from app.routes.card._terms_form import RefusedSave, form_sent_back
from app.routes.card.balance_question import (
    question_on_the_band,
    with_their_paychecks,
)
from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext
from app.services.card_page import (
    CardStatementFigures,
    DayPath,
    card_owed,
    card_page_figures,
    cycle_purchases,
)
from app.services.card_terms import load_card_term_versions
from app.services.liability_sign import WordedBalance, worded_owed
from app.utils.auth_helpers import require_owner

#: The chart's x-axis day label: month abbreviation and un-padded day ("Dec 20"),
#: the cash detail trend's convention.
_CHART_DAY = "%b %-d"


@dataclass(frozen=True)
class StatementOnBand:
    """The latest statement's figures as the band's chips state them.

    Attributes:
        figures: The figures the card's terms decide
            (:class:`~app.services.card_page.CardStatementFigures`).
        balance: Its balance in the page's words (ruling#5542): what it owed,
            or the credit it held, never a minus sign
            (:func:`~app.services.liability_sign.worded_owed`).
        left_to_pay: What is left to pay of its balance as the plan stands
            (the statement balance's
            :attr:`~app.services.balance_at.StatementToFallDue.still_to_pay`):
            by its due date until that passes, then what the money in since
            its close, late payments included, has not paid.
        minimum_left: What was left to pay of its minimum at its due date's
            end (the minimum's
            :attr:`~app.services.balance_at.StatementToFallDue.left_by_due_date`,
            ruling#5785), which the Minimum chip states until then, beside
            its met or missed answer
            (:attr:`~app.services.balance_at.StatementToFallDue.minimum_met`).
    """

    figures: CardStatementFigures
    balance: WordedBalance
    left_to_pay: Decimal
    minimum_left: Decimal


def _statement_on_band(figures: CardStatementFigures) -> StatementOnBand:
    """Return the chips' reading of the card's latest statement.

    Args:
        figures: The figures the card's terms decide.

    Returns:
        The :class:`StatementOnBand`.
    """
    latest = figures.latest
    return StatementOnBand(
        figures=figures,
        balance=worded_owed(latest.balance),
        left_to_pay=latest.still_to_pay[CardPaymentModeEnum.STATEMENT_BALANCE],
        minimum_left=latest.left_by_due_date[CardPaymentModeEnum.MINIMUM_PAYMENT],
    )


def _day_path_chart(path: DayPath, today: date) -> str:
    """Serialize the day path to the chart's ``data-chart`` JSON.

    The page's one Chart.js serialization boundary: ``float`` lives only here,
    never in a calculation.  ``owed`` is what the card owes at the end of each
    day, plotted; ``figures`` and ``words`` state each day's figure as the
    page's hero does (:func:`~app.services.liability_sign.worded_owed`,
    ruling#5542), so the tooltip reads "$50.00 credit" for a card in credit
    and the script states no sign rule.  ``today_index`` is the pass's day's
    position, where the solid line turns dashed.  Each close is marked on its
    own day, the last day its statement covers, and each due date on its.  A
    close is marked by its date alone (task#5728): the point under it is what
    the card held, not its statement's balance, which the band's chip states
    (:class:`StatementOnBand`).

    Args:
        path: The card's :class:`~app.services.card_page.DayPath`, which holds
            *today* (it runs from the latest close, before the pass's day, to a
            due date on or after it).
        today: The pass's day.

    Returns:
        The JSON string.
    """
    days = [day for day, _owes in path.owed_by_day]
    position = {day: index for index, day in enumerate(days)}
    worded = [worded_owed(owes) for _day, owes in path.owed_by_day]
    return json.dumps({
        "labels": [day.strftime(_CHART_DAY) for day in days],
        "owed": [float(owes) for _day, owes in path.owed_by_day],
        "figures": [float(statement.figure) for statement in worded],
        "words": [statement.word for statement in worded],
        "today_index": position[today],
        "closes": [
            {
                "at": position[closes],
                "on": closes.strftime(_CHART_DAY),
            }
            for closes in path.closes
        ],
        "due_dates": [
            {"at": position[due_on], "on": due_on.strftime(_CHART_DAY)}
            for due_on in path.due_dates
        ],
    })


def card_band_context(
    account: Account, ctx: BalanceContext, versions: list[CreditCardParams],
) -> dict:
    """The band's context: the hero, its caption and payment lines, the chips, the chart.

    One builder for the page and for the band's refresh fragment
    (:func:`band`), so a refresh cannot disagree with the page it redraws.

    Args:
        account: A card, owner-checked by the caller.
        ctx: The request's read pass.
        versions: The card's terms versions, which the request reads once
            (:func:`app.services.card_terms.load_card_term_versions`).

    Returns:
        ``account``; ``figures`` (the
        :class:`~app.services.card_page.CardPageFigures`); ``hero``, what it
        owes in the page's words (ruling#5542); ``owed_today``, whether that
        figure is as of the pass's day itself rather than the end of a later
        day in its paycheck, which the caption says; ``today``, the pass's
        day, which a payment line dated then names as today's; ``asking``, what
        its balances leave unexplained and the payments asked about for it
        (:func:`~.balance_question.question_on_the_band`), ``None`` with nothing;
        ``counted_already``, each payment its balances hold beside what they went down by,
        with its paycheck's address;
        ``statement``, the
        :class:`StatementOnBand`, and ``chart_json``, its day path's data,
        both ``None`` for a dormant card, which has no statement.
    """
    figures = card_page_figures(account, ctx, versions)
    statement = figures.statement
    return {
        "account": account,
        "figures": figures,
        "hero": worded_owed(figures.owed),
        "owed_today": figures.owed_on == ctx.as_of,
        "today": ctx.as_of,
        "asking": (
            None if figures.unexplained is None
            else question_on_the_band(account, figures.unexplained, ctx)
        ),
        "counted_already": (
            [] if figures.went_down is None
            else with_their_paychecks(figures.went_down.counted, ctx)
        ),
        "statement": None if statement is None else _statement_on_band(statement),
        "chart_json": (
            None if statement is None
            else _day_path_chart(statement.day_path, ctx.as_of)
        ),
    }


def render_card_page(account: Account, refused: RefusedSave | None = None) -> str:
    """Draw the card's page, with its terms form as it was sent where a save was refused.

    The ONE renderer of ``card/dashboard.html``: :func:`dashboard` shows it,
    and the terms' save door answers a refused save with it (step#6149, its
    Decision 14), so what was typed comes back on the page it was typed on.

    ONE read pass for the whole page, as the cash detail page holds: the band,
    the warnings, the reconcile
    panel, the Outstanding difference and the Balance history all fold the
    card, and the pass memoizes the fold.  The Balance history and the
    Outstanding difference are nested under one name each for the reason the
    cash page nests them: the reconcile panel publishes ``account`` and
    ``panel_id``, and splatting another builder's keys over them would re-root
    that panel's POST target.  The other builders' keys are disjoint, and are
    merged into one mapping, so ``account`` is passed once.  The card's terms
    are read once, for the summaries and the band alike.

    Args:
        account: A card, owner-checked by the caller, with no write pending.
        refused: Why the terms save this request posted was refused, its form
            read off the request; ``None`` for a page that answers no save.

    Returns:
        The rendered page.
    """
    ctx = BalanceContext.build(current_user.id)
    versions = load_card_term_versions(account.id)
    context = {
        **reconcile_context(
            account, panel=panel_id(account.id),
            statement=reconcile_statement(account, ctx),
            ctx=ctx,
        ),
        **card_page_context(
            account, ctx, versions,
            None if refused is None
            else form_sent_back(versions, request.form, refused),
        ),
        **card_band_context(account, ctx, versions),
    }
    return render_template(
        "card/dashboard.html",
        history=balance_history_context(account, ctx),
        books_difference=outstanding_context(account, ctx),
        **context,
    )


@card_bp.route("/accounts/<int:account_id>/card")
@require_owner
def dashboard(account_id):
    """The card's own page (:func:`render_card_page`).

    Gated by :func:`~app.routes.card._helpers.load_card_or_404` (404 for
    not-found, not-yours and not-a-card alike).
    """
    return render_card_page(load_card_or_404(account_id))


@card_bp.route("/accounts/<int:account_id>/card/band")
@require_owner
def band(account_id):
    """HTMX partial: redraw the card's band on ``balanceChanged``.

    A true-up from the hero moves what the card owes, its latest statement's
    figures and its day path together, so the whole band is redrawn from the
    builder the page uses (:func:`card_band_context`).  Non-HTMX requests go to
    the page itself (the band is a fragment), as the cash band's do.
    """
    if not request.headers.get("HX-Request"):
        return redirect(url_for("card.dashboard", account_id=account_id))
    account = load_card_or_404(account_id)
    return render_template(
        "card/_band.html",
        **card_band_context(
            account, BalanceContext.build(current_user.id),
            load_card_term_versions(account.id),
        ),
    )


@card_bp.route("/accounts/<int:account_id>/card/purchases")
@require_owner
def purchases(account_id):
    """HTMX partial: redraw this cycle's purchases on ``balanceChanged``.

    A purchase marked posted, or a true-up, moves what the cycle lists and in
    which ink, so the list is redrawn from the producer the page reads
    (:func:`~app.services.card_page.cycle_purchases`), and from nothing else:
    the page draws it from the band's figures, off its one read pass, and this
    from a pass of its own.  A dormant card has no cycle, so its page draws no
    list and this draws nothing.  Non-HTMX requests go to the page itself.
    """
    if not request.headers.get("HX-Request"):
        return redirect(url_for("card.dashboard", account_id=account_id))
    account = load_card_or_404(account_id)
    versions = load_card_term_versions(account.id)
    return render_template(
        "card/_purchases.html",
        purchases=(
            cycle_purchases(account, BalanceContext.build(current_user.id), versions)
            if versions else None
        ),
    )


@card_bp.route("/accounts/<int:account_id>/card/interest")
@require_owner
def interest(account_id):
    """HTMX partial: redraw the card's Interest section on ``balanceChanged``.

    A balance typed moves what the card owes, and so what its next close charges, and
    holds a charge this app could not work out, so the section is redrawn from the
    builder the page uses (:func:`~app.routes.card._page.interest_context`).  404 for
    not-found, not-yours, not-a-card and a card with no terms alike, whose page draws no
    section.  Non-HTMX requests go to the page itself.
    """
    if not request.headers.get("HX-Request"):
        return redirect(url_for("card.dashboard", account_id=account_id))
    account = load_configured_card_or_404(account_id)
    return render_template(
        "accounts/_card_interest_figures.html",
        account=account,
        **interest_context(account, BalanceContext.build(current_user.id)),
    )


def render_card_balance_hero(account: Account) -> str | None:
    """Draw the card page's balance hero, or ``None`` for an account that is no card.

    The card page's DRAW in the anchor editor's table of screens (rulings
    R-CC74 / R-CC77): the ONE function behind :func:`balance_hero`, the Cancel
    / Escape target ``revert=card`` maps to, and behind a save opened from the
    hero, which answers with it before its ``balanceChanged`` redraws the band.
    Off a read pass this opens, as the GET's always is, and it reads what the
    card owes alone (:func:`~app.services.card_page.card_owed`, the page's
    hero's own producer), so it prices no statement, path or purchase.

    **It never aborts**, because a save calls it after its write has
    committed: it has no refusal of its own, and what it reads raises only as
    :func:`~app.services.card_page.card_owed` says, on a seam defect, a pass
    with no baseline scenario (which the app's own handler answers) or paydays
    that define no calendar, none a state the save it answers can make.

    Args:
        account: The loaded, ownership-checked account.

    Returns:
        The rendered cell, or ``None`` for an account that is not a card,
        which the save answers with an empty cell and the GET's own gate 404s
        before drawing.
    """
    if not is_revolving(account):
        return None
    owes = card_owed(account, BalanceContext.build(current_user.id))
    return render_template(
        "card/_balance_hero.html", account=account, hero=worded_owed(owes.owed),
    )


@card_bp.route("/accounts/<int:account_id>/card/balance-hero")
@require_owner
def balance_hero(account_id):
    """HTMX partial: the card page's balance hero, the anchor editor's Cancel target.

    The cell is :func:`render_card_balance_hero`'s.  Non-HTMX requests go to
    the page itself.
    """
    if not request.headers.get("HX-Request"):
        return redirect(url_for("card.dashboard", account_id=account_id))
    return render_card_balance_hero(load_card_or_404(account_id))
