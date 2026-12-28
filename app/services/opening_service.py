"""
Shekel Budget App -- Account Books-Opening Service

**The ONE writer of ``budget.account_openings``** (plan step **X-f3c-2b-2a**),
and the service tier of the rule :mod:`app.opening_infrastructure` states at
the database tier.  Two EVENTS reach it: an account's ORIGINATION
(``account_service.create_account``) and an owner RESTATING what their books
opened with.

**Why one writer, and it is ruling R-ES applied one table over.**  The
assertion table used to have two writers -- the account factory constructing
the row itself, and :func:`app.services.anchor_service.stage_anchor_true_up` --
and the two differed in every rule that is not the row's columns: the stager
took the owner's write lock, applied ruling **R-EQ**'s did-this-change compare
and logged the resolved day; the factory did none of it.  Routing both events
through one door is what makes those rules properties of the TABLE rather than
of whichever function happened to do the INSERT (the lock was one of them until
plan step ``balance:X-bn`` made it the transaction's).  This module is that
door for the third member of the append-only account family.

**What the owner is stating, in one sentence.**  An account's opening equity is
the capital its books opened with -- the level every balance the app has ever
rendered for it is stacked on top of.  Until this step it was written once, at
creation, and could never be corrected: findings **N-275** and **N-379** each
measure a production figure WRONG against the owner's own bank (``$436.05`` on
Checking; the whole of the Fidelity history), and the X-f3c-2a migration
derived seven of the nine that stand.  A figure a surface flags as a guess
(``migration_derived``) with no way to replace it is a defect, not a caption.

**The figure is a balance they typed, and is stored as one** (step#7251): the writer types
it through :func:`app.services.anchor_service.stage_anchor_true_up` and the opening NAMES
it, so the day and the figure have one home and money moved near that day can be said to
be in it, or not yet.  See :class:`~app.models.account_opening.AccountOpening`.

**Every restatement is an APPEND and the latest governs**, so the record of
what the books used to say survives the correction
(:class:`~app.models.account_opening.AccountOpening`).  An UPDATE is refused at
three tiers -- the ORM listener, ``budget.refuse_append_only_change`` and the
``BEFORE TRUNCATE`` arm beside it (rulings **R-HY**, **R-IC**) -- so "restate"
can only ever mean "say a new thing", never "erase the old one".

**A credit card's books open holding its cash back too** (step#1038,
**ruling#5567**): :attr:`BooksOpening.rewards`, on the same row and dated by
the same day, so restating one restates the other.  The one writer refuses a
stated figure on any account that is not a card
(:func:`_reject_rewards_off_a_card`).

**Five rules bound the day (:func:`_reject_restatement_day`), and the one that
is NOT among them is the point.**  The first two:

* The books may not open on or after a day somebody said money moved on the account
  (:func:`app.services.cash_ledger.reject_books_open_on_or_after_movements`,
  ruling **R-HG**).  That is the boundary this arc exists to hold, and the
  database holds it structurally; the service asks it so a date box gets a
  sentence rather than a database driver's abort at COMMIT.
* The books may not open on a day that has not happened
  (:func:`_reject_future_opening`).  An opening equity is what the account held
  at the CLOSE of its day, and nobody has seen the close of tomorrow.

``pay_period_service.earliest_recordable_day`` is deliberately **not** asked,
and the plan says so in as many words: that floor is a rule about ASSERTIONS
(ruling **R-ER**) -- it exists because an assertion opens the modelled-return
window and seeds contribution history -- and applying it here would make an
account's books unopenable before the owner's calendar begins.  Which is the
common case for a real account: the bank opened it years before Shekel knew
about it.  The opening's ledger line needs no period of its own either: a
reader windowing the ledger by paycheck files it through
:meth:`app.services.pay_calendar.PayCalendar.filing_period`
(finding#2875), which CLAMPS a pre-calendar day onto the earliest period rather
than refusing it.

**The planned-row rule (ruling R-PC88) is asked by the loan setup door too**
(:func:`reject_loan_start_stranding_planned_rows`, card step#2436): a loan's
terms move its account's books start to its origination, so setting one up
moves a books start as a restatement does, and the one walk answers both in
each door's own words.

This service is Flask-isolated per the project architecture rule: plain data
in, a plain discriminant out, no ``request`` / ``session`` import.
:func:`stage_account_opening` flushes nothing and :func:`apply_opening_restatement`
flushes what it wrote.  Neither commits: the caller owns the transaction, but for a
restatement that changes nothing (ruling **R-EQ**), or that a transfer's question holds up
(step#7251), which the second rolls back.
"""

