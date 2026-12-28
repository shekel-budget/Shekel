"""
Shekel Budget App -- The statement import page, its write door and its undo

"What did my bank actually say?" -- the page that records a statement, the POST
that performs one, and the POST that takes one back.  Plan steps
**bank_import:X-f6a-1** and **X-f6a-4**, ruling **R-FP**.

**The undo is here because a refusal owes one** (finding **N-302**).  Recording
what a bank said is append-only by design -- an observation quietly rewritten is
what ruling **R-FL** exists to prevent -- and that left every refusal terminal:
a restated line, or a first import that named the wrong Shekel account, ended
that account's ability to import at all, while the message told the owner it
"needs a human before anything overwrites it", a promise nothing in ``app/``
could keep.  ``delete_statement_import`` is the human's hands.  It destroys what
the BANK said, and since ruling **R-GG** it MOVES MONEY where the review had
CREATED a row from one of those lines: such a row goes with its line, and the
receipt says how many and how much.  What the owner had put down shows again,
and a row only the match marked Paid stays Paid on that day.

**It RECORDS, and since plan step ``bank_import:X-ge`` it also FILES what the
owner has already decided** (ruling **R-GH**).  Recording still moves no
figure: :func:`~app.services.statement_import.record_statement` writes
``budget.bank_statement_lines`` and stops.  What moves one is the second act in
the same request -- :func:`~app.services.statement_match.file_new_swipes` turns
each NEW swipe line whose merchant carries a standing rule into a purchase in
the destination that rule names, dated by the bank, receipted on this page with
the one-click undo ruling **R-GG** built.  **Consent for that was given when
the rule was stated**, which is R-GH's whole sentence; every act that would
MODIFY a row the owner made by hand -- re-date, re-price, settle, group-match
-- is still a proposal on the review screen (``X-f6a-2``) needing its tick.

**The page says which of the two it is doing**, and that is part of the design
rather than a caveat: it said "This records what your bank said. It changes no
balance." until this step, a sentence that would have become false the first
time a rule fired.

**Why it lives in the accounts package.**  A statement is a fact about ONE
account, the account is how ownership is checked, and the mapping from a bank's
account to a Shekel account is per-account state.  The subject boundary against
its siblings is the same one ``reconcile`` and ``difference`` cut along:
``anchor`` owns the balance ASSERTION's write door, ``reconcile`` owns what is
still OUTSTANDING against one, and this owns what the BANK said, which none of
them has ever had.

**It gates on the account KIND as well as on ownership**
(:func:`~app.routes.accounts._cash_page.load_cash_account_or_404`), because a
loan, a property or a 401(k) has no bank statement to import and its own detail
page 404s -- so without that gate this page renders for them with a back link
that dead-ends, and records bank lines against an account with no cash ledger.
The gate exists because the project has already paid twice for its absence.

Services boundary: this module owns the HTTP-shaped concerns -- ownership, the
upload, form parsing, flashes and redirects -- and delegates every read and
write to :mod:`app.services.statement_import`.
"""

import logging

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.enums import StatementSourceEnum
from app.exceptions import (
    BaselineMissingError,
    NotFoundError,
    ValidationError,
)
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._statement_doors import (
    StatementDoorContext,
    refusal_sentence,
    run_statement_door,
)
from app.routes.accounts._cash_page import load_cash_account_or_404
from app.routes.accounts._statement_receipt import (
    EVIDENCE_COPY,
    NO_CHECKED_BALANCE_LEFT,
    NOT_PLACED_COPY,
    filing_sentence,
    forgotten_merchants_sentence,
    import_flash,
)
from app.routes.accounts._statement_release import release_and_return
from app.schemas.validation import form_payload
from app.schemas.validation.statements import (
    StatementImportDeleteSchema,
    StatementUploadSchema,
)
from app.services.statement_import import (
    StatementImportError,
    StatementLineInTheWay,
    available_sources,
    bank_record,
    delete_import,
    import_history,
    last_import_page,
    recent_lines,
    record_statement,
    recorded_span,
)
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import PayCalendarError
from app.services.statement_match import (
    RECEIPT_LIMIT,
    ReviewScope,
    ImportFiling,
    Tab,
    file_new_swipes,
    import_filed_acts,
)
from app.utils.auth_helpers import require_owner
from app.utils.digit_strings import parse_row_id
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_IMPORT_DELETED,
    EVT_STATEMENT_IMPORTED,
    EVT_STATEMENT_RULES_FILED,
    log_event,
)

