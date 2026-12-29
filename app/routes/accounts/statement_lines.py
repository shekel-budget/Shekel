"""
Shekel Budget App -- One day's recorded bank lines, each with its own Remove

"Which lines has the app recorded for this day, and how do I take away the
wrong one?"  step#1241 (finding#1458, ruling#5281).

**The import refusals are about one LINE, and the only undo was a whole
IMPORT.**  When the bank rewords a line the app already holds, the file is
refused, and from plan step ``bank_import:X-f6b-1`` until this page a line went
only with the last import showing it, so deleting imports repaired one line by
deleting every import that showed it, with every line and accepted match
those imports alone held.  This page is the repair: every line recorded as
posted on one day, its amount, what the bank calls it now, the imports that
show it, and its own Remove
(:func:`~app.services.statement_import.remove_line`).  The statements page's
recent lines link each day here, and an import a recorded line stands in the
way of is sent here with its refusal
(:class:`~app.services.statement_import.StatementLineInTheWay`).

**A day with nothing recorded is a page, not a 404**: removing the last line
of a day comes back here, and the day is a date the owner asked about rather
than a row that may not be theirs.  Ownership is the ACCOUNT's, proved before
anything is read.

**It gates on the account KIND as well as on ownership**
(:func:`~app.routes.accounts._cash_page.load_cash_account_or_404`), for the
reason the statements page gives: a loan or a property has no bank statement.

**Why a module of its own.**  The statements page is the upload form, the
imports table and the receipt of what standing rules filed; this is one day of
lines and the door that removes one.  The cut is the one
:mod:`app.routes.accounts.bank_agreement` made along the same seam.

Services boundary: this module owns the HTTP-shaped concerns -- ownership, the
day argument, form parsing, flashes and redirects -- and delegates every read
and write to :mod:`app.services.statement_import`.
"""

import logging
from functools import partial

from flask import render_template, url_for
from flask_login import current_user

from app.exceptions import ValidationError
from app.routes.accounts._asked_day import requested_day
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._cash_page import load_cash_account_or_404
from app.routes.accounts._statement_doors import StatementDoorContext
from app.routes.accounts._statement_receipt import (
    NO_CHECKED_BALANCE_LEFT,
    forgotten_merchants_sentence,
)
from app.routes.accounts._undo_doors import UndoPress, became, run_undo_door
from app.routes.accounts._undo_words import Question, came_to, line_question
from app.schemas.validation.statements import StatementLineRemoveSchema
from app.services.statement_import import (
    LineRemoval,
    lines_posted_on,
    remove_line,
)
from app.utils.auth_helpers import require_owner
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_LINE_REMOVED,
    log_event,
)

_logger = logging.getLogger(__name__)

#: One schema instance, constructed at import like every sibling's.
_remove_schema = StatementLineRemoveSchema()


@accounts_bp.route("/accounts/<int:account_id>/statements/lines")
@require_owner
def statement_lines(account_id):
    """Render every line recorded as posted on one day, each with its Remove.

    Args:
        account_id: The account whose lines to show.

    Returns:
        The rendered page, or a 404 when the account is not the caller's, is
        a kind that has no bank statement, or the ``day`` argument is missing
        or is not a day (:func:`~._asked_day.requested_day`).
    """
    account = load_cash_account_or_404(account_id)
    day = requested_day()
    return render_template(
        "accounts/statement_lines.html",
        account=account,
        day=day,
        lines=lines_posted_on(current_user.id, account.id, day),
    )