import enum
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from app import ref_cache
from app.enums import AccountOpeningSourceEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.account_opening import AccountOpening
from app.services import (
    anchor_service,
    cash_ledger,
    planned_rows_books,
    transfer_service,
)
from app.services.account_projection import is_revolving
from app.services.pay_calendar import calendar_for
from app.services.recurrence import RecurrenceGenerationError, RecurrenceResolutionError
from app.utils.dates import display_today


logger = logging.getLogger(__name__)


class AmortizingAccountOpeningError(ValueError):
    """Raised when a books restatement targets an amortizing loan account.

    A CONFIGURED loan's opening is :attr:`~app.models.loan_params.LoanParams.original_principal`,
    materialised by ``loan_loaders.synthesize_origination_anchor``, and its
    balance is the amortization replay
    (:func:`app.services.balance_at.balance_at` dispatches on
    ``_resolution.configured_loan``).  Such an account carries a
    ``budget.account_openings`` row -- every account does, because the fold
    falls through to it for an amortizing account with no
    :class:`~app.models.loan_params.LoanParams` -- and **nothing reads it while
    the loan is configured**: its balance starts from its terms, and its books
    start on its origination (card step#2436, **ruling#3954**), the
    answer every reader of a books start asks the one producer for
    (:func:`app.services.cash_ledger.books_start`;
    ``budget.account_books_opened_on`` in SQL).  A door that wrote there would
    report success and move no figure, which is the silent no-op this arc
    exists to delete.

    The twin of :class:`~app.services.cash_anchor_service.AmortizingAccountAnchorError`,
    and refused for the same reason at the same layer: a loan's balance is
    ledger-derived and is corrected on the loan's own page.

    **The limitation this accepts, and its first statement here was WRONG.**
    An amortizing account whose loan params are not filled in yet DOES have its
    opening read by the cash fold -- ``_resolution.configured_loan`` answers
    ``None``, so ``balance_at`` falls through -- and this refuses to restate
    it.  That was justified on the claim that such a figure is
    ``user_declared`` from creation, which an adversarial review measured false
    (2026-08-31): migration ``a7c41f9d2b60`` stamps ``migration_derived`` on
    EVERY account that predated the table, the two production loans included,
    and the Van Loan's derived opening is the ``-$531.94`` this repo quotes in
    three places.  So the honest limitation is larger than the one first
    written: on a params-less amortizing account the opening is read by the
    fold, is rendered nowhere, and cannot be corrected here.  It is accepted
    because the state is a half-built account whose repair is to finish the
    loan-params form, at which point nothing reads the row at all.
    """


class OpeningRestatementOutcome(enum.Enum):
    """Discriminant returned by :func:`apply_opening_restatement`.

    The route picks its flash message from this; the service never touches the
    response layer.  The same two-member shape
    :class:`~app.services.anchor_service.AnchorTrueUpOutcome` has, and for the
    same reason -- ruling **R-EQ**: a submission that changes nothing is not an
    error, it is the state the caller asked for already standing.

    Members:
        RESTATED: A new :class:`~app.models.account_opening.AccountOpening`
            row was appended and flushed, for the caller to commit.  (The
            account's posted anchor corrections were re-based onto it too, until
            task#3076 deleted the stored ledger's re-sync.)
        UNCHANGED: The submission matched the opening that already GOVERNS, so
            nothing was written and the session was rolled back.
    """

    RESTATED = "restated"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class BooksOpening:
    """What an account's books opened with: a civil day, the capital and the cash back.

    Three values that are ONE fact -- "this account's books opened on day D
    holding $E, and, a card, holding $R of cash back at that day's close" -- so
    the door takes them together rather than as a widening keyword list, and so
    a caller cannot supply one without the others.  The same argument
    :class:`app.routes.accounts.anchor._AnchorSubmission` makes for the
    assertion pair one table over.

    **The cash back has no default, and that is the point of it** (step#1038,
    **ruling#5567**).  An opening is appended whole and the latest governs, so
    a restatement that left the figure out would append "not stated" over a
    card's stated figure: restating the day alone would silently drop it.
    Every caller says what the figure is, ``None`` included, for the reason
    :func:`stage_account_opening` gives its ``source`` no default.

    **It is NOT a bounded-day type, and that is deliberate**, because the two
    events that reach this module bound their day DIFFERENTLY and a shared type
    saying "already bounded" would be lying about one of them.  An origination
    takes its day already bounded by
    :func:`app.services.anchor_service.resolve_observation_day`; a restatement
    is bounded by the account's recorded movements and by today
    (:func:`_reject_restatement_day`).  What makes an unbounded day
    UNSTORABLE, for both events and for every writer nobody enumerated, is the
    deferrable constraint trigger :mod:`app.opening_infrastructure` installs --
    not a Python type.

    Attributes:
        opened_on: The civil day the books opened, in the owner's timezone.
            The equity is the balance at its CLOSE (ruling **R-HG**), which is
            why no movement may be dated on or before it.
        equity: The capital the books opened with, LEDGER-NATIVE and signed
            exactly as an assertion's ``anchor_balance`` is -- positive for an
            asset's opening capital, negative for a liability's.  ``Decimal``
            money, never ``float``.
        rewards: The cash back a credit card held, earned and not yet
            redeemed, at the close of :attr:`opened_on`, or ``None`` for "not
            stated".  Only a revolving account may state one
            (:func:`_reject_rewards_off_a_card`); never negative, which the
            forms' schemas refuse and ``ck_account_openings_opening_rewards``
            backstops.  ``Decimal`` money, never ``float``.
    """

    opened_on: date
    equity: Decimal
    rewards: Decimal | None


