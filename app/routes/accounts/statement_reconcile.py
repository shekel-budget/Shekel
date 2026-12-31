"""
Shekel Budget App -- The Reconcile page, and the presses that answer its lines

*What was each of these bank lines?*  One page (step#7759, ruling#7757): how many lines need
the owner and how far apart the bank and Shekel are, the lines with a match, the lines with
none, and what has been answered.  **A press is saved when it is made** (ruling#7756): there is
no second press over the page, and every answer has an Undo.

**It moves money, through doors that already exist.**  The routes:

* the page itself, a GET;
* :func:`answer_statement_lines`, which saves one line's answer or the one Yes that covers
  several, through :func:`~app.services.statement_match.apply_reviewed`;
* :func:`state_reconcile_merchant_rules`, which records *Always put La Cocina there*, through
  the rule door the list of stores posts to, and moves no money;
* :func:`statement_reconcile_match`, which draws the items one line could be and what the
  ticked ones come to, and writes nothing.  It is a POST because it carries the line's form;
* :func:`release_from_reconcile`, Undo of a match, which asks first (ruling#7558);
* :func:`unskip_from_reconcile`, Undo of a skipped line, which does not.

What a request asks for is read in :mod:`._reconcile_query`, a press and what came of it in
:mod:`._reconcile_press`, and both are drawn in :mod:`._reconcile_answer`.

Services boundary: this module owns the HTTP-shaped concerns -- ownership, form parsing, URLs
-- and delegates every read and write to :mod:`app.services.statement_match`.
"""

import logging

from flask import abort, render_template, request, url_for
from flask_login import current_user

from app.exceptions import ValidationError
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._cash_page import load_cash_account_or_404
from app.routes.accounts._reconcile_answer import answered, page
from app.routes.accounts._reconcile_press import (
    Answer,
    nothing_saved,
    read_press,
    saved,
)
from app.routes.accounts._reconcile_query import (
    asked_view,
    read_match,
    read_picks,
)
from app.routes.accounts._statement_doors import (
    StatementDoorContext,
    fragment_door,
    log_pass_applied,
    run_one_id_door,
    run_statement_fragment_door,
)
from app.routes.accounts._statement_release import release_and_return
from app.routes.accounts._statement_rules import record_submitted_rules
from app.schemas.validation.statements import StatementSkipReleaseSchema
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    MatchAsk,
    MatchReach,
    ReviewScope,
    always_offers,
    apply_reviewed,
    opened_match,
    refused_match,
    review_set,
    unskip_line,
)
from app.utils.auth_helpers import require_owner
from app.utils.digit_strings import parse_row_id
from app.utils.error_fragments import designed_error

_logger = logging.getLogger(__name__)

#: The schema of a skipped line's Undo, constructed at import like every sibling's.
_unskip_schema = StatementSkipReleaseSchema()

#: The items one line could be, and what the ticked ones come to.
_MATCH_PANE = "accounts/_statement_reconcile_match.html"

#: The field *Always put X there?* names its line with, so the answer is drawn under it.
_ANSWERED_LINE = "answered_line"

#: What a line says when the database failed.  It names no table: the traceback goes to the
#: log.  "Nothing was saved" is true because the door owns the unit of work.
_DB_ERROR_MESSAGE = "Something went wrong and nothing was saved. Try it again."


@accounts_bp.route("/accounts/<int:account_id>/statements/reconcile")
@require_owner
def statement_reconcile(account_id):
    """Render the Reconcile page.

    Args:
        account_id: The account to reconcile.

    Returns:
        The page, or a 404 when the account is not the caller's or is a kind that has no bank
        statement: the security response rule's answer for both "not found" and "not yours".
    """
    account = load_cash_account_or_404(account_id)
    return page(account, asked_view(), BalanceContext.build(current_user.id))