_logger = logging.getLogger(__name__)

#: The form field the file arrives in.
_FILE_FIELD = "statement_file"

#: The query argument naming which page of imports the table shows.
_PAGE_ARG = "page"

#: One schema instance each, constructed at import like every sibling's.
_upload_schema = StatementUploadSchema()
_delete_schema = StatementImportDeleteSchema()


def _asked_page() -> int:
    """Return which page of imports this request is about, 1 when it names none.

    **ONE reader for the page and the delete that posts from it**, over
    ``request.args``: the GET carries the page as a query argument and the
    delete form carries it in its ACTION's query string, so a delete comes back
    to the page it was pressed on.  :func:`~.statement_merchants._asked` reads
    its arguments the same way, for the same reason.

    **Read by** :func:`~app.utils.digit_strings.parse_row_id`: a page number
    has a row id's domain exactly, a decimal from 1 spelled as ``url_for``
    spells it, so the one parser of that domain reads it rather than a second
    spelling of the rule.  Whether the page EXISTS is the reader's to say
    (:func:`~app.services.statement_import.import_history`).

    Returns:
        The page number, from 1.

    Raises:
        werkzeug.exceptions.NotFound: When the argument names no page number
            at all (``0``, ``-1``, ``01``, ``two``).  **A 404 rather than a
            rendered apology**, :func:`~.statement_merchants._asked`'s answer
            for the same shape: nothing composes this URL by hand, so a value
            that does not resolve is a tampered or stale request.
    """
    asked = request.args.get(_PAGE_ARG)
    if asked is None:
        return 1
    page = parse_row_id(asked)
    if page is None:
        abort(404)
    return page


@accounts_bp.route("/accounts/<int:account_id>/statements")
@require_owner
def statements(account_id):
    """Render what the bank has said about this account, and the upload form.

    Args:
        account_id: The account whose statements to show.

    Returns:
        The rendered page, or a 404 when the account is not the caller's or is
        a kind that has no bank statement -- the security response rule's
        answer for both "not found" and "not yours" -- or when the page of
        imports asked for is not one of the account's (:func:`_asked_page`),
        stale or tampered alike.
    """
    account = load_cash_account_or_404(account_id)
    page = _asked_page()
    # Read once: what the page says is covered and what each import's balance
    # came to are both read off it.
    record = bank_record(account_id)
    try:
        imports = import_history(current_user.id, account_id, record, page)
    except NotFoundError:
        abort(404)

    return render_template(
        "accounts/statements.html",
        account=account,
        sources=available_sources(account),
        span=recorded_span(account_id, record),
        imports=imports,
        lines=recent_lines(account_id),
        evidence_copy=EVIDENCE_COPY,
        not_placed_copy=NOT_PLACED_COPY,
        # **The receipt ruling R-GH asks for, and it is a READ** (plan step
        # ``bank_import:X-ge``).  What an import filed is stored -- the row,
        # the match naming it, and ``filed_at_import`` saying no press
        # performed it -- so this is here rather than in the flash the import
        # sets: a flash cannot carry an Undo control, it rides in the signed
        # session cookie which this screen's sibling has already measured
        # overflowing, and it is gone on the next page load.  An owner who
        # comes back tomorrow to check what their imports have been doing sees
        # the same list.
        filed_at_import=import_filed_acts(current_user.id, account_id),
        # **The list's NAME, the Reconcile tab's own label** (ruling#5726):
        # one list, one name on both pages, so it is rendered from the tab
        # rather than spelled a second time in the markup -- the reason the
        # bound beside it is.
        filed_label=Tab.FILED_AT_IMPORT.label,
        # The BOUND, stated once (in the service) and rendered rather than
        # spelled a second time in the markup: the card says how many it
        # shows, and a template literal would be a second copy of a number
        # only one of the two could keep true.
        filed_limit=RECEIPT_LIMIT,
    )


