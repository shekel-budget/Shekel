"""
Shekel Budget App -- Cash Anchor Service

The one door a person asserts a cash or card balance through
(:func:`apply_anchor_true_up`), behind every screen that shows one.  In one
transaction it appends the assertion (:mod:`app.services.anchor_service`, the one
writer of the table and the home of the rules every assertion answers) and, on a
card, records what the owner said of each unpaid payment that balance could hold
(:func:`app.services.transfer_service.record_payment_answers`, ruling#6503).

**Split from :mod:`app.services.anchor_service` at task#6703**, as
:mod:`app.services.loan_anchor_service` was at plan step ``recurrence:R20``.  A
card's balance now writes transfers, and :mod:`app.services.transfer_service`
reaches ``anchor_service`` through the account factory, so the door stands above
both.  Recording the answers anywhere else -- a route, before or after this call --
would leave a door that saves a card's balance and asks nothing, and two
transactions where a refusal must undo both.

Services boundary: no Flask imports.  The route owns the response rendering; this
module returns an :class:`AnchorTrueUpReport` or raises.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.services import anchor_service, cash_ledger, transfer_service
from app.services.account_projection import is_revolving
from app.services.anchor_service import AnchorTrueUpOutcome
from app.services.balance_at import BalanceContext, records_balance_at
from app.services.transfer_service import PaymentAnswer, PaymentsAsked

logger = logging.getLogger(__name__)


class AmortizingAccountAnchorError(ValueError):
    """Raised when a CASH anchor true-up targets an amortizing loan.

    A loan's balance is never ``accounts.current_anchor_balance`` -- it is
    ledger-derived, and its true-up path is
    :func:`app.services.loan_anchor_service.apply_loan_anchor_true_up` (an append-only
    :class:`LoanAnchorEvent`).  Writing the cash
    column instead creates a second, stored, never-reconciled loan balance
    (plan-of-record finding B-15: the real Mortgage's column was set to
    $1.00 with an HTTP 200 while the ledger said $177,277.97, and the grid
    then rendered the $1.00).  The cash entry point refuses the kind so
    that cannot recur; routes translate this into a client error naming
    the loan path (ruling D4, step A1).
    """


@dataclass(frozen=True)
class AnchorTrueUpReport:
    """What :func:`apply_anchor_true_up` decided, and what governs either side.

    **The door reports what it knows, so nothing around it re-reads the ledger
    to learn it** (ruling **R-CC79**, developer 2026-09-23).  It returned the
    bare :class:`AnchorTrueUpOutcome` until then, so the route asked the ledger
    for the governing assertion three more times per grid save: once BEFORE the
    write and outside the owner's lock, for its acknowledgement test, and twice
    after it -- once for that test, the day it names and the grid's "as of"
    caption, and once more inside the grid's own draw.  Both governing
    assertions are read inside the lock that serialises the write, so a second
    tab's save cannot land between them and the acknowledgement compares two
    figures one transaction saw.

    **The before is the stager's own read, handed back** (ruling **R-CC85**,
    developer 2026-09-23).
    :func:`app.services.anchor_service.stage_anchor_true_up` reads the latest
    assertion once, for ruling R-EQ's compare, and returns it as
    :attr:`~app.services.anchor_service.AnchorStageReport.latest`.  The door read
    the same record itself
    until then, one statement before the stager, and on a save for today the
    two reads returned the same row.  So a save that writes reads the governing
    assertion TWICE when it is dated on or after the latest assertion's day, as
    a save for today always is -- the stager's latest, which is then also the
    record governing the submitted day, and the door's after -- and THREE when
    it is dated BEFORE that day: the stager reads the submitted day's own
    record between them, because the latest is then a later record and a
    different fact.  An ``UNCHANGED`` save reads no after, so one fewer.

    "Governs today" is the account's latest owner-declared assertion
    (:func:`app.services.cash_ledger.governing_anchor`, the non-raising twin of
    :func:`~app.services.cash_ledger.resolve_anchor`, one query between them).
    It reads no clock and needs none: both write doors refuse a future day
    (:func:`app.services.anchor_service.resolve_observation_day`), so the latest
    assertion is the one that governs today.

    Attributes:
        outcome: Whether the door wrote (``COMMITTED``: the balance, or answers
            about a card's payments on the balance already there) or found the
            submission already governing with nothing to record and rolled back
            (``UNCHANGED``, ruling R-EQ).
        governing_before: The assertion that governed today BEFORE the write:
            the stager's read of the latest assertion
            (:attr:`~app.services.anchor_service.AnchorStageReport.latest`,
            ruling R-CC85), taken under the
            owner's lock and before anything was staged; ``None`` for an
            account carrying no assertion at all (fixture-only in production --
            ``account_service.create_account`` writes an opening).
        governing_after: The assertion that governs today AFTER the write, read
            under the same lock, before the commit releases it.  A back-dated
            write leaves it equal to :attr:`governing_before`, because an
            assertion for an earlier day does not govern today, and so does a
            save that recorded answers alone.  On
            ``UNCHANGED`` it IS :attr:`governing_before`, never re-read: nothing
            was written.  Never ``None``: whichever the outcome, an assertion
            now governs the submitted day, which is at or before today.
    """

    outcome: AnchorTrueUpOutcome
    governing_before: cash_ledger.AnchorPoint | None
    governing_after: cash_ledger.AnchorPoint


def apply_anchor_true_up(
    *,
    account: Account,
    new_balance: Decimal,
    observed_on: date | None = None,
    answers: Mapping[int, PaymentAnswer] = MappingProxyType({}),
) -> AnchorTrueUpReport:
    """Append a balance assertion for ``account`` and commit.

    **A card's balance asks about its unpaid payments in the same act**
    (ruling#6503, ruling#6516, task#6703): each one the balance could hold must
    be in *answers*, or nothing is saved and the refusal names them
    (:func:`app.services.transfer_service.record_payment_answers`).  Its answers
    are stored with the balance or not at all.  Typed again, the balance that
    stands takes the answers it lacks and is not stored twice.  **What must be
    asked is worked out before the balance is stored** (step#6682,
    :func:`_asked_of_a_card`), as the form's preview works it out.

    Stages the assertion via
    :func:`app.services.anchor_service.stage_anchor_true_up` and commits.  Returns
    an :class:`AnchorTrueUpReport` the caller translates into its rendered
    response.  *It re-based the account's posted anchor corrections in the
    stored ledger between the two until task#3076; the worked-out
    ledger reads the new assertion as it stands.*

    **It reports the assertion that governs today on both sides of the write,
    and reads both under the owner's lock** (ruling **R-CC79**, developer
    2026-09-23).  It reported only the outcome until then, so the route read
    the governing assertion before calling -- outside the lock -- and again
    after, which let two tabs saving at once show the wrong acknowledgement:
    the "before" figure it compared against could be one a concurrent save had
    already replaced.  **The before is the stager's read** (ruling **R-CC85**):
    :func:`app.services.anchor_service.stage_anchor_true_up` reads
    the latest assertion once for its own
    compare, under the lock the request's transaction already holds, and
    hands it back, so this door reads nothing before the write but, on a card,
    what must be asked (the stager
    took the lock itself until plan step ``balance:X-bn``).  The after-read
    precedes the commit that releases the lock.  Reads of the governing
    assertion per call: TWO for a save dated on
    or after the latest assertion's day, as a save for today always is (the
    stager's latest, which is then also the record governing the submitted
    day, and the after); THREE for one dated before that day (the stager
    reads the submitted day's record too).  An ``UNCHANGED`` submission wrote
    nothing, so its after IS its before and is not read at all.

    **The C-17 optimistic lock left this path at plan step X-f1c3c** (ruling
    R-EN), and the reason is that the path stopped writing the row the lock
    guarded.  ``version_id`` increments when the ORM UPDATEs ``accounts`` and
    on nothing else; once ruling R-EH deleted the anchor cache columns a
    true-up only INSERTs a history row, so ``StaleDataError`` became
    structurally unreachable here.  **Measured** against the dev database and
    rolled back: adding an ``AccountAnchorHistory`` row and flushing leaves
    ``version_id`` at 33, and the very next line writing
    ``current_anchor_balance`` takes it to 34.

    The step accepted what that means rather than working around it.  **An
    assertion history is append-only, so a second tab overwrites no
    ASSERTION**: two assertions of different balances are two facts, the
    later-observed one is current, and neither is lost -- verbatim the contract
    :func:`app.services.loan_anchor_service.apply_loan_anchor_true_up` has
    documented since Commit 16.  This makes the cash half the same shape rather
    than the exception.  Bumping
    ``version_id`` deliberately to keep the lock alive was rejected: a write to
    ``accounts`` whose only purpose is to keep a lock alive is a mechanism with
    no fact under it.

    **That is a property of ONE table in a transaction that mutated three, and
    a first version of this paragraph stated it as though it covered the whole
    call.**  *History since task#3076, which deleted the re-sync this
    paragraph is about; the call now writes the one table.*  The
    ``sync_account_anchor_postings_all_scenarios`` that stood below was a
    RECONCILE-TO-TARGET: it read what was posted, subtracted that from what the
    assertions said, and INSERTed the difference into ``budget.journal_entries``
    / ``budget.account_postings``.  Nothing about append-only makes a
    read-modify-write safe, and the deleted ``version_id`` UPDATE had been
    serialising it by accident -- it autoflushed and took a row lock before the
    walk.  Measured with the interleave forced at the reconcile's read: two
    concurrent true-ups on an account reconciled at ``$4,000.00`` both answer
    200, both assertions survive, the resolver returns one of them -- and the
    linked ledger settles at ``$1,000.00`` against a resolved ``$2,000.00``,
    with the trial balance still ``$0.00`` because the anchor-equity leg
    mirrors the error.  The serialisation was made EXPLICIT at plan step
    X-f1c3c, a per-owner advisory lock taken inside the sync; **since plan step
    ``balance:X-bn`` it is taken by every command transaction a signed-in
    request opens, before it reads any of the owner's data**
    (:mod:`app.db_transaction`), so every door into that same window (the
    settle self-heal, the pay-period resync) was covered before its first read
    and the sync took none of its own.  *This list also named "the direct
    anchor edit", the full account form's balance field, which plan step X-f1e
    deleted.*
    The waiting transaction re-reads under READ COMMITTED, which ruling `balance:R-GU`
    guarantees for a WRITER (its override is also ``READ ONLY``), so it saw
    the winner's postings and reconciled to the true merged target.
    *History until plan step ``balance:X-bn``, which deleted every acquisition
    this paragraph names:* **since plan step X-f1c4b the SAME lock was taken
    one layer up**, in
    :func:`app.services.anchor_service.stage_anchor_true_up`,
    because ruling R-EQ's
    compare-then-append is itself a read-modify-write.  Ruling R-CC79 took it
    once more, HERE, above a read of what governs today that this door then
    made; ruling R-CC85 moved that read into the stager, below the stager's own
    acquisition, and this door's acquisition went with it.  It was re-entrant
    and transaction-scoped, so the reconcile's repeat cost nothing and the
    after-read below still held it.  On THIS path it was also the transaction's
    first lock -- the route did only reads before calling (measured, statement
    by statement, by a neutral concurrency review) -- but that was a property
    of the route, not of the lock, and finding **N-193** stayed open for the
    settle paths regardless.

    **It touches no purchase and no bill, and that is ruling R-DH (d).**  It used to bulk-flip
    ``is_cleared`` on every entry dated on or before the server's today, which
    made "is this purchase already inside the balance the user just typed"
    an answer decided by the order two buttons were pressed.  The flag is
    gone; reconciliation is derived from each purchase's own recorded posting
    day.  Which outstanding purchases the statement actually showed is a
    separate step the route offers AFTER this commit succeeds
    (``reconcile_service.record_settled_days``) -- and it is deliberately not
    folded in here, because an UNCHANGED submission rolls this transaction
    back, so a reconciliation riding in it would be silently discarded while
    the UI reported a save.  A card's answers do ride in it, because the balance
    cannot be read right without them, and one recorded makes the save a write
    whether or not the balance was new.

    **The ``try`` / ``except IntegrityError`` around the re-sync left with the
    index** (ruling R-EQ, plan step X-f1c4b).  It existed to catch the F-103
    unique violation that the re-sync's autoflush surfaced and translate it into
    an outcome; with the decision made BEFORE anything is staged, an
    ``IntegrityError`` here is an unexpected constraint failure and its correct
    disposition is the 500 it now gets.

    Args:
        account: An attached :class:`Account` row.  Caller is
            responsible for the ownership check (route uses 404 for
            cross-owner access).
        new_balance: The validated :class:`Decimal` balance being asserted.
            Caller is responsible for constructing this from
            schema-validated form data via ``Decimal(str(...))``.
        observed_on: The civil day the balance is asserted TRUE for, or ``None``
            for the user's today.  Bounded HERE, by the shared
            :func:`app.services.anchor_service.resolve_observation_day`
            -- this function adds no rule of its
            own about the day and must not, or the two write doors would answer
            a back-dated submission differently.  It bounded it inside
            :func:`app.services.anchor_service.stage_anchor_true_up`
            until plan step X-f1e2; the resolve
            moved out to the doors so the account factory, which must refuse
            before it creates a row, does not make it the second application of
            a clock-dependent rule.
        answers: What the owner said of each unpaid payment the save asks about,
            by transfer id.  Empty for the first save of a balance, which finds
            out what must be asked, and for every account but a card.

    Returns:
        The :class:`AnchorTrueUpReport`: the outcome -- ``UNCHANGED`` when the
        submission matched the governing assertion and brought no new answer, in
        which case this
        function has rolled the session back and written nothing -- and the
        assertion governing today before and after the write, both read under
        the owner's lock.

    Raises:
        ValidationError: When *observed_on* is in the future or precedes the
            owner's recorded history
            (:func:`app.services.anchor_service.resolve_observation_day`).  Raised
            before anything is staged, so the session is clean; the owner's
            write lock the request's transaction already holds (plan step
            ``balance:X-bn``) is released when the request ends that
            transaction.  The route renders it as a designed 400 fragment.
        PaymentsUnanswered: On a card, when a payment it must ask about has no
            answer, one answered for has changed since the page was drawn, or an
            answer cannot be so.  The save is rolled back first, the balance with
            it, so a page drawn next shows the balance that still stands.
        AmortizingAccountAnchorError: When ``account`` is an amortizing
            loan (``account_type.has_amortization``).  A loan's balance
            is ledger-derived and asserted through
            :func:`app.services.loan_anchor_service.apply_loan_anchor_true_up`;
            the cash column must not become a second stored loan balance
            (B-15 / ruling D4).
            Raised BEFORE anything is staged, so the session is clean.
        IntegrityError: When the commit, or the after-read's autoflush of the
            staged assertion, trips a constraint (the posting re-sync's
            autoflush did, until task#3076).  No longer caught
            here -- ruling R-EQ made the only reachable one (the deleted
            unique index) impossible -- so it
            propagates as the 500 an unexpected DB-level failure deserves.
            Flask's teardown removes the session, which rolls the transaction
            back and releases the advisory lock.
    """
    acct_type = account.account_type
    if acct_type is not None and acct_type.has_amortization:
        raise AmortizingAccountAnchorError(
            f"account {account.id} is an amortizing loan; assert its "
            "balance through loan_anchor_service.apply_loan_anchor_true_up, "
            "never as a "
            "cash anchor"
        )

    # Bounded ONCE, here, before anything is staged (plan step X-f1e2); it was
    # above the lock too until plan step ``balance:X-bn``, which takes the lock
    # before the route runs.  The kind gate runs first so an
    # amortizing account is refused for what it IS before its day is judged.
    day = anchor_service.resolve_observation_day(account.user_id, observed_on)

    # Ruling R-CC85: the stager reads the latest assertion once, under the
    # owner's lock the request's transaction already holds, and hands it back
    # -- what governed today, read inside the same serialisation as the write,
    # so a concurrent save cannot land between it and the after-read below.
    # A card's questions are read first, under the same lock.
    asked = _asked_of_a_card(account, day.civil_day, new_balance)
    staging = anchor_service.stage_anchor_true_up(
        account=account, new_balance=new_balance, observed_on=day,
    )
    governing_before = staging.latest

    # The balance stands in the session now, new or the one already there, so an
    # answer can name it.  A refusal is rolled back HERE: what the caller draws
    # next would otherwise read the refused balance as the one that stands.
    try:
        answered = asked is not None and transfer_service.record_payment_answers(
            account, asked, answers,
        )
    except ValidationError:
        db.session.rollback()
        raise

    if not (staging.staged or answered):
        # Ruling R-EQ: the submission IS the governing assertion, so there is
        # nothing to append, and it brought no answer to record.  Roll back
        # rather than returning on an open transaction -- the transaction holds
        # the owner's write lock (taken before it read any of the owner's data,
        # plan step ``balance:X-bn``), and only a commit or a rollback
        # releases it.
        # Read the id BEFORE the rollback: afterwards the instance is expired
        # and touching an attribute opens a fresh transaction purely to recover
        # a value already in hand.
        account_id = account.id
        db.session.rollback()
        logger.info(
            "Anchor true-up for account %d asserts the balance that already "
            "stands; nothing written (idempotent success)",
            account_id,
        )
        # Nothing was written, so what governs today is what governed before:
        # reported, not re-read.  Never ``None`` here -- the stager declines
        # only when an assertion governs the submitted day, at or before today.
        return AnchorTrueUpReport(
            outcome=AnchorTrueUpOutcome.UNCHANGED,
            governing_before=governing_before,
            governing_after=governing_before,
        )

    # After the write and BEFORE the commit, because the commit releases the
    # lock: read after it, a second tab's save could already govern.  Its
    # query autoflushes the staged assertion, so it reads the write it follows.
    # (The stored ledger's anchor re-sync stood here until
    # task#3076; the worked-out ledger reads the assertion as it stands.)
    governing_after = cash_ledger.governing_anchor(account.id)
    db.session.commit()
    return AnchorTrueUpReport(
        outcome=AnchorTrueUpOutcome.COMMITTED,
        governing_before=governing_before,
        governing_after=governing_after,
    )


def _asked_of_a_card(
    account: Account, read_on: date, balance: Decimal,
) -> PaymentsAsked | None:
    """Return what a card's save must ask, read before the balance is stored.

    **Before, because a payment the card works out changes with the balance**
    (step#6682).  $800.00 owed, all of it sent, and $0.00 typed: the payment asked
    $800.00, which is what the owner may have sent, and asks $0.00 once the balance
    stands.

    Args:
        account: The account the balance is typed for.
        read_on: The day it is typed for.
        balance: The held balance typed.

    Returns:
        The :class:`~app.services.transfer_service.PaymentsAsked`, or ``None`` for any
        account but a card.  Checking's records are never read here: the walk they need is
        the whole account's, and its save asks nothing.
    """
    if not is_revolving(account):
        return None
    # A pass of its own, for a save that writes after it (the developer's ruling of
    # 2026-08-16): nothing below the write reads it.
    ctx = BalanceContext.build(account.user_id)
    records = records_balance_at(account, ctx, read_on)
    return transfer_service.payments_asked(
        account, read_on, balance, records.balance, ctx,
    )