@accounts_bp.route(
    "/accounts/<int:account_id>/statements/reconcile", methods=["POST"],
)
@require_owner
def answer_statement_lines(account_id):
    """Save what one press says its lines are, and answer with those lines.

    The unit of work is the request: each act runs in a savepoint of its own, so a refused one
    leaves nothing behind while the others are saved, and this route commits once.  A failure
    outside a designed refusal saves nothing at all.

    Args:
        account_id: The account being reconciled.

    Returns:
        The lines pressed, each as the books now hold it, at 200, whichever were refused; or
        the same with one sentence at 400 where nothing could be done.  With no script, the
        page (:func:`~._reconcile_answer.answered`).
    """
    account = load_cash_account_or_404(account_id)
    view = asked_view()
    press = read_press(request.form)

    def _render(ctx, *, outcome=None, error=None):
        """Draw the answer from *ctx*, a read made after the commit or the rollback."""
        return answered(
            account, view, ctx,
            nothing_saved(press, view, error) if outcome is None
            else saved(press, view, *outcome),
        )

    if press.refusal is not None:
        return _render(BalanceContext.build(current_user.id), error=press.refusal)

    def _apply():
        """Save the press inside the caller's transaction.

        Returns:
            ``(BatchOutcome, offers)``: what each act came to, and the rule each saved line
            could become.
        """
        scope = ReviewScope.build(BalanceContext.build(current_user.id), account_id)
        outcome = apply_reviewed(press.batch, scope)
        return outcome, always_offers(press.batch.creations, outcome.applied, scope)

    def _record(result):
        """Log what the press did, after the commit that made it true."""
        log_pass_applied(
            _logger, "Bank lines were answered on Reconcile.",
            account_id=account_id, item_count=press.item_count, outcome=result[0],
        )

    return run_statement_fragment_door(
        fragment_door(
            _logger, render=_render, account_id=account_id,
            act="answer bank lines", db_error_message=_DB_ERROR_MESSAGE,
        ),
        _apply,
        _record,
    )


@accounts_bp.route(
    "/accounts/<int:account_id>/statements/reconcile/merchants",
    methods=["POST"],
)
@require_owner
def state_reconcile_merchant_rules(account_id):
    """Record *Always put La Cocina there*, and draw the line it was asked under.

    It moves no money: a rule says where a store's LATER purchases go.  The act is
    :func:`~._statement_rules.record_submitted_rules`, which the list of stores posts to, off
    the same field names, so one grader and one writer serve both.

    Args:
        account_id: The account being reconciled.

    Returns:
        The line with what was recorded said under it, at 200, or why nothing was, at 400;
        with no script, the page.
    """
    account = load_cash_account_or_404(account_id)
    view = asked_view()
    line_id = parse_row_id(request.form.get(_ANSWERED_LINE, ""))
    outcome = record_submitted_rules(
        request.form, current_user.id, account_id, _logger,
    )
    return answered(
        account, view, BalanceContext.build(current_user.id),
        Answer(
            line_ids=() if line_id is None else (line_id,),
            said={} if line_id is None else {line_id: _rule_sentence(outcome)},
            was_refused=outcome.refusal is not None,
        ),
    )


def _rule_sentence(outcome) -> str:
    """Return what the line says of the rule just asked for.

    Args:
        outcome: What the rule door did (:class:`~._statement_rules.RuleOutcome`).

    Returns:
        The door's own sentence for what it recorded or refused; or, for a rule another page
        had already given, that there was nothing to change.
    """
    if outcome.refusal is not None:
        return outcome.refusal
    told = (*outcome.recorded.stated, *outcome.recorded.refused)
    return " ".join(told) if told else "That was already your rule for this store."