@accounts_bp.route(
    "/accounts/<int:account_id>/statements", methods=["POST"],
)
@require_owner
def import_statement(account_id):
    """Record an uploaded statement, and file what standing rules answer for.

    Every refusal the service can raise is a :class:`StatementImportError`
    subclass carrying a sentence written for the person who uploaded the file,
    so this handler has ONE except arm for the domain and renders the message
    rather than inventing one per failure.  The unit of work is the request:
    the service stages and flushes, this commits, and any refusal rolls the
    whole thing back -- which is what makes "nothing was imported", the phrase
    every one of those messages ends with, true rather than reassuring.

    **This door MOVES MONEY since plan step ``bank_import:X-ge``** (ruling
    **R-GH**), and it is the only one in the app that does so without an act
    in the same request.  Recording a statement still moves no figure; what
    moves one is :func:`~app.services.statement_match.file_new_swipes`, which
    turns the NEW swipe lines the owner has already stated a rule for into
    purchases in the destinations those rules name.  Consent was given when the
    rule was stated, every application is receipted with the one-click undo
    ruling **R-GG** built, and every act that would MODIFY a row the owner made
    by hand is still a proposal on the review screen needing its tick.

    **TWO acts, ONE unit of work, in this order.**  The scope is derived AFTER
    the import has staged its lines -- a pass built before them cannot see the
    swipes the rules are for -- and the whole request commits once, so a
    failure outside a designed refusal leaves neither the lines nor the
    purchases.  ``ReviewScope.build``'s own two failures are deliberately not
    caught: they mean the pay calendar cannot be resolved or no scenario can
    price a row, states in which every money surface is already unreachable,
    and recording a statement is IDEMPOTENT -- so the owner repairs the setup
    and imports the same file again at no cost, which is a better trade than a
    silently half-run import.

    **The success events are emitted AFTER the commit**, not by the services: a
    business event asserting "a bank statement was recorded" -- or that money
    was filed under a rule -- must not sit in the log when the transaction that
    would have done it failed.  The filing has its OWN event beside the
    import's, because they are different acts with different consequences.

    **A refusal a recorded line stands behind leads to that line**
    (step#1241, :class:`~app.services.statement_import.StatementLineInTheWay`):
    the page of the lines posted on its day, each with the imports that show
    it and its own Remove, which is the repair the refusal's sentence names.
    Every other outcome comes back to the statements page.

    Args:
        account_id: The account to import into.

    Returns:
        A redirect back to the statements page, with a flash saying what
        happened, or to the page of the recorded line's day for a refusal a
        recorded line stands behind.  The filed lines themselves are on the
        statements page, listed with their undo controls, rather than in the
        flash: a flash cannot carry a form, and it is gone on the next load.
    """
    account = load_cash_account_or_404(account_id)
    target = url_for("accounts.statements", account_id=account_id)

    errors = _upload_schema.validate(request.form)
    if errors:
        flash(refusal_sentence(errors), "warning")
        return redirect(target)
    source = StatementSourceEnum(_upload_schema.load(request.form)["source"])

    upload = request.files.get(_FILE_FIELD)
    if upload is None or not upload.filename:
        flash("Choose a file to import.", "warning")
        return redirect(target)

    # Read the whole upload into memory deliberately: the parser needs the
    # entire file to check it against its own summary and its running-balance
    # chain, so a streaming read would buy nothing.  The BYTE size is bounded
    # by ``MAX_CONTENT_LENGTH`` before this handler runs and the LINE count by
    # the adapter's own ceiling -- both, because a CSV parse expands its input
    # many times over in list overhead.
    payload = upload.read()

    def _file_under_rules(outcome):
        """Return what the import filed with no press, or why it could not.

        What standing rules answer for, and a card's cash back (ruling#5675).

        **Recording what the bank said does not depend on the budget being
        derivable, and this arm is the whole of what makes that true.**
        ``ReviewScope.build`` raises ``PayCalendarError`` when the owner's
        paydays cannot define a calendar -- two on one day is enough -- and
        ``BaselineMissingError`` when no scenario can price a row.  Neither is a
        fact about the statement.  Both have an application-level handler
        (``error_handlers.pay_calendar_underivable`` since plan step
        ``pay_calendar:C4-b-2``, and the baseline recovery page before it), so
        letting either propagate would not 500 -- it would ROLL THE IMPORT
        BACK and answer with a recovery page, on a request whose own GET
        renders perfectly well without a calendar: ``statements()`` builds no
        scope at all.  This door degrades the FILING ahead of those handlers
        because the recording is what the owner asked for and it needs
        neither.  *Until 2026-09-03 this paragraph said no handler existed,
        which was true when written and false since C4-b-2 (finding P82).*

        **It does not contradict ruling R-BW**, which sends a request whose
        ANSWER needs a baseline to the setup-recovery page.  This request's
        answer is *what did the import record*, and that needs none; what is
        undefined is the FILING, and saying so is the honest report of it.

        Args:
            outcome: What :func:`record_statement` just did.

        Returns:
            The :class:`~app.services.statement_match.ImportFiling`.
        """
        try:
            scope = ReviewScope.build(
                BalanceContext.build(current_user.id), account.id,
            )
        except (PayCalendarError, BaselineMissingError):
            _logger.warning(
                "user_id=%d imported into account %d and nothing could be "
                "filed at import: the pass could not be derived",
                current_user.id, account_id, exc_info=True,
            )
            # **"Filing", not "a rule"** (step#1038): a card's cash back is
            # filed with no rule, into the same budget, so the reason is true
            # of a card holding none.
            return ImportFiling.could_not_run(
                "your pay calendar or your baseline scenario could not be "
                "worked out, and filing a line needs a budget the app can "
                "derive. Your bank's lines are recorded either way -- fix "
                "that and import the same file again, which is safe"
            )
        return file_new_swipes(scope, outcome.import_id)

    def _record_and_file():
        """Record the file, then file what standing rules answer for.

        Both acts, in the ONE unit of work the caller commits.  The scope is
        built HERE rather than by the service beneath it -- only a route builds
        a read pass -- and it is built after :func:`record_statement` has
        staged its lines, because those lines are what the rules are for.

        Returns:
            ``(ImportOutcome, ImportFiling)``.
        """
        outcome = record_statement(
            account_id=account.id,
            user_id=current_user.id,
            source=source,
            file_name=upload.filename,
            payload=payload,
        )
        return outcome, _file_under_rules(outcome)

    def _report(result):
        """Log both business events and return the flash, AFTER the commit.

        An event asserting "a bank statement was recorded" -- or that money was
        filed under a standing rule -- must not sit in the log when the
        transaction that would have done it failed, which is why both are here
        rather than in the services.

        Args:
            result: ``(ImportOutcome, ImportFiling)`` from
                :func:`_record_and_file`.

        Returns:
            ``(message, category)``.
        """
        outcome, filing = result
        log_event(
            _logger, logging.INFO, EVT_STATEMENT_IMPORTED, BUSINESS,
            "Recorded a bank statement.",
            account_id=account.id, source=source.value,
            import_id=outcome.import_id,
            line_count=outcome.line_count,
            recorded_count=outcome.recorded_count,
            declared_start=outcome.declared_start.isoformat(),
            declared_end=outcome.declared_end.isoformat(),
            anchors_released=outcome.anchors_released,
        )
        # **Only when it did something**, which is what keeps the log honest
        # about the act rather than about the door: a re-import of an
        # overlapping span records no fresh line, so no rule can fire on it,
        # and an event saying a pass filed nothing on every such import would
        # be the noise that makes the ones that DID file unfindable.
        if not filing.says_nothing:
            # **The cash back named apart** (step#1038): ``filed_count`` and
            # ``filed_total`` are everything the pass filed, and the
            # redemptions among them are no rule's (ruling#5675), so the
            # event says how many and how much were the card's cash back.
            log_event(
                _logger, logging.INFO, EVT_STATEMENT_RULES_FILED, BUSINESS,
                "An import filed new lines with no press: under standing "
                "rules, and as a card's cash back.",
                user_id=current_user.id,
                account_id=account.id,
                import_id=outcome.import_id,
                filed_count=filing.filed_count,
                filed_total=str(filing.filed_total),
                redeemed_count=filing.outcome.redeemed_count,
                redeemed_total=str(filing.redeemed_total),
                envelopes_created=filing.outcome.envelopes_created,
                refused_count=filing.outcome.refused_count,
                withheld_count=len(filing.withheld),
            )
        message, category = import_flash(outcome)
        return f"{message}{filing_sentence(filing)}", category

    def _lands(refusal: "StatementImportError | None") -> str:
        """Return the page that answers the import, by how it finished.

        Args:
            refusal: What the import door refused the file with, or ``None``
                once the file is recorded.

        Returns:
            The page of bank lines posted on the recorded line's day, for a
            refusal a recorded line stands behind; the statements page for
            every other outcome.
        """
        if isinstance(refusal, StatementLineInTheWay):
            return url_for(
                "accounts.statement_lines", account_id=account_id,
                day=refusal.posted_on.isoformat(),
            )
        return target

    return run_statement_door(
        StatementDoorContext(
            logger=_logger,
            refusal=StatementImportError,
            log_message=(
                "user_id=%d failed to import a statement for account %d"
            ),
            log_args=(current_user.id, account_id),
            flash_message=(
                "Something went wrong saving this statement.  Nothing was "
                "imported, and nothing was filed."
            ),
            target=target,
            lands=_lands,
        ),
        _record_and_file,
        _report,
    )