def _reject_rewards_off_a_card(account: Account, rewards: Decimal | None) -> None:
    """Refuse a stated cash back figure on an account that is not a credit card.

    **Only a revolving account earns cash back** (step#1038,
    **ruling#5567**), and the opening record cannot say so itself: the kind
    lives on ``ref.account_types``, which a check on
    ``budget.account_openings`` cannot read, so the column is nullable for
    every account and this is the rule that keeps it NULL off a card.  Asked
    by the one writer, so the create door and the restatement door share it,
    and before anything is staged.

    It reads the account's type as it stands, so a card re-typed into another
    kind in a second tab is refused here when its open form still sends the
    figure, which is the stale state saying so rather than a figure stored
    where nothing reads it.

    Args:
        account: The account whose books are being opened or restated, its
            ``account_type`` loadable.
        rewards: The submitted figure, ``None`` for "not stated".

    Raises:
        ValidationError: When *rewards* is stated and *account* is not
            revolving, naming the figure.
    """
    if rewards is None or is_revolving(account):
        return
    raise ValidationError(
        f"Only a credit card holds cash back, and this account is not one: "
        f"leave its cash back blank (${rewards} was entered)."
    )


def _reject_future_opening(opened_on: date) -> None:
    """Refuse books opened on a day that has not happened.

    An opening equity is what the account held at the CLOSE of *opened_on*, so
    a future day states a fact about a close nobody has seen -- and it would
    seed the fold's running total at a level the account is only projected to
    reach.  Both existing writers of a day on this family already refuse it
    (:func:`app.services.anchor_service.resolve_observation_day` for an
    assertion, and therefore for the origination opening beside it), so
    allowing it here would let a RESTATEMENT reach a state CREATION cannot.

    **The clock is the USER's** (ruling R-DH (b)).  ``display_today()``, never
    ``date.today()``: the process's UTC day is already tomorrow at 8pm Eastern,
    so the server's clock would refuse a restatement the owner is making right
    now.

    Args:
        opened_on: The candidate opening day.

    Raises:
        ValidationError: When *opened_on* is after the owner's today.
    """
    today = display_today()
    if opened_on <= today:
        return
    raise ValidationError(
        f"These books cannot open on {opened_on.isoformat()}: that day has "
        f"not happened yet (today is {today.isoformat()}).  An opening "
        "equity is what the account held at the END of the day it names."
    )