# **POST-only deliberately.**  A ``GET`` would enrol ``line_id`` in the ``url_map`` sweep of
# ``test_no_baseline_policy``, which demands a row per converter it finds.
@accounts_bp.route(
    "/accounts/<int:account_id>/statements/reconcile/line/<int:line_id>/match",
    methods=["POST"],
)
@require_owner
def statement_reconcile_match(account_id, line_id):
    """Draw the items one line could be, and what the ticked ones come to.

    **It writes nothing**, so it may run on every tick and every word typed in the search.  It
    takes the form a press of *Match* would send and runs the door's own reads and refusals
    over it, so the difference on the page and the one the door compares are one derivation.

    The items are the line's own paycheck's and those the line names (ruling#7804), and every
    one on the account when he searches (:class:`~app.services.statement_match.MatchReach`).

    Args:
        account_id: The account being reconciled.
        line_id: The bank line.

    Returns:
        The items at 200, or with one refusal sentence at 400, marked so htmx draws it.
    """
    account = load_cash_account_or_404(account_id)
    scope = ReviewScope.build(BalanceContext.build(current_user.id), account_id)
    review = review_set(scope)

    # The line is found in the PASS rather than queried for, so someone else's line, one a
    # match already claims, and one the pass never asked about all get one answer.
    subject = review.card_subject(line_id)
    if subject is None:
        abort(404)
    submitted, refusal = read_match(request.form, line_id)
    if refusal is not None:
        return designed_error(
            render_template(
                _MATCH_PANE, account=account,
                opened=refused_match(review, subject), refusal=refusal,
            ),
            400,
        )
    # No event and no commit: nothing was written, and a line in the audit trail for every
    # tick would say otherwise.
    return render_template(
        _MATCH_PANE,
        account=account,
        opened=opened_match(
            scope, review,
            MatchAsk(
                subject=subject,
                submitted=submitted,
                query=request.form.get(f"q-{line_id}", ""),
                reach=MatchReach.THE_PERIOD,
                picks=read_picks(request.form, line_id),
            ),
        ),
        refusal=None,
    )


@accounts_bp.route(
    "/accounts/<int:account_id>/statements/reconcile/release",
    methods=["POST"],
)
@require_owner
def release_from_reconcile(account_id):
    """Ask before one match is undone, or undo it and come back to the page.

    It moves money, and the question, the act and its receipt are
    :func:`~._statement_release.release_and_return`'s, which the import's own list posts to
    as well.

    Args:
        account_id: The account being reconciled.

    Returns:
        The question, or a redirect to the view the press was made on, with the receipt or the
        refusal.
    """
    account = load_cash_account_or_404(account_id)
    return release_and_return(
        account, "accounts.statement_reconcile", **asked_view().args,
    )


def _unskip_report(_line_id: int) -> "tuple[str, str]":
    """Return the flash for one skipped line put back.

    It names no figure and nothing removed: a skip had recorded no money, so its undo takes
    none back.  The line it is handed goes unsaid, since that is on the page again.

    Returns:
        ``(message, category)``.
    """
    return "The line is back in the list.", "info"


@accounts_bp.route(
    "/accounts/<int:account_id>/statements/reconcile/unskip",
    methods=["POST"],
)
@require_owner
def unskip_from_reconcile(account_id):
    """Put one skipped line back in the list.

    It moves no money and can move none, and it asks nothing first: a skip changed no item of
    his, so there is nothing to list (a recorded Decision, where ruling#168 had every undo
    ask).

    Args:
        account_id: The account being reconciled.

    Returns:
        A redirect to the view the press was made on, with the receipt or the refusal.
    """
    account = load_cash_account_or_404(account_id)
    return run_one_id_door(
        _unskip_schema, "skip_id",
        StatementDoorContext(
            logger=_logger,
            refusal=ValidationError,
            log_message="user_id=%d failed to undo a skip on account %d",
            log_args=(current_user.id, account.id),
            flash_message=(
                "Something went wrong undoing that skip.  Nothing was "
                "changed."
            ),
            target=url_for(
                "accounts.statement_reconcile", account_id=account.id, **asked_view().args,
            ),
        ),
        lambda skip_id: unskip_line(skip_id, current_user.id, account.id),
        _unskip_report,
    )