def _removal_flash(account_id: int, removal) -> tuple:
    """Log the business event and return the flash, AFTER the commit.

    **It reports what was actually removed rather than "done".**  A destructive
    act whose report is a single word leaves the owner unable to tell a no-op
    from a much larger removal than they meant -- and this one can reach past
    the import itself, releasing matches and clearing the source-account
    pairing.  Every figure here was counted as the act ran, because afterwards
    the rows are gone.

    **Every figure the receipt carries is rendered, and each clause renders
    only when its figure is non-zero.**  Two of them were not, until plan step
    ``bank_import:X-gi-4`` (finding **N-470**): ``anchors_released`` and
    ``merchants_forgotten`` were computed, typed and tested at the service
    tier and read by nothing here -- the first with a docstring saying it was
    "reported rather than silent".  A receipt field with no surface is a
    promise the receipt does not keep, so both are in the flash and in the
    event's own kwargs now, and each has a route case for the sentence being
    PRESENT and a paired one for it being ABSENT, because a presence-only
    assertion passes against a receipt that always prints it.

    **The event is emitted HERE rather than in the service**, because a
    business event asserting that an import was destroyed must not sit in the
    log when the transaction that would have destroyed it failed.  This is the
    ``_report`` shape ``import_statement`` uses, on the door where a false
    entry costs most.

    Args:
        account_id: The account the import belonged to.
        removal: The :class:`~app.services.statement_import.ImportRemoval`.

    Returns:
        ``(message, category)``.
    """
    log_event(
        _logger, logging.INFO, EVT_STATEMENT_IMPORT_DELETED, BUSINESS,
        "A recorded statement import was deleted.",
        user_id=current_user.id, account_id=account_id,
        import_id=removal.import_id, file_name=removal.file_name,
        declared_start=removal.declared_start.isoformat(),
        declared_end=removal.declared_end.isoformat(),
        lines_removed=removal.lines_removed,
        matches_released=removal.matches_released,
        rows_removed=removal.rows_removed,
        cash_removed=str(removal.cash_removed),
        anchors_released=removal.anchors_released,
        identity_forgotten=removal.identity_forgotten,
        merchants_forgotten=removal.merchants_forgotten,
        skips_forgotten=removal.skips_forgotten,
    )
    released = (
        f"  {removal.matches_released} accepted match(es) were undone, so "
        f"their rows can be matched again -- the days those matches corrected "
        f"are unchanged."
        if removal.matches_released else ""
    )
    # **The one sentence on this receipt that reports MONEY** (plan step
    # ``bank_import:X-f6f``, ruling **R-GG**): a row the review created from
    # one of these lines goes with the line, so this act is no longer
    # balance-neutral and a report that said only "N matches undone" would
    # hide it.
    removed_rows = (
        f"  {removal.rows_removed} row(s) created from those "
        f"lines were removed with them, worth {removal.cash_removed:+,.2f}."
        if removal.rows_removed else ""
    )
    # **The owner's own ANSWERS, which the cascade takes silently** (plan step
    # ``bank_import:X-gj-4a``).  A skip claims nothing but its line, so it goes
    # with the line rather than refusing the delete -- and what that costs is
    # questions the owner has already answered being asked again the next time
    # the same file is imported.  Said here because a figure computed and never
    # rendered is a promise the receipt does not keep.
    unskipped = (
        f"  {removal.skips_forgotten} line(s) you had skipped went with them, "
        f"so re-importing this span will ask about those again."
        if removal.skips_forgotten else ""
    )
    # **A checked balance that rested on these lines no longer stands**
    # (:func:`~app.services.statement_import._anchor.release_anchors_from`).
    # A stated balance is placed on a day by the lines on the days that were
    # imported when it was worked out, so another import whose placement was
    # worked out over a day just emptied of a line has lost its evidence, and
    # the imports table now shows it "not placed".
    # An account that had a checked bank balance and now has none is a change
    # the owner should see stated here, not discover later.
    unplaced = (
        f"  {removal.anchors_released} other import(s) had placed a stated "
        f"balance on these lines, so those placements were released and "
        f"{NO_CHECKED_BALANCE_LEFT}"
        if removal.anchors_released else ""
    )
    forgotten_merchants = forgotten_merchants_sentence(
        removal.merchants_forgotten,
    )
    forgotten = (
        "  This was the last import for this account from that source, so the "
        "app no longer records which bank account it is; the next import will "
        "learn that again."
        if removal.identity_forgotten else ""
    )
    return (
        f"Deleted the import of '{removal.file_name}' covering "
        f"{removal.declared_start} to {removal.declared_end}, and the "
        f"{removal.lines_removed} bank line(s) it had recorded."
        f"{released}{removed_rows}{unskipped}{unplaced}{forgotten_merchants}"
        f"{forgotten}",
        "info",
    )