def _reject_restatement_day(
    account_id: int, user_id: int, opened_on: date,
) -> None:
    """Apply all FIVE of a RESTATEMENT's day rules, in the order that reads best.

    The future rule first and the four record rules after it, because a day
    that has not happened is wrong about itself before it is wrong about the
    records: telling an owner who typed next year that "this account already
    records money moving on 2026-03-27" answers a question they did not ask.

    **The ASSERTION rule was missing until a code review found what that cost**
    (2026-08-31).  The movement rule bounds an opening against recorded cash,
    and an account with no settled movement -- every investment, retirement and
    property account in production -- had no bound at all below today.
    Reproduced on the developer's Roth IRA: ``$22,809.02`` of investment return
    fabricated, and the stated opening silently discarded.

    **The MATCHED-LINE rule was missing for a sharper reason** (plan step
    **balance:X-f3c-2b-2b**): it is a gap INSIDE the movement rule rather than
    beside it.  A match settles every member on the LATEST of its bank days, so
    the earliest line of a multi-day group posts strictly before the row
    explaining it settles -- and every day in between passes the movement bound
    while putting that line's money inside the new opening equity and inside a
    settled row at once.  It is reachable rather than instantiated: measured
    2026-08-31, account 1's earliest matched line and earliest movement are the
    same day, and production holds no match at all.

    **The PLANNED-ROW rule is ruling R-PC88** (plan step ``pay_calendar:C18-a``,
    :func:`_reject_books_open_on_or_after_planned_rows`), and it is last
    because its repair is the cheapest: mark the row paid or cancel it.  It
    exists because ruling **R-PC85** made a recurring definition's
    occurrences stop at its accounts' books, so a restatement moving the books
    past a still-projected recurring row would leave that row answering an
    occurrence the walk drops -- and a maintain pass that reaches its
    paycheck retires such a row (plan step R10-a), without a word.

    Stated as one function rather than five calls at the door so the ORDER is a
    property of the rule set rather than of whichever caller ran first -- the
    shape :func:`app.services.anchor_service.resolve_observation_day` gives the
    assertion door's two bounds.

    Args:
        account_id: The account whose books are being restated.  Assumed
            already scoped to the acting user by the caller.
        user_id: The account's owner (the planned-row rule reads their pay
            calendar).
        opened_on: The candidate opening day.

    Raises:
        ValidationError: When the day is in the future, on or after a day the
            account already records money moving, on or after a day it has
            matched a bank line on, after a day it has asserted a balance
            for, or where it would strand a still-projected recurring row
            of a definition that moves money in it -- or where no walk can
            tell, because such a definition's stored rule cannot be read.
    """
    _reject_future_opening(opened_on)
    cash_ledger.reject_books_open_on_or_after_movements(account_id, opened_on)
    # **The MATCHED-LINE bound, and it is not implied by the movement one
    # above** (plan step **balance:X-f3c-2b-2b**).  A match settles every
    # member on the LATEST of its bank days, so a group's earliest line posts
    # strictly before the row explaining it settles -- and every day in that
    # window passes the movement bound while putting the line's money inside
    # both the new opening equity and a settled row.  Asked second because the
    # repairs differ in cost: a movement is the owner's own record and can be
    # re-dated, while undoing a match discards work.
    cash_ledger.reject_books_open_on_or_after_matched_lines(
        account_id, opened_on,
    )
    cash_ledger.reject_books_open_after_an_assertion(account_id, opened_on)
    _reject_books_open_on_or_after_planned_rows(account_id, user_id, opened_on)


def _reject_books_open_on_or_after_planned_rows(
    account_id: int, user_id: int, opened_on: date,
) -> None:
    """Refuse books opening where a still-projected recurring row would be stranded.

    **Ruling R-PC88** (developer, 2026-09-22; plan step ``pay_calendar:C18-a``).
    A recurring definition's occurrences start above the books of every
    account it moves money in (ruling **R-PC85**).  Moving the books LATER
    past a row that is still Projected -- an unpaid, overdue bill the rule
    generated -- makes the walk drop the occurrence it answers, and a
    maintain pass that reaches such a row retires it, silently raising the
    forecast.  The owner decides instead: marked paid it becomes a movement
    (and the movement rule speaks), cancelled it holds nothing (a generated
    row's day is its schedule's, so no move could clear it; the C18-a
    review's M1).  An ARCHIVED definition's hidden rows count, since its
    unarchive would bring them back (ruling **R-PC93**); the refusal names
    such a row as the archived definition's, with the remedy that reaches it.

    **Which rows, which day, and the comparison are one producer's**
    (:func:`app.services.planned_rows_books.first_row_an_opening_strands`,
    which the books-opening card's date ceiling reads too), asking two
    questions (ruling **R-PC99**).  Every recurring definition moving money
    in the account is walked with the books it would have if the account
    opened on *opened_on*, and a still-Projected row answering an occurrence
    that walk drops -- live, or hidden by an archive, wherever it sits -- is
    stranded, named by the day the walk compares for it, a bill's due day or
    an envelope's paycheck's last day (rulings **R-PC86**, **R-PC89**), under
    the strict :func:`~app.utils.books_boundary.books_hold`: the walk
    re-dates a row by its rule and bounds it by its DEFINITION's accounts
    (the step's adversarial review, H1).  And every still-Projected recurring
    row SITTING ON the account whose own stored day the candidate books hold
    is stranded too, whatever account its definition names now (rulings
    **R-PC98** and **R-PC99**): the balance counts it here, and a definition
    that moved off the account left the rows of paychecks that had already
    ended on it.  The sentence says what the move does to the row it names:
    sits inside the opening, or -- a row its schedule drops while it sits on
    another account -- is deleted by the next pass to reach it (a hidden one,
    which no pass reaches, is named without that clause).

    No figure is named: the refusal is about a DAY, so the opening door's
    HELD-figure contract (ruling **R-CC52**) is untouched.

    **A stored rule the walk cannot read REFUSES the restatement** (the
    step's adversarial review, L7).  With no walk there is no telling whether
    the new books strand a row, so the door fails closed -- the answer
    :func:`~app.services.planned_rows_books.reject_revert_below_the_books`
    gives the same state (ruling **R-PC97**) -- where the recurrence error
    used to reach the owner as a 500.  No door writes such a rule, so the log
    carries the error for the repair.  The sentence names no item: the
    producer walks every definition moving money in the account and its error
    carries no definition.

    Args:
        account_id: The account whose books are being restated.
        user_id: Its owner, whose pay calendar every walk places on.
        opened_on: The candidate opening day.

    Raises:
        ValidationError: When books opening on *opened_on* would strand a
            still-projected recurring row, live or hidden by an archive, or
            when a recurring definition moving money in the account has a
            stored rule the walk cannot read.
    """
    refused = f"These books cannot open on {opened_on.isoformat()}"
    stranded = _first_row_a_books_start_strands(
        account_id, user_id, opened_on,
        refused=refused, act=f"restate account {account_id}'s books",
    )
    if stranded is None:
        return
    raise ValidationError(
        f"{refused}: the recurring {stranded.described()}.  "
        f"{stranded.consequence()}  {stranded.remedy()}, then restate the books."
    )


