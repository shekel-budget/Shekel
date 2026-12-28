"""The boundary between an account's OPENING and its RECORDS, both directions.

**An account's opening equity is the balance at the CLOSE of its ``opened_on``**
(ruling **balance:R-HG**), exactly the rule
:attr:`~app.services.typed_balances.CashAnchorFact.observed_on` states for a balance assertion
(ruling R-DH (a)).  One boundary follows from that, and it can be crossed from
either side:

* a MOVEMENT may not be dated on or before the day its account's books open --
  :func:`reject_movement_before_books_open`, the sentence a settle-day box gets;
* a BANK LINE the books cannot hold may not be turned into one, or be named by
  a match that settles one -- :func:`reject_line_before_books_open`, the
  sentence the three import doors get (plan step **X-f3c-2b-2b**, finding
  **N-383**).  It is the movement rule reached from the EVIDENCE rather than
  from the row, and it is not implied by the movement rule: a match settles
  every member on the LATEST of its bank days, so a group holding one
  pre-opening line and one later line clears the movement check entirely.
  Measured on a production clone 2026-08-31 -- lines of 2026-03-26 and
  2026-08-17 matched to one `$80.00` envelope, accepted, and the `$15.96`
  already inside Checking's `$689.16` opening booked a second time;
* an OPENING may not be restated onto or past a day the account already records
  money moving -- :func:`reject_books_open_on_or_after_movements`, the sentence
  the restatement door gets (plan step **X-f3c-2b-2a**);
* an OPENING may not be restated onto or past a day the account has MATCHED a
  bank line on -- :func:`reject_books_open_on_or_after_matched_lines`, the
  same defect one door over.  A matched line can post well before the row
  explaining it settles, so the movement bound above calls the whole window
  between them legal;
* an OPENING may not be restated past a day the owner has ASSERTED a balance
  for -- :func:`reject_books_open_after_an_assertion`.  The one none of the
  others saw: an account with no settled movement is
  unbounded by the rule above, which is every investment, retirement and
  property account in production.  Reproduced on the developer's own Roth IRA,
  it fabricated ``$22,809.02`` of investment return and discarded the opening
  the owner had just stated;
* a LOAN may not be set up as starting on or after a day its account already
  records money moving or has matched a bank line on --
  :func:`reject_loan_start_on_or_after_records`, the sentence the loan setup
  door gets (card step#2436, **ruling#3954** and **ruling#4040**).  The
  terms move the account's books start to the loan's origination, so that
  money would be inside the loan's original amount.

**They are six questions about one COMPARISON, and the comparison is stated
once** -- :func:`~app.utils.books_boundary.books_hold`, which every refusal
here asks and nothing here re-spells.  It is defined in that pure leaf since
plan step ``pay_calendar:C18-a`` (ruling **R-PC85**), because the recurrence
walk asks it too and may not import this package; it is imported here and
re-exported through ``cash_ledger`` under its old name.  Each bound reads a
different table to answer it, so the QUERIES cannot be collapsed; the test
that decides them can, and leaving it open-coded six times
is how the ``<`` / ``<=`` distinction ruling **R-HG** turns on comes to differ
between two of them.  That is why they are read together: "two statements of
one rule that differ silently is the failure this arc names as its own root
cause" (:mod:`app.opening_infrastructure`).  The movement half lived in
the package's events module beside the opening RECORD it reads while it was the only half;
with a second half it belongs beside its twin instead, and that module goes
back to being what its own docstring says it is -- the loaders that build the
event stream.

**The DATABASE is the structural half, and none of these is.**
:mod:`app.opening_infrastructure` installs deferrable constraint triggers over
``budget.transaction_entries``,
``budget.statement_match_members``, ``budget.bank_statement_lines`` and
``budget.account_openings``, AND, for its loan-origination arm, over the three
writes that decide whether an account is a configured loan
(``budget.loan_params``, ``budget.accounts.account_type_id`` and
``ref.account_types.has_amortization``), so the state is unstorable by any
single transaction from any client -- a bulk ``UPDATE``, a raw statement, a psql
session, a writer nobody enumerated.  These functions exist so an ordinary
date box gets a sentence instead of a database driver's exception at COMMIT: the
same pairing ``ck_transaction_entries_positive_amount`` has with
``entry_service``'s refusal of a purchase worth nothing (ruling
``bank_import:R-II``).

**Which is why the two ROW SETS below are imported rather than re-spelled.**
Each opening-side predicate has to refuse exactly what its trigger refuses, or a
submission passes here and aborts at COMMIT with a message no surface can
render.  Interpolating the one SQL statement each side reads
(:data:`app.opening_infrastructure.RECORDED_DAYS_SQL` and its matched-line twin) is what
makes "the service refuses what the database refuses" true by construction
rather than by two authors agreeing.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain
values out; no Flask symbol, no writes, no clock read.  The six REFUSALS
raise :class:`~app.exceptions.ValidationError` and do nothing else; the three
day readers and the one predicate beside them return a value and raise nothing.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import exists, func, text

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.account_opening import AccountOpening
from app.services.account_projection import is_revolving
from app.services.liability_sign import worded_balance
from app.services.money_moved import first_day_worked_out_on
from app.utils.balance_predicates import owner_declared_clause
# The ONE comparison every refusal below asks, and re-exported through
# ``cash_ledger`` under its old name; it lives in a pure leaf since plan step
# ``pay_calendar:C18-a`` because the recurrence walk asks it too.
from app.utils.books_boundary import books_hold, first_movement_day
from app.utils.money import money_text
from app.opening_infrastructure import (
    MATCHED_LINE_DAYS_SQL, RECORDED_DAYS_SQL,
)

from ._books_start import BooksStart, BooksStartKind, required_books_start


def reject_movement_before_books_open(
    account_id: int, day: date, *, about: str = "",
) -> None:
    """Refuse a cash movement dated on or before the day *account_id*'s books start.

    The MOVEMENT side of the boundary (plan step X-f3c-2b, finding **N-378**).
    An account's opening equity is what it held at the CLOSE of
    :attr:`~app.services.typed_balances.CashOpeningFact.opened_on`, so a movement dated on or
    before that day is ALREADY INSIDE the figure, and recording it counts the
    money twice.

    **The day is the books START, which for a configured loan is its
    origination** (card step#2436, **ruling#3954**;
    :func:`~app.services.cash_ledger.required_books_start`).  A loan's full amount is what
    it owed at the close of the day it started (**ruling#4040**), so a
    payment dated by then is refused, with a sentence naming the loan's start
    and amount, and a payment after it is accepted whatever the loan's
    opening RECORD says.  The record's day is one no loan door writes or
    corrects: the Van Loan's, 2026-04-22, refused its own April payment on
    the bank's day until this read the loan's terms instead.  The database
    tier judges a loan by the same day (``budget.account_books_opened_on``),
    so what passes here passes at COMMIT.  A loan not yet set up starts on
    its opening record, and its refusal sends the owner to the loan's setup
    (task#4207, :func:`_movement_refusal`).

    **What the double count costs, and why the balance healing is not a
    defence.**  The fold seeds at the opening equity and
    :func:`~._walk.dated_deltas` emits every source at its own day, so between
    the movement's day and the next assertion the running total carries it a
    second time.  On an account a typed balance only checks (ruling#5020)
    nothing ever heals it.  On the others the next assertion RESETS to what the
    owner declared, so the rendered balance heals -- but the correction that
    heals it is booked to the general ledger, and on a MODELLED account (ruling
    **R-FO**) its counter leg is ``unrealized_change``, not ``anchor_equity``.
    A transfer therefore becomes market performance that never unwinds.  Measured on a fixture: a
    Roth declared ``$1,000.00`` with a ``$1,000.00`` pre-opening transfer
    reports ``$850.00`` of unrealized change against a real ``$150.00``.

    It is asked by the writer of money that moved, before it writes
    (``money_writer``: a new record, a day stated, a move to another account), of the
    account the money is on.  A door may ask first, to refuse in its own words.

    **The CALLER owns the ownership scoping, and the message is why that
    matters.**  The refusal names the account and its opening equity so a date
    box can render it verbatim, and this function applies no ``user_id`` filter
    of its own.  Every caller today reaches it behind an ownership check -- the
    routes resolve the row by owner before any settle door is entered -- so
    the figure only ever reaches the owner.  A future caller that took an
    account id straight from a request would turn this message into a balance
    oracle.

    Args:
        account_id: The account the movement belongs to.  Assumed already
            scoped to the acting user by the caller.
        day: The civil day the movement's cash moved.
        about: Which money it is, a sentence said last, where the refusal may be read
            beside others: a transfer's side names the payment (``money_writer``).
            Empty where the door has nothing to add.

    Raises:
        ValidationError: When *day* is on or before the day the account's
            books start.  A 400 rather than a programming error: the day
            arrives from a date box, and the message says all there is to do
            (:func:`_movement_refusal`), so a surface renders it verbatim.
        RuntimeError: When the account is no configured loan and carries no
            opening record, propagated from
            :func:`~app.services.cash_ledger.required_books_start` -- a broken invariant,
            and deliberately not softened here into "then anything is allowed".
    """
    # **Under ``no_autoflush``, and that is a defect plan step X-f3c-2b's own
    # suite caught rather than a precaution.**  This is the only READ on a
    # write path, and SQLAlchemy autoflushes pending mutations before a query:
    # the caller has already assigned part of the row it is midway through
    # writing -- ``apply_status_change`` sets ``status_id`` before it reaches
    # ``money_writer`` -- so the flush lands a
    # half-written row against constraints that describe the finished one.
    # Measured (while the row still carried its figure columns, through plan
    # step ``balance:X-bi-4b-1``): a row already carrying a settle day and no
    # settlement record -- the legacy shape the since-deleted
    # ``ck_transactions_settle_day_needs_a_record`` existed to let an owner
    # repair -- failed with a raw ``CheckViolation`` raised "as a result of
    # Query-invoked autoflush".  The half-written row is the point, whatever
    # constraint it meets.  Suppressing the flush
    # cannot hide a pending opening from this read, and the reason is stated
    # precisely because the whole paragraph is about autoflush: the ONE writer
    # (``opening_service.stage_account_opening``) only ever stages, and BOTH
    # of its entrances emit the row before anything else reads: a
    # restatement's opening INSERT is sent by ``apply_opening_restatement``'s
    # own flush, the door's next act (its commit until finding#4882, and the
    # posting reconcile's first query, statement 10 after the INSERT's 9,
    # measured 2026-09-29, until task#3076 deleted that re-sync), and an
    # origination's is statement 4 of ``create_account``, sent through the
    # autoflush of ``stage_anchor_true_up``'s first read,
    # ``cash_ledger.governing_anchor``, at 5 (measured 2026-09-29, statement
    # by statement).  *That read sends it since plan
    # step ``balance:X-bn`` deleted ``stage_anchor_true_up``'s advisory-lock
    # statement, which sent it before (measured 2026-08-31 at statement 6).*
    # Neither leaves an unflushed opening for a settle in the same transaction
    # to race, and the migration writes through ``op.execute`` outside the ORM
    # entirely.  The loan half of the read (the account, its type and its
    # terms) is under the same suppression, and the same argument covers it:
    # the one writer of a loan's terms, the setup door
    # (``routes/loan/params.create_params``), flushes the row as it adds it,
    # so no pending terms row can hide from this read.  The refusal's own reads,
    # the account and its type, are inside it for the first reason.
    with db.session.no_autoflush:
        start = required_books_start(account_id)
        if books_hold(start.opened_on, day):
            return
        refusal = _movement_refusal(db.session.get(Account, account_id), start, day)
    raise ValidationError(f"{refusal}  {about}" if about else refusal)


def _books_open(account: Account, start: BooksStart) -> str:
    """Return whose books open, when, and with what: the fact both refusals here rest on.

    "Visa's books open on 2026-01-20 with $250.00 owed".  The account is named because
    the act is often on another's page: Credit in Checking's grid dates money on the
    card (finding#5448), and a transfer moves money in two, so a tick on one account's
    list can be refused by the other's opening (finding#3050).  The figure is as the
    account's own page states it (:func:`~app.services.liability_sign.worded_balance`).
    """
    opening = worded_balance(account.account_type, start.figure).text
    return f"{account.name}'s books open on {start.opened_on.isoformat()} with {opening}"


def _movement_refusal(account: Account, start: BooksStart, day: date) -> str:
    """Return the sentences refusing money moved on *day*, before *start* holds it.

    **What to do is said whole here, so no door adds to it** (step#4602).  Two of the
    three doors that put money on a card each said the last sentence below, and one-click
    Paid did not.

    Three refusals because the three starts (:class:`BooksStartKind`) have
    three remedies, and each sentence names the one door that can act on it.
    An opening record of an account that is no loan can be restated to an
    earlier day, or the money dated after it: a payment's date is often what is
    wrong (finding#3050).  A loan's start is part of its terms, so the owner is asked
    to date the money after it instead.  A loan not yet set up starts on an
    opening record the restatement door refuses to move (task#4207), so
    the owner is sent to the loan's setup: its terms move the books start to the
    day the loan began (**ruling#3954**), and the setup door refuses an
    origination on or after money already recorded
    (:func:`reject_loan_start_on_or_after_records`).  That sentence names no
    figure, because no page shows a loan's opening record: the opening card
    is not built for an amortizing account (``routes/accounts/opening.py``),
    and the balance history that lists an opening is on the cash detail
    page, which refuses one (``account_resolver.holds_anchored_cash``).

    **A card's adds what to do about a pending charge.** The card company leaves one out
    of the balance it shows, so the opening typed may not hold a charge made by then
    (ruling#5060 and ruling#5061), and only the owner knows. Dated the day after, it
    counts on top until it is ticked. So a card is told to date it later only on that
    "if": a charge the balance holds, dated later, would count twice. "Date it" and no
    box's name, because the doors take the day from different ones: Credit's "Money
    moved on", a purchase's "Posted", and the bill's due date for a one-click Paid.
    "Once that day has come", because on the opening day itself the day after is still
    ahead, and money cannot have moved on it yet (ruling **R-EJ**).

    Args:
        account: The account whose books they are.
        start: Where the account's books start, which does not hold *day*.
        day: The refused day.

    Returns:
        The refusal, naming the account and both days, and the figure the start
        holds for an opening the owner can restate and for a loan's terms.
    """
    if start.kind is BooksStartKind.LOAN_TERMS:
        return (
            f"Money cannot have moved on {day.isoformat()}: {account.name} started "
            f"on {start.opened_on.isoformat()} owing {money_text(start.figure)}, and "
            "that is what it owed at the end of its first day -- so anything "
            "that moved by then is already inside it.  Date it after "
            f"{start.opened_on.isoformat()}."
        )
    if start.kind is BooksStartKind.LOAN_NOT_SET_UP:
        return (
            f"Money cannot have moved on {day.isoformat()}: {account.name} is not "
            f"set up yet, so its books open on {start.opened_on.isoformat()}, "
            "and the balance they open with is the closing balance for that "
            "day -- so anything that moved by then is already inside it.  Set "
            "up the loan on its own page, entering the day it started as its "
            "origination date: its books then start on that day."
        )
    refusal = (
        f"Money cannot have moved on {day.isoformat()}: {_books_open(account, start)}, "
        "and that figure is the closing balance for its own day -- so anything "
        "that moved by then is already inside it."
    )
    if not is_revolving(account):
        return (
            f"{refusal}  Date it after {start.opened_on.isoformat()}, or restate that "
            "opening to an earlier day if the records really do start before it."
        )
    return (
        f"{refusal}  Restate that opening to an earlier day if the records really do "
        "start before it.  If that balance left this out, date it "
        f"{first_movement_day(start.opened_on).isoformat()} or later, once that "
        "day has come."
    )


def reject_line_before_books_open(
    account_id: int, start: BooksStart, posted_on: date, subject: str,
) -> None:
    """Refuse an act over a bank line the account's books cannot hold.

    The EVIDENCE side of the boundary (plan step **X-f3c-2b-2b**, finding
    **N-383**).  A bank line is the bank's record of money moving on the day
    it POSTED, so a line posted on or before the day the books start is
    already inside what they start with -- and an act that turns it into a
    purchase, into an income row, or into the evidence for settling one,
    records that money a second time.

    **The day is the books START** (card step#2436, **ruling#3954**;
    :func:`~app.services.cash_ledger.required_books_start`), the one
    :func:`reject_movement_before_books_open` judges a movement by, so a
    configured loan's line is judged by its origination and its opening
    record bounds nothing.  **The sentence is a cash account's, and only a
    cash account's is read**: every door that builds the pass this start
    comes from gates on a cash-detail account (``load_cash_account_or_404``),
    so no owner reaches this for a loan, and the sentence names the start's
    day and figure with no loan wording of its own.

    **It is NOT implied by** :func:`reject_movement_before_books_open`, and
    that gap is the reason this exists rather than a second guard on the same
    fact.  A match settles every member row on the LATEST of its bank days
    (:class:`~app.services.statement_match.MatchDays`), so a group holding one
    pre-opening line and one later line settles AFTER the books open and
    passes the movement check untouched.  Measured on a restored production
    clone 2026-08-31: Checking's books open 2026-03-26 holding ``$689.16``,
    and lines of 2026-03-26 (``-$15.96``) and 2026-08-17 (``-$64.04``) matched
    to one ``$80.00`` envelope were ACCEPTED, settling it on 2026-08-17 --
    ``$15.96`` inside the opening equity and inside a settled row at once.
    The single-line case refuses today only because ``max`` over one line is
    that line's own day, which is an accident of the derivation rather than a
    rule anything states.

    **The START is passed in rather than loaded**, which is the opposite of
    its twin above and is the review pass's own rule: a pass over one account
    holds what it cannot change (:class:`~app.services.statement_match
    .ReviewScope`), and re-loading the start here would be the redundant
    producer call that package treats as a DRY violation rather than a cost.
    **What the pass's field buys is SHARING and not a saved read** -- the
    same correction ``ReviewScope.books_start`` records against its own first
    draft, which claimed 378 reads that no design would have made.  What it
    makes true is that the SCREEN and the DOOR are provably one answer: both
    read the start the pass resolved.

    **It does not say what to do if the opening left a charge out**, as a
    movement's refusal does on a card (:func:`_movement_refusal`): a line the
    card company has posted is in the balance it shows.

    Args:
        account_id: The account the line is on, which the refusal names.
        start: Where the account's books start
            (:class:`~._books_start.BooksStart`).  The caller proved ownership
            when it built the pass this came from; nothing is re-scoped here.
        posted_on: The day the bank posted the line.  **The posting day and
            never the transaction day**: a swipe MADE before the books opened
            and TAKEN after is money that left the account after the opening,
            so it is recordable, and its purchase's ``purchased_on`` is a
            budget clock rather than a movement.
        subject: What is being recorded, named as the owner would name it --
            "this purchase", "this deposit", "this match".  Taken rather than
            composed here, for the reason
            :meth:`~app.services.statement_match.ReviewScope.period_holding`
            takes one: a refusal an owner reads has to name the act they
            performed.

    Raises:
        ValidationError: When the line posted on or before the books started.
            A 400 rather than a programming error: it is reachable by an
            ordinary owner working from a page rendered before the books were
            restated forward.
    """
    if books_hold(start.opened_on, posted_on):
        return
    account = db.session.get(Account, account_id)
    raise ValidationError(
        f"Your bank posted this line on {posted_on.isoformat()}, and "
        f"{_books_open(account, start)} -- an opening equity is the closing "
        "balance for its own day, so that money is already inside it.  "
        f"Recording {subject} would count it twice.  Restate {account.name}'s "
        "opening to an earlier day if your records really do start before "
        "it.  Nothing was changed."
    )


def earliest_stated_movement_day(account_id: int) -> date | None:
    """Return the first day somebody said cash moved on *account_id*, or ``None``.

    ``MIN(settled_on)`` over every payment
    and purchase, the SAME row set the database constraint counts -- one SQL statement
    (:data:`app.opening_infrastructure.RECORDED_DAYS_SQL`), interpolated
    here and into ``budget.assert_account_books_hold_its_movements`` rather
    than written twice.  That is what makes
    :func:`reject_books_open_on_or_after_movements` refuse all that the
    trigger refuses, instead of two authors agreeing to keep two queries in
    step.

    **A day the app worked out for a transfer's side is not among them** (step#7251): typing
    the opening again asks whether the new balance had that money
    (``transfer_service.ask_again_of_the_opening``).  A loan is asked nothing, so its start is
    bounded by those days too (:func:`earliest_recorded_movement_day`).

    **It asks nothing of the parent's state, and neither does the balance
    fold** (step#6230, ``money_moved.moved_on``): a movement under a
    Cancelled plan bounds the books because the balance counts
    it.  The set is wider than one fold's in one way: it asks no SCENARIO,
    since the books open once for them all.  The day a row was closed with no payment
    bounds nothing, since no money moved (step#6236).

    **Raw SQL for the stored days, deliberately, and not the one reader
    of money that moved** (:mod:`app.services.money_moved`).  The point is to ask the
    constraint's own question, and the constraint's
    question exists as a SQL string; rebuilding it out of
    :class:`~app.models.transaction_entry.TransactionEntry` would be a second
    spelling that no gate could grade against the first -- ``duplicate-code``
    does not see SQL inside a string literal.

    Args:
        account_id: The account whose movements to bound.

    Returns:
        The earliest such day, or ``None`` when the account records none.
    """
    return db.session.execute(
        text(
            f"SELECT MIN(settled_on) FROM ({RECORDED_DAYS_SQL}) "
            "AS movements WHERE account_id = :account_id"
        ),
        {"account_id": account_id},
    ).scalar()


def earliest_recorded_movement_day(account_id: int) -> date | None:
    """Return the first day cash moved on *account_id*, said or worked out, or ``None``.

    The earlier of :func:`earliest_stated_movement_day` and the first day worked out for a
    transfer's side nobody gave one (``money_moved.first_day_worked_out_on``), which no column
    holds and so no constraint can judge (step#7250).

    Args:
        account_id: The account whose movements to bound.

    Returns:
        The earliest day money moved on the account, or ``None`` when it records none.
    """
    days = (earliest_stated_movement_day(account_id), first_day_worked_out_on(account_id))
    return min((day for day in days if day is not None), default=None)


def reject_books_open_on_or_after_movements(
    account_id: int, day: date,
) -> None:
    """Refuse opening *account_id*'s books on or after a movement somebody gave a day.

    The OPENING side of the boundary (plan step **X-f3c-2b-2a**), and the exact
    mirror of :func:`reject_movement_before_books_open`: the movement door is
    handed a day and asks where the books open, this door is handed a day and
    asks when the records start.  Both refuse the same state; which one an
    owner meets is decided by which act they are performing.

    **It is asked under ``no_autoflush`` for the reason its twin is**, and the
    reason is sharper here: the restatement door calls this BEFORE it stages
    the new ``budget.account_openings`` row, so an autoflush at this query
    could only ever emit some other pending mutation of the caller's -- never
    the opening being judged, which does not exist yet.  Letting a half-written
    unrelated row flush against the constraints that describe the finished one
    is the defect measured one door over, and suppressing it costs nothing:
    this function reads only the two movement tables, and no writer of those
    reaches a restatement.

    Args:
        account_id: The account whose books are being opened or restated.
            Assumed already scoped to the acting user by the caller, exactly as
            :func:`reject_movement_before_books_open` assumes it -- the message
            names the account's own earliest recorded day, which is a fact
            about the owner's records.
        day: The candidate ``opened_on``.

    Raises:
        ValidationError: When the account already records money moving on or
            before *day*.  A 400 rather than a programming error: the day
            arrives from a date box, and the message names both the offending
            value and the bound it broke so a surface can render it verbatim.
    """
    with db.session.no_autoflush:
        earliest = earliest_stated_movement_day(account_id)
    # **The SAME predicate, asked from the other side.**  The movement door is
    # handed a day and asks where the books open; this door is handed the
    # books' day and asks whether they would hold the earliest movement the
    # account records.  Spelling it as ``day < earliest`` was the same test
    # written a second way, which is the drift :func:`books_hold` exists to
    # remove.
    if earliest is None or books_hold(day, earliest):
        return
    raise ValidationError(
        f"These books cannot open on {day.isoformat()}: this account already "
        f"records money moving on {earliest.isoformat()}, and an opening "
        "equity is the closing balance for its own day -- so that movement "
        "would be counted twice.  Open the books on a day before it, or "
        "re-date the movement first."
    )


def earliest_matched_line_day(account_id: int) -> "date | None":
    """Return the first day *account_id* has MATCHED a bank line on, or ``None``.

    ``MIN(posted_on)`` over the bank lines this account's matches name, and it
    is the SAME row set the database constraint counts -- one SQL statement
    (:data:`app.opening_infrastructure.MATCHED_LINE_DAYS_SQL`), interpolated
    here and into ``budget.assert_account_books_hold_its_matched_lines``
    rather than written twice, exactly as
    :func:`earliest_recorded_movement_day` is.

    **It is a SECOND bound and not a tightening of the movement one**, and the
    gap between them is a money defect rather than a margin.  A match settles
    every member on the LATEST of its bank days, so the earliest line of a
    multi-day group posts strictly BEFORE the row explaining it settles --
    which means ``MIN(settled_on)`` can be days or months after
    ``MIN(posted_on)``, and every day in between is one the movement bound
    calls legal.  Restating the books into that window puts the earlier line's
    money inside the opening equity and inside a settled row at once.

    **Raw SQL rather than a two-model join, deliberately**, for the reason its
    twin gives: the point is to ask the constraint's own question, and the
    constraint's question exists as a SQL string.  ``duplicate-code`` cannot
    grade a second spelling written in ORM.

    Args:
        account_id: The account whose matched lines to bound.

    Returns:
        The earliest ``posted_on`` over the bank lines this account's matches
        name, or ``None`` when it has matched none -- which is every account in
        production today, and is why this bound is latent rather than live.
    """
    return db.session.execute(
        text(
            f"SELECT MIN(posted_on) FROM ({MATCHED_LINE_DAYS_SQL}) "
            "AS matched WHERE account_id = :account_id"
        ),
        {"account_id": account_id},
    ).scalar()


def reject_books_open_on_or_after_matched_lines(
    account_id: int, day: date,
) -> None:
    """Refuse opening *account_id*'s books on or after a MATCHED bank line.

    The fourth refusal of the boundary (plan step **balance:X-f3c-2b-2b**), and
    the one the other three could not make.
    :func:`reject_books_open_on_or_after_movements` bounds a restatement by the
    account's earliest settled MOVEMENT; a matched bank line can post well
    before the row that explains it settles, because a match settles every
    member on the LATEST of its bank days.  The window between the two is
    accepted by every other bound, and restating into it counts the earlier
    line's money twice -- once inside the new opening equity and once in the
    settled row that explains it.

    **It is reachable rather than instantiated, and saying which matters.**
    Measured 2026-08-31 on a clone of the developer's dev database: account 1's
    earliest matched line is 2026-03-26 and its earliest movement is the same
    day, so the window is EMPTY on all nine accounts and production carries no
    match at all.  What makes it reachable is arithmetic rather than data --
    a group of lines posted 04-10 and 04-20 on an account with no other
    activity settles its member on 04-20 and leaves 04-10..04-19 open -- and
    the planning conventions' rule 8 was explicit that a finding costing ``$0.00`` on
    today's data is a defect waiting for the data to change.

    **The message names UNMATCHING and not re-dating**, which is why this is a
    separate function from its movement twin rather than a widened row set: a
    bank line's day is the BANK's and no door in this app may move it, so
    telling the owner to re-date it would be the *chooser that cannot succeed*
    shape one sentence over.

    Args:
        account_id: The account whose books are being restated.  Assumed
            already scoped to the acting user by the caller, exactly as its
            three siblings assume it.
        day: The candidate ``opened_on``.

    Raises:
        ValidationError: When the account has matched a bank line posted on or
            before *day*.  A 400: the day arrives from a date box, and the
            message names both the offending value and the bound it broke.
    """
    with db.session.no_autoflush:
        earliest = earliest_matched_line_day(account_id)
    if earliest is None or books_hold(day, earliest):
        return
    raise ValidationError(
        f"These books cannot open on {day.isoformat()}: you have matched a "
        f"bank line your bank posted on {earliest.isoformat()}, and an "
        "opening equity is the closing balance for its own day -- so that "
        "money would be counted twice, once in the opening and once in the "
        "row that explains the line.  Open the books on a day before it, or "
        "undo that match first."
    )


def reject_loan_start_on_or_after_records(account_id: int, day: date) -> None:
    """Refuse setting up *account_id*'s loan as starting on or after its records.

    The OPENING side of the boundary at the loan setup door
    (``routes/loan/params.create_params``; card step#2436,
    **ruling#3954**).  Setting up a loan's terms moves its books start to the
    loan's origination (:func:`~._books_start.books_start`), and a loan's full
    amount is what it owed at the CLOSE of that day (**ruling#4040**), so
    money recorded on or before it is already inside that amount.  Payments
    can be recorded into an account before its loan is set up, which is why
    the door asks this before it writes anything.

    **The same two bounds the restatement door asks, read the same way**:
    :func:`earliest_recorded_movement_day` and
    :func:`earliest_matched_line_day`, the database constraint's own row sets,
    compared by :func:`books_hold`.  The database refuses the same state when
    the terms are inserted (``ck_books_open_after_loan_terms``), so this is
    what stops an owner meeting that refusal at COMMIT with no sentence.  It
    is not the restatement twins asked again because their sentences say "open
    the books", and a loan has no books an owner opens: its start is the
    origination date on the form.

    **Movements first, then matched lines**, the order the database reports
    them in (``opening_infrastructure._openings._openings_predicates_for``):
    only the first failure is named, so which is asked first decides which
    repair the owner is sent to.

    It is asked under ``no_autoflush`` for the reason its twins are: the
    caller has staged nothing yet, and a flush here could only emit some
    other half-written row of the caller's.

    Args:
        account_id: The account being set up as a loan.  Assumed already
            scoped to the acting user by the caller: the message names the
            account's own earliest recorded day.
        day: The loan's origination date, as submitted.

    Raises:
        ValidationError: When the account records money moving, or has
            matched a bank line, on or before *day*.  A 400: the day arrives
            from a date box, and the message names both the offending value
            and the bound it broke.
    """
    with db.session.no_autoflush:
        moved_on = earliest_recorded_movement_day(account_id)
        matched_on = earliest_matched_line_day(account_id)
    if moved_on is not None and not books_hold(day, moved_on):
        raise ValidationError(
            f"This loan cannot start on {day.isoformat()}: this account "
            f"already records money moving on {moved_on.isoformat()}, and a "
            "loan's original amount is what it owed at the end of its first "
            "day -- so that money would be counted twice.  Enter an "
            f"origination date before {moved_on.isoformat()}, or re-date the "
            "movement first."
        )
    if matched_on is not None and not books_hold(day, matched_on):
        raise ValidationError(
            f"This loan cannot start on {day.isoformat()}: you have matched a "
            f"bank line your bank posted on {matched_on.isoformat()} in this "
            "account, and a loan's original amount is what it owed at the end "
            "of its first day -- so that money would be counted twice, once "
            "in the loan's amount and once in the row that explains the "
            f"line.  Enter an origination date before {matched_on.isoformat()}, "
            "or undo that match first."
        )


def earliest_assertion_day(account_id: int) -> "date | None":
    """Return the first day *account_id* was asserted to hold a balance.

    ``MIN(observed_on)`` over ``budget.account_anchor_history``, the bound
    :func:`reject_books_open_after_an_assertion` compares against.  Public for
    the same reason :func:`earliest_recorded_movement_day` is: the restatement
    form renders it as its date input's ceiling, so the browser refuses what
    the service would refuse rather than round-tripping a rejection.

    **Every assertion, not the governing one.**  The rule is about the EARLIEST
    balance the owner has stated, because that is the first one the fold resets
    at, or on checking the first one the records are compared with -- a later
    assertion cannot be the one an opening jumps over first.

    **But not a balance an opening named** (step#7251).  Adding an account for Oct 10
    types one, and so does each change to what it opened with.  Typing the opening again
    for Oct 15 says that one anew; it is no balance standing in the way of its own
    correction, and one the books have moved past is read no more
    (``typed_balances.from_the_opening_on_clause``).

    Args:
        account_id: The account whose assertions to bound against.

    Returns:
        The earliest ``observed_on`` on the account, or ``None`` when the only
        balances typed for it are what its openings said.
    """
    return db.session.query(
        func.min(AccountAnchorHistory.observed_on)
    ).filter(
        AccountAnchorHistory.account_id == account_id,
        # The bound is the owner's earliest typed balance; a bank placement
        # is no typed balance, so it bounds nothing here (plan step
        # ``balance:X-bj-1``; the narrowing every cash reader composes).
        owner_declared_clause(),
        ~exists().where(AccountOpening.balance_id == AccountAnchorHistory.id),
    ).scalar()


def reject_books_open_after_an_assertion(account_id: int, day: date) -> None:
    """Refuse opening *account_id*'s books after a balance it has asserted.

    **The THIRD bound, and it closes a money defect the first two did not
    see** (code review, 2026-08-31).  The movement rule bounds an opening
    against recorded CASH; nothing bounded it against what the owner has
    SAID the account held.  An account with no settled movement -- which is
    every investment, retirement and property account in production -- could
    therefore have its books restated to any day up to today, past every
    assertion it carries.

    **What that costs, reproduced on the developer's own Roth IRA.**  Restating
    it to 2026-08-01 at ``$100.00``, over six assertions running from
    2026-03-31 to 2026-07-16, was ACCEPTED: ``unrealized_change`` moved from
    ``-$4,523.33`` to ``-$27,332.35``, so the app reported ``$22,809.02`` of
    investment return that never happened.  The stated opening was discarded in
    the same act -- the earliest assertion RESETS the fold, so the balance went
    on reading ``$27,432.35`` and the ``$100.00`` the owner typed was never
    read by anything.  Both halves are finding **N-378**'s shape, reached from
    the opening side rather than the movement side.

    **The comparison is ``>``, not ``>=``, and equality is the ORDINARY case.**
    ``account_service.create_account`` writes the origination opening and the
    origination assertion for the same day, so an opening EQUAL to the earliest
    assertion is what every account starts life with -- FOUR of the
    developer's nine sit exactly there (accounts 4, 5, 6 and 11), the other
    five having been moved below their first assertion by ``d3b6f1c8a274``'s
    legalising restatement.  Refusing equality would make the factory's own
    output unrestatable.

    **That figure said THREE until 2026-09-01, and the correction is not the
    point -- how it was wrong is** (finding **N-431**).  Three was never true
    of an unmutated database.  It counted a state THIS DOCSTRING'S OWN
    EXPERIMENT had created: "What that costs, reproduced on the developer's own
    Roth IRA" above restates account 4 to 2026-08-01 at ``$100.00``, and that
    restatement is exactly what took account 4 out of the count.  The mutating
    row was written at 10:27:58Z and this docstring committed at 10:42:53Z,
    fifteen minutes later, on the same clone.  **Dating it would not have
    caught it**, which is why the remedy is to state the BASIS: measured
    2026-09-01 on a clone of production restored fresh from a dump, at alembic
    head ``e2d7a94f61c3``, reading each account's GOVERNING opening
    (``_events.py``'s ``ORDER BY id DESC``) against ``MIN(observed_on)``.
    Re-derive it that way or not at all; a figure measured on a clone this
    module has been experimented against is measuring the experiment.

    Args:
        account_id: The account whose books are being restated.  Assumed
            already scoped to the acting user by the caller.
        day: The candidate ``opened_on``.

    Raises:
        ValidationError: When the account has asserted a balance for a day
            before *day*.  A 400: the day arrives from a date box, and the
            message names the offending value and the bound it broke.
    """
    with db.session.no_autoflush:
        first = earliest_assertion_day(account_id)
    # **The same predicate, and here it bounds the books from ABOVE.**  An
    # assertion is the level the fold RESETS to, or on checking the balance the
    # records are compared with, and books opened later answer neither.  So they
    # open on or before it: this refuses exactly where books opening on *first*
    # would hold a movement on *day*, which is the ``>`` the paragraph above
    # calls the ordinary case at equality.
    if first is None or not books_hold(first, day):
        return
    raise ValidationError(
        f"These books cannot open on {day.isoformat()}: you have already "
        f"recorded a balance for this account on {first.isoformat()}. Open the "
        "books on or before that day."
    )