@accounts_bp.route(
    "/accounts/<int:account_id>/statements/delete", methods=["POST"],
)
@require_owner
def delete_statement_import(account_id):
    """Undo one recorded import, so a refusal stops being terminal.

    **The repair door finding N-302 says a refusal owes** (plan step
    ``bank_import:X-f6a-4``).  A restated line, or a first import that named
    the wrong Shekel account, used to end this account's ability to import at
    all: nothing in ``app/`` deleted an import, a line or a recorded pairing,
    and the refusal's own message promised a human repair the app could not
    perform.

    **It MOVES MONEY where the review CREATED a row from these lines** (ruling
    **R-GG**): a purchase a bank line became, a recorded difference, or a budget
    line minted to hold one goes with the line, and :func:`_removal_flash`
    reports the count and the figure.  *It said "It moves NO money" until plan
    step ``bank_import:X-gr`` (finding **BI-487**), a sentence true under
    ruling **R-GB** and false since R-GG amended it.*  What else it destroys
    is what the BANK said; what the owner had put down shows again, and a row
    only the match marked Paid stays Paid on that day, as ``release_match``
    says of one match.

    **It is a plain POST-redirect-GET**, like ``release_filed_match`` and
    unlike the review screen's batch: it names ONE act and either does it or
    refuses it, so a flash carries the whole answer.

    **It comes back to the page of imports it was pressed on, or to the last
    page when that one is gone** (step#1241): deleting the only import on the
    last page takes that page with it, and the page reader 404s a page that is
    not there.  So where it lands is worked out by one rule, ``landing()``,
    once the act has finished, whether it deleted or was refused
    (:attr:`~._statement_doors.StatementDoorContext.lands`): a refusal rolls
    back, so the rule gives what it gave before the act, unless another tab
    changed the imports meanwhile and then the page there is now.  A form the
    schema refuses never reaches the act and lands where the rule gave before
    it; a database error is meant to land there too, and answers 500 until
    step#5329.  A page that is already gone when the form is posted
    -- another tab deleted its last import first -- is not a reason to refuse
    this delete, so it lands on the last page too rather than 404ing.

    Args:
        account_id: The account whose import to delete.

    Returns:
        A redirect back to the statements page, with a flash saying exactly
        what was removed.
    """
    account = load_cash_account_or_404(account_id)
    asked = _asked_page()

    def landing() -> str:
        """Return the page asked for, or the last page when it is gone.

        Returns:
            The URL of that page of the statements screen.
        """
        return url_for(
            "accounts.statements", account_id=account_id,
            page=min(asked, last_import_page(account_id)),
        )

    target = landing()

    payload = form_payload(request.form, _delete_schema)
    errors = _delete_schema.validate(payload)
    if errors:
        flash(refusal_sentence(errors), "warning")
        return redirect(target)

    import_id = _delete_schema.load(payload)["import_id"]
    return run_statement_door(
        StatementDoorContext(
            logger=_logger,
            refusal=ValidationError,
            log_message="user_id=%d failed to delete an import on account %d",
            log_args=(current_user.id, account_id),
            flash_message=(
                "Something went wrong deleting that import.  Nothing was "
                "changed."
            ),
            target=target,
            # The deletion and its refusal alike: a refusal rolled back, so
            # asking again gives *target* unless another tab moved the imports.
            lands=lambda _refusal: landing(),
        ),
        lambda: delete_import(import_id, current_user.id, account.id),
        lambda removal: _removal_flash(account.id, removal),
    )


@accounts_bp.route(
    "/accounts/<int:account_id>/statements/release", methods=["POST"],
)
@require_owner
def release_filed_match(account_id):
    """Undo one match from this page's receipt, and come back to it.

    Plan step ``bank_import:X-gf-2``.  The receipt above lists what an
    import filed with no press (ruling **R-GH**; a card's cash back too,
    ruling#5675), each act carrying the same undo
    the register offers -- and the owner reading a receipt of twenty acts
    belongs on the receipt afterwards.  It posted to the review screen's own
    release door until this step, which redirected there: a different page,
    mid-receipt, and after the split a page that lists no accepted match at
    all.

    The act, its refusals and its wording are
    :func:`~._statement_release.release_and_return`'s; what this route owns is
    the ownership proof and the page to return to.

    Args:
        account_id: The account whose import receipt this is.

    Returns:
        A redirect back to the bank statements page.
    """
    account = load_cash_account_or_404(account_id)
    return release_and_return(account, "accounts.statements")