def reject_loan_start_stranding_planned_rows(
    account_id: int, user_id: int, origination_date: date,
) -> None:
    """Refuse setting up a loan as starting where a still-projected recurring row is stranded.

    **Ruling R-PC88 at the loan setup door** (card step#2436, the adversarial
    review's M1).  Setting up a loan's terms moves its account's books start
    to the loan's origination (**ruling#3954**,
    :func:`app.services.cash_ledger.books_start`), so an origination LATER
    than the account's opening record is the same act a restatement onto that
    day is: a still-Projected recurring row on or before it would answer an
    occurrence the walk drops, and a maintain pass reaching it would retire
    it, silently raising the forecast.  The rows asked about, the walk and the
    fail-closed answer to a schedule no walk can read are the restatement's
    own (:func:`_first_row_a_books_start_strands`); only the sentence is the
    loan's.

    **Its remedy is not the restatement's.**  Marking such a row paid would
    record money moving on or before the loan's start, which the setup door
    refuses in turn (:func:`app.services.cash_ledger.reject_loan_start_on_or_after_records`,
    **ruling#4040**), so the owner is offered the two acts that clear
    it: cancelling the item, or an origination date before the day the
    refusal names, the earliest stranded row's, which then holds every row.

    Asked before anything is written, after the records bound, whose repair
    is the dearer: the setup door
    (``routes/loan/params._setup_refusal``) names only the first refusal.

    Args:
        account_id: The account being set up as a loan.  Assumed already
            scoped to the acting user by the caller.
        user_id: Its owner, whose pay calendar every walk places on.
        origination_date: The loan's origination date, as submitted.

    Raises:
        ValidationError: When books starting on *origination_date* would
            strand a still-projected recurring row, live or hidden by an
            archive, or when a recurring definition moving money in the
            account has a stored rule the walk cannot read.
    """
    refused = f"This loan cannot start on {origination_date.isoformat()}"
    stranded = _first_row_a_books_start_strands(
        account_id, user_id, origination_date,
        refused=refused, act=f"set up account {account_id}'s loan",
    )
    if stranded is None:
        return
    clears = (
        f'Unarchive "{stranded.name}" and cancel that item'
        if stranded.is_hidden
        else "Cancel it first"
    )
    raise ValidationError(
        f"{refused}: the recurring {stranded.described()}.  "
        f"{stranded.consequence()}  {clears}, or enter an origination date "
        f"before {stranded.compared.day.isoformat()}."
    )


