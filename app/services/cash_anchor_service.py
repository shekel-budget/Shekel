"""
Shekel Budget App -- Cash Anchor Service

The one door a person asserts a cash or card balance through
(:func:`apply_anchor_true_up`), behind every screen that shows one.  In one
transaction it appends the assertion (:mod:`app.services.anchor_service`, the one
writer of the table and the home of the rules every assertion answers) and, on a
card, records what he ticked as posted
(:func:`app.services.reconcile_service.record_reconciliation`) and what he said of each
unpaid payment that balance could hold
(:func:`app.services.transfer_service.record_payment_answers`, ruling#6503): all of it,
or none (**ruling#7208**).

**What a card's save asks about a payment turns on the ticks** (step#7183): a purchase
not ticked is on top of the balance typed, and can hide a payment sent.  So the balance
and the ticks are staged first, and the question is read from what then stands.
:func:`what_a_card_is_asked` stages and reads the same, for a page to show before he
saves, and takes it all back; :func:`what_a_card_has_to_tell` does so for the window the
form opens, with what there is to tick.  A tick or an import made after the balance was
saved can bring up a payment too, and :func:`answer_for_the_last_balance` records what he
then says of it on the card's page.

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
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.services import (
    anchor_service,
    cash_ledger,
    reconcile_service,
    transfer_service,
)
from app.services.account_projection import is_revolving
from app.services.anchor_service import AnchorTrueUpOutcome, ObservationDay
from app.services.balance_at import (
    BalanceContext,
    RecordsBalance,
    records_balance_at,
    set_by_the_bank,
)
from app.services.transfer_service import (
    BalanceAnswer,
    PaymentAnswer,
    PaymentsAsked,
    PaymentsUnanswered,
)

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
class Ticked:
    """What he said a card's list shows, as he typed the balance it is of.

    Attributes:
        ticks: What he ticked as posted.
        left_out: The payments already marked Paid that he unticked, by transfer id: this
            balance does not hold them (**ruling#5128**).
    """

    ticks: reconcile_service.Ticks
    left_out: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Told:
    """Everything he said about a balance typed for a card, as he saved it.

    Attributes:
        ticked: What he ticked and unticked on the card's list, or ``None`` where he was
            shown none.
        answers: What he said of each unpaid payment the save asks about, by transfer id.
    """

    ticked: Ticked | None = None
    answers: Mapping[int, PaymentAnswer] = MappingProxyType({})


@dataclass(frozen=True)
class CardHasToTell:
    """What there is to tick and answer about a balance typed for a card, none of it stored.

    Attributes:
        asked: What saving it would ask of the card's unpaid payments, nothing ticked.
        to_tick: What the card's statement could show as posted by then, less the payments
            planned into the card, which :attr:`asked` is about.  Empty on a balance for a
            day before the card's last one, whose list is that later balance's.
        marked: The payments into the card already marked Paid (**ruling#5128**), none on
            such a balance.
        ticks_open_on: The first day whose balance can be ticked, where this one's cannot
            be (:attr:`~app.services.reconcile_service.Statement.ticks_open_on`).
    """

    asked: PaymentsAsked
    to_tick: reconcile_service.OutstandingSet
    marked: reconcile_service.MarkedPayments
    ticks_open_on: date | None

    @property
    def lists_something(self) -> bool:
        """Return whether there is anything to tick, or to untick."""
        return not self.to_tick.is_empty or bool(self.marked.held)


class CardNotToldYet(Exception):
    """A card's balance was not saved: there is something to tick or answer about it first.

    Attributes:
        has_to_tell: What there is.
    """

    def __init__(self, has_to_tell: CardHasToTell) -> None:
        """Keep what a page draws from."""
        super().__init__("a card's balance has something to tick or answer first")
        self.has_to_tell = has_to_tell


@dataclass(frozen=True)
class CardAsked:
    """What saving a balance typed for a card would ask, with nothing stored.

    Attributes:
        asked: What it would ask of the card's unpaid payments.
        records: What the card's records come to on the balance's day, what he ticked
            counted in.
        by_the_bank: What the day would be set to by the bank's file in place of the balance
            (:func:`~app.services.balance_at.set_by_the_bank`, step#7917), or ``None``.
    """

    asked: PaymentsAsked
    records: RecordsBalance
    by_the_bank: Decimal | None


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
    (:func:`app.services.anchor_service.observation_day_for`), so the latest
    assertion is the one that governs today.

    Attributes:
        outcome: Whether the door wrote (``COMMITTED``: the balance, or ticks or answers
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
        not_waiting: How many of a card's ticks were on something no longer waiting for
            one, ticked or matched elsewhere since the page was drawn: left as it is,
            and for the page to say.
        items_changed: Whether a card's ticks or answers were recorded with the balance, so
            a page that draws those purchases and payments must draw them again.
    """

    outcome: AnchorTrueUpOutcome
    governing_before: cash_ledger.AnchorPoint | None
    governing_after: cash_ledger.AnchorPoint
    not_waiting: int = 0
    items_changed: bool = False


def apply_anchor_true_up(
    *,
    account: Account,
    new_balance: Decimal,
    observed_on: date | None = None,
    told: Told = Told(),
    tell_first: bool = False,
) -> AnchorTrueUpReport:
    """Append a balance assertion for ``account`` and commit.

    **A card's balance asks about its unpaid payments in the same act**
    (ruling#6503, ruling#6516, task#6703): each one the balance could hold must
    be answered in *told*, or nothing is saved and the refusal names them
    (:func:`app.services.transfer_service.record_payment_answers`).  Its answers
    are stored with the balance or not at all, and so is what he ticked
    (**ruling#7208**).  Typed again, the balance that
    stands takes the ticks and answers it lacks and is not stored twice.  **What must be
    asked is read once the balance and the ticks are staged** (step#7183,
    :func:`_record_what_he_said`).  *It was read before the balance was stored until then
    (step#6682), when a payment the card works out was asked about at what it asks now.*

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
    hands it back, so this door reads nothing before the write (the stager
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

    **It touches no purchase and no bill he did not tick, and that is ruling R-DH (d).**
    It used to bulk-flip ``is_cleared`` on every entry dated on or before the server's
    today, which made "is this purchase already inside the balance the user just typed"
    an answer decided by the order two buttons were pressed.  The flag is gone;
    reconciliation is derived from each purchase's own recorded posting day.  On checking
    which purchases the statement showed is asked after this commit succeeds
    (:func:`app.services.reconcile_service.record_reconciliation`, by its own request).
    **On a card his ticks ride in this act**, because what must be asked turns on them
    (**ruling#7208**).  One recorded makes the save a write whether or not the balance was
    new, so an ``UNCHANGED`` save, which rolls back, never discards one.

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
            :func:`app.services.anchor_service.observation_day_for`
            -- this function adds no rule of its
            own about the day and must not, or the two write doors would answer
            a back-dated submission differently.  It bounded it inside
            :func:`app.services.anchor_service.stage_anchor_true_up`
            until plan step X-f1e2; the resolve
            moved out to the doors so the account factory, which must refuse
            before it creates a row, does not make it the second application of
            a clock-dependent rule.
        told: What the owner said about a card's balance.  Nothing for the first save of
            one, which finds out what must be asked, and for every account but a card.
        tell_first: Whether the balance comes from a form that has shown him nothing yet:
            a card's is then saved only where there is nothing to tick or answer about it.

    Returns:
        The :class:`AnchorTrueUpReport`: the outcome -- ``UNCHANGED`` when the
        submission matched the governing assertion and brought no new answer, in
        which case this
        function has rolled the session back and written nothing -- and the
        assertion governing today before and after the write, both read under
        the owner's lock.

    Raises:
        CardNotToldYet: *tell_first*, and there is something to tick or answer.  Rolled back
            first, as every refusal below is.
        ValidationError: A tick is refused, as
            :func:`app.services.reconcile_service.record_reconciliation` says, the save
            rolled back first.  And when *observed_on* is in the future or precedes the
            owner's recorded history
            (:func:`app.services.anchor_service.observation_day_for`).  Raised
            before anything is staged, so the session is clean; the owner's
            write lock the request's transaction already holds (plan step
            ``balance:X-bn``) is released when the request ends that
            transaction.  The route renders it as a designed 400 fragment.
        PaymentsUnanswered: On a card, when a payment it must ask about has no
            answer, one answered for has changed since the page was drawn, or an
            answer cannot be so.  The save is rolled back first, the balance and the
            ticks with it, so a page drawn next shows what still stands.
        StaleDataError: Something he ticked was changed by another save as this one wrote
            it.  Rolled back first, too.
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
    day = anchor_service.observation_day_for(account, observed_on)

    # Ruling R-CC85: the stager reads the latest assertion once, under the
    # owner's lock the request's transaction already holds, and hands it back
    # -- what governed today, read inside the same serialisation as the write,
    # so a concurrent save cannot land between it and the after-read below.
    staging = anchor_service.stage_anchor_true_up(
        account=account, new_balance=new_balance, observed_on=day,
    )
    governing_before = staging.latest

    # The balance stands in the session now, new or the one already there, so a tick
    # and an answer can name it.  A refusal is rolled back HERE: what the caller draws
    # next would otherwise read the refused balance as the one that stands.
    # The id is read BEFORE any rollback: afterwards the instance is expired, and touching
    # an attribute opens a fresh transaction, or raises where the write itself was refused.
    account_id = account.id
    try:
        if tell_first and is_revolving(account):
            has_to_tell = _has_to_tell(account, day.civil_day)
            if has_to_tell.lists_something or has_to_tell.asked.asks({}):
                raise CardNotToldYet(has_to_tell)
            landed, recorded = 0, False
        else:
            landed, recorded = _record_what_he_said(account, day.civil_day, told)
    except (CardNotToldYet, ValidationError, StaleDataError):
        db.session.rollback()
        logger.info(
            "Anchor true-up for account %d was refused; nothing written", account_id,
        )
        raise

    if not (staging.staged or recorded):
        # Ruling R-EQ: the submission IS the governing assertion, so there is
        # nothing to append, and it brought no tick or answer to record.  Roll back
        # rather than returning on an open transaction -- the transaction holds
        # the owner's write lock (taken before it read any of the owner's data,
        # plan step ``balance:X-bn``), and only a commit or a rollback
        # releases it.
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
            not_waiting=_ticks_of(told.ticked) - landed,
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
        not_waiting=_ticks_of(told.ticked) - landed,
        items_changed=recorded,
    )


def answer_for_the_last_balance(
    card: Account, balance_id: int | None, answers: Mapping[int, PaymentAnswer],
) -> None:
    """Record what he said of the payments *card*'s last balance still asks about, and commit.

    The answers of the balance's own save (:func:`apply_anchor_true_up`), given after it.
    **It types no balance**: saving the page's figure again would put an old one back over
    another typed since for the same day.

    Args:
        card: The card.  Caller owns the ownership check.
        balance_id: The balance the page asked about, or ``None`` where it named none.
        answers: What he said, by transfer id.  Sent twice, the second records nothing.

    Raises:
        PaymentsUnanswered: As
            :func:`app.services.transfer_service.record_answers_left`.  Rolled back first.
    """
    account_id = card.id
    try:
        transfer_service.record_answers_left(
            card, balance_id, answers, BalanceContext.build(card.user_id),
        )
    except PaymentsUnanswered:
        db.session.rollback()
        logger.info(
            "Answers about account %d's last balance were refused; nothing written",
            account_id,
        )
        raise
    db.session.commit()


def what_a_card_is_asked(
    card: Account, balance: Decimal, read_on: ObservationDay, ticked: Ticked | None = None,
) -> CardAsked:
    """Return what saving *balance* for *card* would ask, storing nothing.

    **The save's own steps, taken back** (step#7183): a page that worked the question out
    in some other way could show him one the save does not ask.  It ends the session's
    transaction, so what the caller holds is read again.

    Args:
        card: The card.  Caller owns the ownership check.
        balance: The held balance typed.
        read_on: The day it is typed for.
        ticked: What he ticked and unticked so far, or ``None``.

    Returns:
        The :class:`CardAsked`.

    Raises:
        ValidationError: A tick is refused.
        StaleDataError: As :func:`apply_anchor_true_up`.
    """
    with _taken_back(card, balance, read_on):
        _record_the_ticks(card, read_on.civil_day, ticked)
        ctx = BalanceContext.build(card.user_id)
        return CardAsked(
            asked=transfer_service.payments_asked(card, read_on.civil_day, ctx),
            records=records_balance_at(card, ctx, read_on.civil_day),
            by_the_bank=set_by_the_bank(card, ctx, read_on.civil_day),
        )


def what_a_card_has_to_tell(
    card: Account, balance: Decimal, read_on: ObservationDay,
) -> CardHasToTell:
    """Return what there is to tick and answer about *balance*, storing nothing.

    What a save told to ``tell_first`` refuses with (:class:`CardNotToldYet`), for a window
    drawn again once a tick was refused.  It ends the session's transaction, as
    :func:`what_a_card_is_asked` does.

    Args:
        card: The card.  Caller owns the ownership check.
        balance: The held balance typed.
        read_on: The day it is typed for.

    Returns:
        The :class:`CardHasToTell`.
    """
    with _taken_back(card, balance, read_on):
        return _has_to_tell(card, read_on.civil_day)


@contextmanager
def _taken_back(card: Account, balance: Decimal, read_on: ObservationDay) -> Iterator[None]:
    """Hold *balance* staged for *card* on *read_on* for the block, then roll it all back.

    Args:
        card: The card.
        balance: The held balance typed.
        read_on: The day it is typed for.
    """
    account_id = card.id
    try:
        anchor_service.stage_anchor_true_up(
            account=card, new_balance=balance, observed_on=read_on,
        )
        yield
    finally:
        db.session.rollback()
        # Said, because the staging and the ticks logged themselves as done.
        logger.info(
            "What saving a balance for account %d would ask was read; nothing written",
            account_id,
        )


def _has_to_tell(card: Account, read_on: date) -> CardHasToTell:
    """Return what there is to tick and answer about the balance staged for *read_on*.

    Args:
        card: The card, its balance staged.
        read_on: The day the balance is typed for.
    """
    ctx = BalanceContext.build(card.user_id)
    asked = transfer_service.payments_asked(card, read_on, ctx)
    typed = cash_ledger.governing_anchor_on(card.id, read_on)
    if typed != cash_ledger.governing_anchor(card.id):
        return CardHasToTell(
            asked=asked, to_tick=reconcile_service.OutstandingSet.empty(),
            marked=reconcile_service.MarkedPayments(), ticks_open_on=None,
        )
    statement = reconcile_service.Statement(
        ctx.calendar(), card.id, typed, ctx.scenario_id,
    )
    return CardHasToTell(
        asked=asked,
        to_tick=reconcile_service.outstanding_set(statement, ctx, payments_in=False),
        marked=reconcile_service.marked_payments(statement),
        ticks_open_on=statement.ticks_open_on,
    )


def _record_what_he_said(
    account: Account, read_on: date, told: Told,
) -> "tuple[int, bool]":
    """Record what was ticked and answered with a card's balance, once it is staged.

    Args:
        account: The account the balance is typed for.
        read_on: The day it is typed for.
        told: As :func:`apply_anchor_true_up`.

    Returns:
        How many ticks landed, and whether anything was recorded.  ``(0, False)`` for any
        account but a card: checking's records are never read here, since the walk they
        need is the whole account's, and its save asks nothing.

    Raises:
        ValidationError: As :func:`apply_anchor_true_up`.
        StaleDataError: As :func:`apply_anchor_true_up`.
    """
    if not is_revolving(account):
        return 0, False
    landed = _record_the_ticks(account, read_on, told.ticked)
    # A pass of its own, opened after the writes it reads (the developer's ruling of
    # 2026-08-16).
    asked = transfer_service.payments_asked(
        account, read_on, BalanceContext.build(account.user_id),
    )
    answered = transfer_service.record_payment_answers(account, asked, told.answers)
    left_out = told.ticked is not None and bool(told.ticked.left_out)
    return landed, bool(landed) or left_out or answered


def _record_the_ticks(card: Account, read_on: date, ticked: Ticked | None) -> int:
    """Record what he ticked and unticked on the balance typed for *card* for *read_on*.

    Args:
        card: The card, its balance staged.
        read_on: The day the balance is typed for.
        ticked: What he ticked and unticked, or ``None``.

    Returns:
        How many of the ticks landed.

    Raises:
        ValidationError: As
            :func:`app.services.reconcile_service.record_reconciliation`.
        StaleDataError: As :func:`apply_anchor_true_up`.
    """
    if ticked is None:
        return 0
    ctx = BalanceContext.build(card.user_id)
    typed = cash_ledger.governing_anchor_on(card.id, read_on)
    return reconcile_service.record_reconciliation(
        reconcile_service.Statement(ctx.calendar(), card.id, typed, ctx.scenario_id),
        ticked.ticks,
        balance_answers={
            transfer_id: BalanceAnswer(typed.anchor_id, already_in=False)
            for transfer_id in ticked.left_out
        },
    )


def _ticks_of(ticked: Ticked | None) -> int:
    """Return how many ticks *ticked* holds, none where he was shown no list."""
    return 0 if ticked is None else ticked.ticks.count