def _removal_flash(
    account_id: int, removal: LineRemoval, question: Question,
) -> "tuple[str, str]":
    """Log the business event and return the flash, AFTER the commit.

    **It reports what was actually removed rather than "done"**, the import
    delete's rule (``statements._removal_flash``): this act can reach past
    the line, undoing its match and what that match said and made, and
    withdrawing the balances worked out over its day.  It always says that
    the imports which showed the line stop covering its day (ruling#5438),
    because every removal does that.  Every figure was
    counted as the act ran, because afterwards the rows are gone, and each
    clause renders only when its figure is non-zero.

    **The event carries no wording and no amount of the line**: the log has
    never held what the bank called a line (``_statement_doors.log_refusal``
    states that rule), so it names the line by its id and its day.

    Args:
        account_id: The account the line was on.
        removal: What :func:`~app.services.statement_import.remove_line` did.
        question: The question it answered.

    Returns:
        ``(message, category)``.
    """
    log_event(
        _logger, logging.INFO, EVT_STATEMENT_LINE_REMOVED, BUSINESS,
        "A recorded bank line was removed on its own.",
        user_id=current_user.id, account_id=account_id,
        line_id=removal.line_id,
        posted_on=removal.posted_on.isoformat(),
        imports=removal.imports,
        match_released=removal.match_released,
        freed_lines=removal.freed_lines,
        rows_removed=len(removal.undone.removed),
        cash_removed=str(removal.undone.removed_cash),
        skip_forgotten=removal.skip_forgotten,
        anchors_released=removal.anchors_released,
        merchants_forgotten=removal.merchants_forgotten,
    )
    freed = (
        f", and the {removal.freed_lines} other bank line(s) it named are "
        f"unexplained again"
        if removal.freed_lines else ""
    )
    released = (
        f"  The accepted match naming it was undone{freed}."
        f"{came_to(question, removal.undone.removed_cash)}"
        if removal.match_released else ""
    )
    unskipped = (
        "  You had skipped it, and that answer went with it."
        if removal.skip_forgotten else ""
    )
    # A balance is PLACED on the day its file states it, and worked out over
    # the lines of every day up to it: what rests on this line is the second,
    # so the sentence names the line's day as what the balance was worked out
    # over, never as where it was placed.
    unplaced = (
        f"  {removal.anchors_released} checked balance(s) had been worked out "
        f"over {removal.posted_on}'s lines, so they were released and "
        f"{NO_CHECKED_BALANCE_LEFT}"
        if removal.anchors_released else ""
    )
    forgotten_merchants = forgotten_merchants_sentence(
        removal.merchants_forgotten,
    )
    return (
        f"Removed the bank line '{removal.description}' of "
        f"{removal.amount:+,.2f} posted on {removal.posted_on}.  The "
        f"{removal.imports} import(s) that showed it stay, each one line "
        f"fewer.  Each of them no longer covers {removal.posted_on} until you "
        f"import a file that covers it, so none of them carries the bank's "
        f"balance across that day.{released}{unskipped}{unplaced}"
        f"{forgotten_merchants}",
        "info",
    )


@accounts_bp.route(
    "/accounts/<int:account_id>/statements/lines/remove", methods=["POST"],
)
@require_owner
def remove_statement_line(account_id):
    """Ask before one recorded bank line is removed, or remove it.

    **It undoes the match naming the line**, which can move money: the
    question lists what becomes of each item, and the flash says the same
    (:mod:`._undo_doors`).  An undo that is refused refuses the whole act,
    which changes nothing
    (:func:`~app.services.statement_import.remove_line`).

    The day it comes back to is the form ACTION's ``day`` argument, read by
    the page's own reader, so the removal and its refusals land on the page
    the Remove was pressed on, and the owner reads what happened beside the
    lines it happened to.  A database error is meant to land there too; until
    step#5329 it rolls the removal back and answers 500.

    Args:
        account_id: The account the line is on.

    Returns:
        The question, or a redirect to that day's page with a flash saying
        exactly what was removed or why nothing was; or a 404 for an account
        that is not the caller's, a kind with no statement, or a ``day`` that
        is not a day.
    """
    account = load_cash_account_or_404(account_id)
    day = requested_day()
    return run_undo_door(UndoPress(
        word="Remove",
        schema=_remove_schema,
        field="line_id",
        act=lambda line_id: remove_line(line_id, current_user.id, account.id),
        question=lambda removal: line_question(removal, became(removal.undone)),
        report=partial(_removal_flash, account.id),
        door=StatementDoorContext(
            logger=_logger,
            refusal=ValidationError,
            log_message=(
                "user_id=%d failed to remove a bank line on account %d"
            ),
            log_args=(current_user.id, account_id),
            flash_message=(
                "Something went wrong removing that bank line.  Nothing was "
                "changed."
            ),
            target=url_for(
                "accounts.statement_lines", account_id=account_id,
                day=day.isoformat(),
            ),
        ),
    ))