def _first_row_a_books_start_strands(
    account_id: int, user_id: int, day: date, *, refused: str, act: str,
) -> planned_rows_books.StrandedRow | None:
    """Return the earliest row books starting on *day* would strand, refusing an unread schedule.

    The one walk both doors that move a books start ask (ruling **R-PC88**):
    the restatement (:func:`_reject_books_open_on_or_after_planned_rows`) and
    the loan setup (:func:`reject_loan_start_stranding_planned_rows`).  Which
    rows, which day and the comparison are
    :func:`app.services.planned_rows_books.first_row_an_opening_strands`'s,
    over the owner's calendar.  **A stored rule the walk cannot read refuses
    the move** (ruling **R-PC97**'s fail-closed answer): with no walk there is
    no telling whether the move strands a row, and the log carries the error
    for the repair.

    Args:
        account_id: The account whose books would start on *day*.
        user_id: Its owner, whose pay calendar every walk places on.
        day: The candidate start.
        refused: The refusal's opening clause, naming the door's act and
            *day* in its own words (``These books cannot open on ...``).
        act: The log line's description of the refused act.

    Returns:
        The earliest stranded row, or ``None``.

    Raises:
        ValidationError: When a recurring definition moving money in the
            account has a stored rule the walk cannot read.
    """
    try:
        return planned_rows_books.first_row_an_opening_strands(
            account_id, day, calendar_for(user_id), display_today(),
        )
    except (RecurrenceResolutionError, RecurrenceGenerationError) as exc:
        logger.warning(
            "Refusing to %s: a recurring definition moving money in it has a "
            "stored rule that cannot be walked.",
            act, exc_info=True,
        )
        raise ValidationError(
            f"{refused} while a recurring item moving money in this account "
            "has a schedule that cannot be read: repair its schedule first."
        ) from exc


def stage_account_opening(*, account: Account, opening: BooksOpening) -> bool:
    """Type the balance *account*'s books opened with, and append the opening naming it.

    **The ONE writer of ``budget.account_openings``.**  Its two callers are the
    ``apply`` wrapper below (an owner restating the books) and
    :func:`app.services.account_service.create_account` (the origination), so
    ruling **R-EQ**'s did-this-change compare and the audit line are properties
    of the TABLE rather than of one of the two events (the owner's write lock
    is the transaction's where it holds one, plan step ``balance:X-bn``; see
    the lock paragraph below).  Adds to the current session; the caller
    commits.

    **Both events state one thing, and it is stored once** (step#7251): the balance is typed
    first (:func:`_the_balance_stated`) and the opening names it, holding no day and no figure
    of its own.  A restatement of a card's cash back alone names the balance that already
    stands, so whatever was said of money against that balance still answers.

    **It decides whether there is anything to append, and that decision is
    ruling R-EQ** -- the same rule
    :func:`~app.services.anchor_service.stage_anchor_true_up` applies to an
    assertion.  A restatement that names the day and the figure already in
    force is not an error and is not a second fact: it is what already stands.
    **Where that opening names no balance, it is a fact**: the older openings
    hold their own day and figure, and saying one again is how the owner gives it
    a balance to name.
    Appending it anyway would grow the restatement history by a row saying
    nothing, on a table whose whole purpose is that every row is a statement
    somebody made.

    **The comparison is against the GOVERNING row, and for this table that is
    the LATEST row rather than the latest one on or before some horizon.**  The
    assertion door has to ask its question as of the submitted DAY, because an
    assertion is true of its own day and a back-dated one governs only from
    then (finding: comparing against the account's newest row instead makes
    every back-dated double-click append).  An opening is not like that: an
    account has exactly ONE opening at a time, the newest recording of it, so
    there is one row to compare against whatever day is being proposed.

    **The lock precedes the read**, exactly as it does one table over: a
    compare-then-append is a read-modify-write, and an unserialised one lets
    two concurrent submissions each read the pre-state and both append.  On a
    signed-in request the owner's write lock is already held when this runs:
    every command transaction such a request opens takes it before reading
    any of the owner's data (plan step ``balance:X-bn``,
    :mod:`app.db_transaction`), so before this read.  **Registration takes
    none** -- ``registration_service.register_user`` reaches this function
    through the account factory for a user who is not committed yet, so no
    other transaction can see the account -- and a script that writes an
    existing owner's books must take that owner's lock at its own start.
    *Until that step the lock was taken HERE, with the read it protects, and
    ruling R-CC115 deleted the acquisition.*

    **It does NOT bound the day, and the caller must have done so.**  See the
    module docstring: the two events bound it differently, and a second
    application of a CLOCK-dependent rule is the defect ruling **R-ER** deletes
    one door over.  What makes an unbounded day unstorable is the deferrable
    constraint trigger over this table, not this function.

    Args:
        account: An attached :class:`~app.models.account.Account` row, already
            flushed so ``account.id`` is set.  Caller owns the ownership check.
        opening: The :class:`BooksOpening` to record -- the day, the
            capital and the cash back, the day already bounded by the caller.

    Returns:
        ``True`` when a row was appended to the session; ``False`` when the
        submission matched the governing opening and nothing was staged.  The
        caller decides what unchanged means for ITS transaction.

    Raises:
        ValidationError: When *opening* states cash back on an account that
            is not a credit card (:func:`_reject_rewards_off_a_card`), before
            anything is read or staged.
    """
    _reject_rewards_off_a_card(account, opening.rewards)
    governing = cash_ledger.governing_account_opening(account.id)
    names_it = (
        governing is not None
        and governing.balance_id is not None
        and (governing.opened_on, governing.opening_equity)
        == (opening.opened_on, opening.equity)
    )
    # The cash back is part of the compare because it is part of the fact
    # (ruling#5567): the same day and capital with a new figure is a new
    # statement, and appends.
    if names_it and governing.opening_rewards == opening.rewards:
        return False

    balance_id = (
        governing.balance_id if names_it else _the_balance_stated(account, opening)
    )
    db.session.add(AccountOpening(
        account_id=account.id,
        balance_id=balance_id,
        # The owner said it, by construction: this writer types their balance.  Only a
        # migration works an opening out, and such a row states its own day and figure.
        source_id=ref_cache.account_opening_source_id(
            AccountOpeningSourceEnum.USER_DECLARED,
        ),
        opening_rewards=opening.rewards,
    ))
    # Both events reach this line, so the audit trail is uniform whichever one
    # wrote the row -- an origination or a restatement.
    logger.info(
        "Books opening staged: account %d opens %s at $%s (balance %d), cash back %s",
        account.id, opening.opened_on.isoformat(), opening.equity, balance_id,
        "not stated" if opening.rewards is None else f"${opening.rewards}",
    )
    return True


def _the_balance_stated(account: Account, opening: BooksOpening) -> int:
    """Return the typed balance *opening* states, typing it where none of that day stands.

    Through the balances' one writer
    (:func:`app.services.anchor_service.stage_anchor_true_up`), so the figure he typed for
    that day already is the one named, not a second copy of it.

    Args:
        account: The account, already flushed.
        opening: What its books opened with, its day already bounded by the caller.

    Returns:
        ``budget.account_anchor_history.id`` of the balance governing that day.
    """
    anchor_service.stage_anchor_true_up(
        account=account,
        new_balance=opening.equity,
        observed_on=anchor_service.ObservationDay(opening.opened_on),
    )
    # Typed now or standing already, the balance governing its day is the one stated.
    # The read flushes it, which is what gives it an id.
    return cash_ledger.governing_anchor_on(account.id, opening.opened_on).anchor_id


def apply_opening_restatement(
    *, account: Account, opening: BooksOpening,
    answers: Mapping[int, transfer_service.RetypeAnswer] = MappingProxyType({}),
) -> OpeningRestatementOutcome:
    """Restate what *account*'s books opened with, flushed and not committed.

    The owner-facing door (plan step **X-f3c-2b-2a**): bounds the day, appends
    the restatement through :func:`stage_account_opening`, and flushes it.
    Returns an :class:`OpeningRestatementOutcome` the caller translates into
    its rendered response.

    **The caller commits** (finding#4882).  Books opening earlier admit bills the
    later day left out, and the route adds those in the same transaction on a read
    pass it opens after this returns (ruling **R-R38**), so the opening and the bills
    are saved together or not at all.

    **The provenance is ``user_declared`` and this door cannot say otherwise.**
    Only the X-f3c-2a migration writes ``migration_derived``, and it is frozen
    history -- the pre-X-f3c-2a inference, kept legible precisely so a surface
    can tell a guess from an observation.  A door that let an owner mark their
    own figure "derived" would erase the distinction the column exists for.

    **A restatement moves more than the amount.**  ``budget.account_openings``
    is read by BOTH the balance fold and the worked-out ledger (ruling
    **R-GX**): ``ledger_lines._account_walk.account_corrections`` books the
    ``account_opening`` correction dated on ``opened_on`` and seeds every
    later correction's ``ledger_before`` from the equity, so moving either
    re-keys that correction -- ``(source kind, None, entry date)``, an opening
    being budgeted in no paycheck (finding#2875) -- and changes the
    delta of every true-up after it.  The worked-out ledger reads the new row
    as it stands, so nothing is left to re-sync.  *Until task#3076
    this door re-synced the stored ledger here, which walked the UNION of the
    target and posted keys
    (``app.services._posting_reconcile.emit_correction_deltas``) to
    reverse the old-dated entry to zero and post the new one in the same
    transaction.*

    **Restating the opening ALONE does not settle the account's books, and the
    step that ships this door measured why.**  The account's later assertions
    still say what they said, so the gap the restatement opens is booked as a
    correction against them rather than absorbed: on the developer's own
    archived Fidelity account, taking a ``$4,863.56`` opening to ``$0.00``
    leaves the 2026-04-06 assertion booking a ``$5,363.56`` true-up and the
    asset returns in full. Correcting an assertion is the OTHER door's act
    (:func:`app.services.cash_anchor_service.apply_anchor_true_up`), deliberately:
    an opening and a balance reading are two different facts, and one door
    doing both is how the app came to have two definitions of the opening in
    the first place.

    **It re-dates no MOVEMENT, by construction rather than by care.**  The
    constraint refuses a restatement onto or past a movement somebody gave a day, so a
    legal restatement is one every such movement already sits after.  **A transfer nobody gave
    a day on this account is asked about instead** (step#7251,
    :func:`app.services.transfer_service.ask_again_of_the_opening`): whether the new balance
    had its money is a fact only the owner has, and what he said of the old one is no answer.
    What is stored of each such record is which balance had it, and no day or amount.

    Args:
        account: An attached :class:`~app.models.account.Account`.  Caller owns
            the ownership check (routes 404 for cross-owner access).
        opening: The :class:`BooksOpening` submitted -- the day, the capital
            and the cash back.  Bounded HERE rather than by the caller, so
            every entrance to this door shares one rule; the route adds no
            bound of its own and must not, or two entrances would answer one
            submission differently.
        answers: What he said of each transfer the save asks about, by transfer id.

    Returns:
        The :class:`OpeningRestatementOutcome`.  ``UNCHANGED`` when the
        submission matched the opening that already governs, in which case this
        function has rolled the session back and written nothing.

    Raises:
        AmortizingAccountOpeningError: When ``account`` is an amortizing loan.
            Raised BEFORE anything is staged, so the session is clean.
        ValidationError: When the day breaks one of the five day rules
            (:func:`_reject_restatement_day`): in the future, on or after a
            recorded movement or a matched bank line, after an assertion, or
            where it would strand a still-projected recurring row (ruling
            **R-PC88**) -- or where no walk can tell, because a recurring
            definition's stored rule cannot be read.  And when it states cash
            back on an account that is not a credit card
            (:func:`stage_account_opening`).  Raised before anything is
            staged.
        TransfersUnanswered: When nobody has said whether the new balance had one of those
            transfers' money.  The session is rolled back first.
    """
    acct_type = account.account_type
    if acct_type is not None and acct_type.has_amortization:
        raise AmortizingAccountOpeningError(
            f"account {account.id} is an amortizing loan; its opening is "
            "LoanParams.original_principal and nothing reads a books opening "
            "row while the loan is configured"
        )

    # The owner's write lock is already held: the signed-in request's
    # transaction took it before reading any of the owner's data (plan step
    # ``balance:X-bn``, :mod:`app.db_transaction`), so the day rule below
    # reads ``budget.transactions`` / ``budget.transaction_entries`` after any
    # concurrent settle of this owner has committed: the loser sees the
    # committed movement and renders the 400 rather than meeting the DEFERRED
    # trigger's raw error at COMMIT.  *Until that step this door took the lock
    # here, before the day is judged, deliberately earlier than the sibling
    # anchor door took its own; ruling R-CC115 deleted both acquisitions.*
    # The kind gate ran FIRST, above, so an amortizing account is refused for
    # what it IS before its day is judged.
    _reject_restatement_day(account.id, account.user_id, opening.opened_on)

    stood = cash_ledger.account_opening_fact(account.id).balance_id
    if not stage_account_opening(account=account, opening=opening):
        # Ruling R-EQ: the submission IS the governing opening, so there is
        # nothing to append.  Roll back
        # rather than returning on an open transaction -- the transaction holds
        # the owner's write lock (taken before it read any of the owner's data,
        # plan step ``balance:X-bn``), and only a commit or a rollback releases
        # it.  Read the id BEFORE the rollback: afterwards the instance is
        # expired and touching an attribute opens a fresh transaction purely to
        # recover a value already in hand.
        account_id = account.id
        db.session.rollback()
        logger.info(
            "Books restatement for account %d states the opening that already "
            "stands; nothing written (idempotent success)",
            account_id,
        )
        return OpeningRestatementOutcome.UNCHANGED

    # Sent now, so whatever the caller reads next reads the new opening.  The
    # stored ledger's re-sync of every scenario stood here until task#3076: a books
    # opening is per-ACCOUNT and scenario-free (ruling **R-GX**), and the worked-out
    # ledger reads it in whichever scenario it is asked for.
    db.session.flush()
    if cash_ledger.account_opening_fact(account.id).balance_id != stood:
        try:
            transfer_service.ask_again_of_the_opening(account, stood, answers)
        except ValidationError:
            db.session.rollback()
            raise
    return OpeningRestatementOutcome.RESTATED
