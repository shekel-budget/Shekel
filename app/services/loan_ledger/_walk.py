"""The loan walk: ONE running-balance replay over ONE event stream -- FACTS.

The single chronological walk a loan's whole architecture derives from.  It
seeds the balance at zero and folds the loan's three kinds of fact
(:mod:`._events`) through the ONE replay (:mod:`._replay`): each accrual period
CHARGES the loan, each settled payment's cash ALLOCATES against what stands, and
each anchor RESETS the balance -- so the loan's opening, every true-up, and every
payment split come from ONE running balance and can never disagree on the balance
interest accrued on, the way three independent walks could.

**The walk yields FACTS, not a balance-at-T.**  Its output is a
:class:`LoanLedgerWalk` -- one :class:`~._replay.PaymentOutcome` per payment
and one :class:`LoanAnchorCorrection` per anchor, in CONTRACT-time order.
Turning those facts into "what is owed on date D" is the FOLD -- re-key each event
by the date it becomes VISIBLE (:func:`dated_deltas`, here since plan step E1a
because BOTH sides consumed it), then prefix-sum the paydowns -- and the prefix-sum
lives in the balance seam (:mod:`app.services.balance_at._fold`) as of plan step
**D-fold**, not here.  A consumer holding a walk therefore cannot reach a balance
from a public leaf name, which is why the walk needs no fence (the sampling that
would turn the dated facts into money is seam-private).

**Two consumers, one walk.**  The worked-out ledger
(:mod:`app.services.ledger_lines`) projects this walk into the balanced
corrections it books on the general ledger; the seam's read pass folds it into
a balance at a date.  The walk is the leaf both depend on, which is what makes
the ledger's loan lines a re-derivable projection of the loan's facts rather
than a second opinion about them.  The stored ledger's posting writer
(``loan_posting_service``) projected it too, until plan task plan#3133 deleted
it.

**Takes no as-of, and reads no clock**: it walks the loan's FACTS and records
every one of them, whatever their date.  Its output is therefore a function of
the loan's data ALONE -- which is what makes it re-derivable -- and deciding
which facts have HAPPENED as of a date belongs to a reader (the seam's fold).  The
account walk (:func:`app.services.cash_ledger.walk_cash_ledger`, which
:func:`app.services.ledger_lines._account_walk.account_corrections` frames) has
taken no as-of since Step 3; the loan half caught up at step A3 (``4e46a0a8``).

**The same walk carries the loan's PROJECTIONS when the seam appends them**
(plan step **recurrence:R16-c-1**, ruling **R-R90**): :func:`replay_loan_stream`
is the pure replay over any :class:`~._stream.LoanEventStream`, and a stream
holding the forward plan's payments behind the recorded facts yields the loan's
WHOLE timeline from one seed, the origination.  Nothing above changes for the
posted ledger -- :func:`walk_loan_ledger` builds no projection, so its walk is
still the facts alone -- and a projection cannot alter a recorded payment's
split, because the replay never places one ahead of a fact
(:func:`._stream.projection_boundary`).

Reads the loan's rows; no writes, no commit.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.models.loan_params import LoanParams
from app.services import loan_loaders
from app.services.loan_loaders import LoanAnchorFact, LoanRecords

from ._calendars import NO_TERMS_STREAM, LoanCalendars, build_loan_calendar
from ._events import loan_event_stream
from ._replay import PaymentOutcome, replay_loan_events
from ._stream import LoanCashEvent, LoanEventStream, with_contract_charges
from ._visible import anchor_visible_on

_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class LoanAnchorCorrection:
    """One anchor's genesis balance correction: an opening or a true-up.

    The per-anchor result of the fold's walk (:func:`walk_loan_ledger`).  Every
    anchor a loan carries -- the one opening and any ``user_trueup`` events --
    drives the running balance to the anchor's verified value at the anchor's
    date, and the walk amortizes forward from there.  The ledger turns each of
    these into a balanced correction
    (:func:`app.services.ledger_lines.anchor_correction_lines`): the opening
    anchor's is the loan's OPENING (its ``owed_before`` is zero, so it books
    ``-original_principal`` onto the loan and ``+original_principal`` onto the
    loan's opening-equity account); a ``user_trueup`` anchor's is the TRUE-UP,
    the jump from the walked balance to the verified one, booked on top of every
    line before it.

    The correction's loan-linked leg is ``owed_before - anchor_balance`` (its
    equity leg the negative), so the two sum to zero and the ledger's implied
    ``owed`` moves from ``owed_before`` to ``anchor_balance``.  A correction whose
    ``owed_before`` already equals the anchor balance (a true-up that matches the
    walked balance) books nothing.

    Attributes:
        anchor: The :class:`~app.services.loan_loaders.LoanAnchorFact` this
            correction books for -- supplies ``anchor_balance`` (the verified
            value the balance resets to), ``anchor_date`` (the correction's civil
            entry date), ``is_opening`` (origination vs. user-trueup, which tags
            the leg and journal-entry kinds), and ``account_id``.
        owed_before: The walk's running balance JUST BEFORE this anchor resets it
            -- ``Decimal("0.00")`` for the opening anchor (always the first
            event), the amortized balance carried down from the prior anchor for a
            user-trueup.  The linked-ledger correction is
            ``owed_before - anchor_balance``.
    """

    anchor: LoanAnchorFact
    owed_before: Decimal


@dataclass(frozen=True)
class LoanLedgerWalk:
    """A loan's full walk output for one scenario: every split, every correction.

    The complete output of the single chronological running-balance walk
    (:func:`replay_loan_stream`): the per-payment outcomes AND the per-anchor
    corrections, both in chronological order, sharing ONE running balance so the
    opening, every true-up, and every payment split are guaranteed mutually
    consistent.

    Carries no as-of, because the walk takes none: it is the loan's stream
    replayed, whole, and a reader bounds it to a date by each event's
    ``visible_on`` (see :func:`walk_loan_ledger`).  **Since plan step
    recurrence:R16-c-1 the stream may carry the loan's PROJECTIONS behind its
    recorded facts** (:attr:`~._stream.LoanEventStream.projections`), and this
    is then the loan's whole timeline -- the posted ledger's walk holds the
    facts alone; the seam's holds facts and plan -- and a reader that wants one
    half takes :attr:`settled_splits` or :attr:`projected_splits`.

    Attributes:
        payment_splits: One :class:`~._replay.PaymentOutcome` per payment the
            stream carried -- every settled payment, including one whose pay
            period has not yet begun (settlement is the confirming event; the
            readers' period bound governs display), then the projections,
            through the one that pays the loan off -- chronological in walk
            order.
        anchor_corrections: One :class:`LoanAnchorCorrection` per anchor the loan
            carries (its opening + every user-trueup), whatever its date,
            chronological.  A reader that shows them applies its own display
            bound.
        stream: The :class:`~._stream.LoanEventStream` this walk replayed.
            Carried so a caller holding the walk can replay the SAME events
            again under a what-if (:func:`replay_loan_stream` with an extra) or
            append projections to a copy of it, without loading the loan's rows
            a second time.
    """

    payment_splits: list[PaymentOutcome]
    anchor_corrections: list[LoanAnchorCorrection]
    stream: LoanEventStream

    @property
    def settled_splits(self) -> list[PaymentOutcome]:
        """The outcomes of the RECORDED payments -- the ledger's half."""
        return [
            outcome for outcome in self.payment_splits
            if not outcome.is_projected
        ]

    @property
    def projected_splits(self) -> list[PaymentOutcome]:
        """The outcomes of the payments that have NOT happened -- the plan's half.

        They end with the one that pays the loan off (:attr:`payoff`) when the
        plan clears it, and there is none for a loan its recorded facts have
        closed: the replay walks no projection on a loan owing nothing
        (:func:`._replay.replay_loan_events`, finding **REC-539**).
        """
        return [
            outcome for outcome in self.payment_splits if outcome.is_projected
        ]

    @property
    def payoff(self) -> PaymentOutcome | None:
        """The projected payment that pays the loan off, or ``None``.

        ``None`` for a loan its recorded facts have already closed, which has
        no payment left to make, and for a plan that never clears the loan;
        what the loan owes at the read tells the two apart.
        """
        return next(
            (
                outcome for outcome in self.payment_splits
                if outcome.is_projected_payoff
            ),
            None,
        )

    @property
    def last_settled_charge_date(self) -> date | None:
        """The latest installment a RECORDED payment faced the charge of, or ``None``.

        The day the loan's escrow history is settled through (plan step
        recurrence:R16-f, ruling **plan#3990**, finding **REC-544**).  Each
        installment's escrow is the one in effect on its own date
        (:func:`._charges.installment_charge`), and a recorded payment clears
        only installments charged on or before the one it faced
        (:attr:`~._replay.PaymentOutcome.charge_date`).  So an escrow version
        taking effect after this day is read by no recorded payment's split,
        and one on or before it can be.

        It is the payment's own due date only for a payment due on the loan's
        contractual day: one due Mar 10 on a loan due the 22nd faced the Feb
        22 charge.  ``None`` when no recorded payment faced a charge, either
        because none is recorded or because each was due before the loan's
        first installment (ruling R-C's early extra).
        """
        return max(
            (
                outcome.charge_date for outcome in self.settled_splits
                if outcome.charge_date is not None
            ),
            default=None,
        )


def replay_loan_stream(
    stream: LoanEventStream, extra_per_period: Decimal = _ZERO_MONEY,
) -> LoanLedgerWalk:
    """Replay a loan's event stream into its walk: every split, every correction.

    The ONE walk, pure: it hands *stream* to
    :func:`._replay.replay_loan_events` -- the ONE rule, seeded at zero because a
    loan's first event is always its opening assertion -- and maps each reset's
    outcome onto the :class:`LoanAnchorCorrection` the ledger books.  The
    payment outcomes are read as the replay produced them; the per-field copy
    the walk used to make of each (``LoanPaymentSplit``) was a second home for
    the allocation's value and is deleted at plan step recurrence:R16-c-1.

    **Each payment's accrual-period charge comes off its own outcome**, because
    the replay already knows which charge stood over it.  Re-deriving that pairing
    here -- by matching an installment slot between charge and payment, which is
    how this was first built -- states a SECOND association rule that agrees with
    the replay's only by construction.  An adversarial review measured that, and
    the remedy was to return the association rather than recompute it.

    Public since plan step recurrence:R16-c-1, when the seam's forward readers
    stopped running a replay of their own: they take a walk holding the loan's
    facts AND its projections, and a what-if re-runs this over the same
    ``walk.stream`` with the extra.

    Args:
        stream: The loan's :class:`._stream.LoanEventStream`
            (:func:`._events.loan_event_stream`, with or without projections).
        extra_per_period: The hypothetical per-period extra the replay takes;
            ``0.00`` -- the default -- walks the stream as it stands.

    Returns:
        The :class:`LoanLedgerWalk`.
    """
    replay = replay_loan_events(
        _ZERO_MONEY, stream, extra_per_period=extra_per_period,
    )
    return LoanLedgerWalk(
        payment_splits=replay.payments,
        anchor_corrections=[
            LoanAnchorCorrection(
                anchor=outcome.event.source,
                owed_before=outcome.balance_before,
            )
            for outcome in replay.resets
        ],
        stream=stream,
    )


@dataclass(frozen=True)
class LoanRecordAsOf:
    """A loan's record parted by the day a read pass reads on.

    Every settled payment of the loan is in exactly one half, because one
    test decides both (:func:`load_loan_record_as_of`; finding **REC-529**):
    a fact the pass folds, or a payment still ahead of it, which its forward
    plan takes (``balance_at._plan.loan_plan``) and folds unless the latest
    balance the pass has seen already covers it (ruling **R-R72**).

    Attributes:
        seen: The facts visible by the day, as the stream the pass's walk
            replays.
        unseen_payments: The settled payments whose visible day is after it,
            in the record's own order.  To a read on that day they have not
            happened, so each is a PLANNED payment of the loan.  An assertion
            dated after the day is in neither half: it is an observation
            nobody had made, and a plan holds payments.
    """

    seen: LoanEventStream
    unseen_payments: Sequence[LoanCashEvent]


def load_loan_record_as_of(
    loan_account_id: int,
    scenario_id: int,
    terms: LoanCalendars,
    *,
    visible_by: date,
) -> LoanRecordAsOf:
    """Load a loan's record, parted into what a read on a day has seen and what it has not.

    The seam's per-pass load, public since plan step
    recurrence:R16-c-1 so the pass's walk can take the facts VISIBLE by its
    ``as_of`` (ruling **R-R91**) and replay them.

    **Both halves come off ONE test** (plan step recurrence:R16-f, finding
    **REC-529**).  It returned the visible facts alone, as
    ``load_loan_stream``, and the plan took the payments still Projected: so
    a payment settled after the pass's day was in neither, the walk having
    not seen it and its row being settled, and the pass read the loan as
    never paid that installment.  The payments the test leaves out are
    returned beside the facts now, for the plan to fold.

    It was
    :func:`walk_loan_ledger`'s load half too, with no bound, until plan task
    plan#2649 moved the ledger's walk onto the one load of every loan's
    records (:func:`_ledger_walks`), which takes every fact.  Nothing here
    reads the clock.

    **It parts the pass's one load of the loan's record** (plan step
    recurrence:R16-f): the record whole
    (:meth:`._calendars.LoanCalendars.recorded_stream_of`) is what a
    derive-mode payment's last installment is priced on (ruling plan#3980),
    so the pass loads it once and both readers take it, this one parted.
    The bound is applied to the stream's own events, which carry the very
    days the load filtered by before: a payment's ``visible_on`` is the
    :func:`._visible.payment_visible_on` the load read, and an assertion's
    ``on_date`` is the anchor's date.  The charges are then re-composed
    through the last event that enters, as the load composed them.  It
    filtered the rows as it loaded them until that step
    (``_events.confirmed_shadows_through``, deleted with it).

    **The visibility bound, stated once.**  A payment enters iff it is
    visible by *visible_by* -- its SETTLED day, the one clock, or a ``$0.00``
    close's installment (:func:`._visible.payment_visible_on`, the day the
    balance readers count it as confirmed from) -- and an assertion iff its
    own date has arrived (:func:`._visible.anchor_visible_on`), EXCEPT the
    opening,
    which always enters: a loan's origination assertion is a term of the
    note -- the balance it will owe the day it closes, synthesized from the
    immutable params -- not an observation made on a day, and a loan
    configured to close next month projects its debt from it today.  That is
    the fork the retired forward seed made ("the fold correctly reports
    ``0.00`` owed; the projection still has to know what it will owe the day
    it closes"): the opening enters the stream, the fold still reads ``0.00``
    before its date (its correction is keyed at that date), and the
    projection behind it starts from it.  A fact dated after *visible_by*
    has not happened for that pass, so a pass pinned to an earlier day
    answers what the loan looked like on that day rather than what was
    recorded after it (plan step ``recurrence:R7d-h``: the pass decides which
    crossing answers).  The charge calendar is the contract's through the
    last fact that enters (:func:`._stream.with_contract_charges`, ruling
    R-R100), so the FACTS leave a later payment's installment charged and
    unpaid, or uncharged when it falls past them; the pass's timeline, which
    plans that payment, charges and pays it.  For a pass whose
    ``as_of`` is on or after every recorded fact the unseen half is empty and
    ``seen`` is the ledger's own stream.  Every production pass is one (ruling
    R-EJ refuses a future settle day; the anchor doors bound their date) but
    for a ``$0.00`` close stated before the installment it skips: it stores
    no settle day and enters from that installment (ruling R-R107), so a
    pass before it holds it as a planned payment of nothing.

    **"Every production pass" is a CENSUS, not a construction** (2026-09-30,
    plan step recurrence:R16-c-2's ruling R-R117): this function's one caller
    is the seam's per-pass record (``BalanceContext.loan_record``, parted at
    the pass's ``as_of``; :func:`walk_loan_ledger` was the other, with no
    bound, until plan task plan#2649), and every production pass is built at
    today.  The census rests on what no code
    enforces: ``BalanceContext.build`` accepts any ``as_of``; the tax report's
    display-timezone today equals the server's only while production pins its
    timezone; and a write request built just before midnight could meet a
    tracking start committed just after it (untraced).

    It matters beyond the balance.  A pass pinned BEFORE a loan's first
    tracking start does not see that start, so a payment due before the start
    whose money moved before the pass's day splits there as it did before
    R-R117 (every unrecorded month since origination), while the ledger's
    walk splits it by R-R117.  Such a payment needs money that moved before
    the start, which the tracking-start doors refuse when they write it
    (rulings R-R114, R-R115); it arises only from a settle day moved or
    recorded earlier than the start after the start was written, or from a
    row held before those refusals existed.

    **The loan's params, calendar and record come from the caller's pass**
    (:class:`._calendars.LoanCalendars`, plan step recurrence:R25), so a pass
    that also prices the loan's payments reads the SAME calendar its charges
    are built from (ruling **R-R105**), and the same load of its facts.

    Args:
        loan_account_id: The loan account whose facts to load.
        scenario_id: The budget scenario the payments live in.
        terms: The read pass's :class:`._calendars.LoanCalendars`.
        visible_by: The day the pass reads on.

    Returns:
        The loan's :class:`LoanRecordAsOf` on *visible_by*.  Both halves are
        EMPTY (no charge, no payment, no reset) when the loan has no
        :class:`~app.models.loan_params.LoanParams`, the N1 guard; a
        configured loan has always seen at least its origination assertion,
        which is synthesized.
    """
    recorded = terms.recorded_stream_of(loan_account_id, scenario_id)
    if recorded.calendar is None:
        # Not a configured loan yet (e.g. a payment settled before its
        # LoanParams was created); nothing to walk until it is resolvable.
        return LoanRecordAsOf(seen=recorded, unseen_payments=())
    # A ``$0.00`` close's ``visible_on`` is the installment it skips (ruling
    # R-BAL139), its interval's on the record's calendar (ruling R-R107),
    # worked out when the record was mapped.
    seen: list[LoanCashEvent] = []
    unseen: list[LoanCashEvent] = []
    for payment in recorded.payments:
        (seen if payment.visible_on <= visible_by else unseen).append(payment)
    # The charges are re-composed through the last event that enters (ruling
    # R-R100), on the calendar the record was charged on.
    return LoanRecordAsOf(
        seen=with_contract_charges(
            replace(
                recorded,
                payments=seen,
                resets=[
                    reset for reset in recorded.resets
                    if reset.is_opening
                    or anchor_visible_on(reset.on_date) <= visible_by
                ],
            ),
            recorded.calendar,
        ),
        unseen_payments=unseen,
    )


def walk_loan_ledger(
    loan_account_id: int, scenario_id: int,
) -> LoanLedgerWalk:
    """Replay a loan's anchors and settled payments into one running balance.

    The SINGLE chronological running-balance walk the whole loan architecture
    derives from.  Seeds the running balance at zero and folds the loan's event
    stream (:func:`._events.loan_event_stream`) through the ONE replay
    (:func:`._replay.replay_loan_events`), which applies three kinds of fact in
    contract order:

    * At a CHARGE (an installment fell due): accrue the period's interest on
      the running balance and impound its escrow, so both stand against the
      loan until cash clears them.  **One charge per CONTRACTUAL installment
      from origination, not one per payment** (plan step recurrence:R16-c-2,
      rulings R-R72 and R-R100; one per occupied period since plan step
      X-au-g-2c-3b-2): a month nobody paid is charged and the next payment
      clears it first, and a second payment inside one installment's interval
      clears no fresh charge and pays pure principal.  A month on or before the
      loan's first balance, when that balance is a tracking start, is dropped
      instead unless a payment of its own clears it (ruling R-R117).
    * At a settled PAYMENT -- INCLUDING one whose pay period has not yet begun
      (settlement is the confirming event; see
      :func:`~app.services.loan_loaders.settled_income_legs`) -- allocate its
      ACTUAL cash against whatever stands, into interest / escrow / principal /
      excess, then advance the balance.
    * At an ANCHOR (opening or user-trueup): record a
      :class:`LoanAnchorCorrection` carrying the balance JUST BEFORE the reset,
      then reset the running balance to the anchor's verified value.  The opening
      anchor is always the first event, so its ``owed_before`` is zero.

    Resetting at EVERY anchor, rather than seeding from the latest anchor only,
    is what lets the sum of the loan's worked-out lines from origination land on
    the walk's own balance on a TRUED-UP loan: the pre-anchor payment
    corrections cancel against the anchor correction, leaving ``verified -
    sum(post-anchor principal)``, the balance the seam folds from this walk
    (:func:`app.services.balance_at._fold.fold_from_walk`), while the
    pre-anchor payments' interest still lands in the interest ledger.  On a
    single-origination-anchor loan the reset is a no-op and the walk is a plain
    replay from origination.  *That sum was said to reproduce the resolver's
    balance, which the resolver stopped carrying at plan step D2a.*

    **Takes no as-of, and reads no clock** (see the module docstring).  Each
    accrual period's rate and escrow are read from the period's own date -- its
    contractual installment (effective-dated, NO inflation, ruling D5's contract
    time): the escrow in effect that day, and the rate period that installment
    bills, the old one on the day a rate changes (ruling plan#4832) -- so a
    later escrow or rate change never re-splits a past payment.  Reads only (no
    writes, no commit).

    A door over :func:`_ledger_walks`, the one assembly
    :func:`walk_loan_ledgers` runs over every loan an owner holds (plan task
    plan#2649): its params loaded here, its records in that one load.

    Args:
        loan_account_id: The loan account whose ledger to walk.
        scenario_id: The budget scenario the payments live in.

    Returns:
        A :class:`LoanLedgerWalk` (payment splits + anchor corrections, both
        chronological).  Both lists are empty when the loan has no
        :class:`~app.models.loan_params.LoanParams` (not yet resolvable -- the N1
        guard); a configured loan always walks, since its origination anchor is
        synthesized.
    """
    return _ledger_walks(
        {loan_account_id: loan_loaders.load_loan_params(loan_account_id)},
        scenario_id,
    )[loan_account_id]


def walk_loan_ledgers(
    loan_account_ids: list[int], scenario_id: int,
) -> dict[int, LoanLedgerWalk]:
    """Return each loan's ledger walk, every loan's terms and records loaded once.

    :func:`walk_loan_ledger` for many loans (plan task plan#2649, ruling
    **plan#2623**): the loans' terms are loaded in one statement
    (:func:`app.services.loan_loaders.load_loans_params`) and every kind of
    record the walks fold once for all of them
    (:func:`app.services.loan_loaders.load_loan_records`), so the statements
    do not grow with the number of loans.  Each walk is the one
    :func:`walk_loan_ledger` answers for its loan, by the same assembly.

    **The terms are read by the loans' ids, never off ``Account.loan_params``**
    (finding plan#2691): a relationship already loaded on an account is not
    re-read by a later query, so terms written by their ``account_id`` after
    that load (``routes/loan/params``' setup does) were missed and the loan
    walked to nothing.  Reading them as the one-loan door reads them leaves
    no caller anything to hold.

    Args:
        loan_account_ids: The loan accounts to walk.  One carrying no
            ``LoanParams`` walks to nothing, as :func:`walk_loan_ledger`'s does.
        scenario_id: The budget scenario the payments live in.

    Returns:
        ``{loan account id: its LoanLedgerWalk}``, one per id handed in.
    """
    terms = loan_loaders.load_loans_params(loan_account_ids)
    return _ledger_walks(
        {account_id: terms.get(account_id) for account_id in loan_account_ids},
        scenario_id,
    )


def _ledger_walks(
    terms: dict[int, LoanParams | None], scenario_id: int,
) -> dict[int, LoanLedgerWalk]:
    """Return each loan's ledger walk, from its terms and the loans' one load.

    The ONE assembly of a ledger walk, for one loan or many: the configured
    loans' records are loaded together
    (:func:`app.services.loan_loaders.load_loan_records`), each loan's
    calendar built from its own by the one builder
    (:func:`._calendars.build_loan_calendar`), its stream mapped by the one
    stream builder (:func:`._events.loan_event_stream`) over every recorded
    fact, and the stream replayed (:func:`replay_loan_stream`).  A loan
    carrying no terms walks the empty stream (the N1 guard).

    Args:
        terms: ``{loan account id: its LoanParams, or None}``.
        scenario_id: The budget scenario the payments live in.

    Returns:
        ``{loan account id: its LoanLedgerWalk}``, one per key of *terms*.
    """
    records = loan_loaders.load_loan_records(
        [params for params in terms.values() if params is not None],
        scenario_id,
    )
    return {
        account_id: replay_loan_stream(
            NO_TERMS_STREAM if params is None
            else _ledger_stream(params, records[account_id]),
        )
        for account_id, params in terms.items()
    }


def _ledger_stream(params: LoanParams, records: LoanRecords) -> LoanEventStream:
    """Return a configured loan's stream: every recorded fact, mapped once.

    Args:
        params: The loan's terms.
        records: Its records (:class:`app.services.loan_loaders.LoanRecords`).

    Returns:
        The loan's recorded :class:`~._stream.LoanEventStream`.
    """
    return loan_event_stream(
        records.anchor_facts,
        records.settled,
        build_loan_calendar(params, records.rate_changes, records.escrow_lines),
    )


def compute_loan_payment_splits(
    loan_account_id: int, scenario_id: int,
) -> list[PaymentOutcome]:
    """Return the real split of a loan's settled payments from origination.

    The payment-split view of :func:`walk_loan_ledger`: one
    :class:`~._replay.PaymentOutcome` per settled payment (whatever its pay
    period), in chronological order, each dividing its ACTUAL cash into interest /
    escrow / principal / excess on the reset-aware running balance (see
    :func:`._replay.replay_loan_events` for that arithmetic).  Because
    principal is ``cash - interest - escrow``, an extra or short payment lands in
    principal automatically -- the cash is the authority.  *The resolver's
    contractual replay discarded it, and needed an anchor true-up, until plan
    step recurrence:R16-e deleted the replay.*

    It does NOT stop at payoff: every settled payment's cash line gets a
    matching correction, with post-payoff cash routed to Refund, so the ledger
    stays complete.  Reads only (no writes, no commit).

    Args:
        loan_account_id: The loan account whose settled payments to split.
        scenario_id: The budget scenario the payments live in.

    Returns:
        One :class:`~._replay.PaymentOutcome` per settled payment, in
        chronological (pay-period-start) order.  Empty (``[]``) when the loan has
        no :class:`~app.models.loan_params.LoanParams` (not yet resolvable -- the
        N1 guard) or no settled payment.
    """
    return walk_loan_ledger(loan_account_id, scenario_id).settled_splits


def dated_deltas(walk: LoanLedgerWalk) -> list[tuple[date, Decimal]]:
    """Return the walk's ``(visible_on, delta)`` steps, ascending by visible date.

    The bridge from the walk (events ordered by when they HAPPENED, in CONTRACT
    time) to the day each event COUNTS from (step C2's one clock).  Each event
    contributes the amount it moved the running owed balance by:

    * an anchor: ``anchor_balance - owed_before`` -- the jump its reset booked;
    * a payment: ``-principal`` -- the debt its cash actually paid down.

    Negated, these are exactly the amounts the worked-out ledger books on the
    loan's own line (the debit-positive convention), each at this same
    visible date (the ``entry_date`` its line carries).  The balance seam's
    fold prefix-sums the deltas and samples a date
    (:func:`app.services.balance_at._fold.fold_from_walk`).  It moved onto the
    leaf at plan step E1a because the posting writer's checked-projection
    assert read the same deltas, and two statements of "which day does this
    event count from, and for how much" is how the fold and the posted ledger
    would drift apart; plan task plan#3093 deleted the assert ahead of the
    store it graded, so the fold is its one consumer in ``app/``, and it stays
    here as the walk's statement of its own clock.

    **The deltas are computed in EVENT (contract) order and then re-keyed by
    VISIBLE date, and that is deliberate.**  A payment's split depends on the
    balance at its installment, so the walk runs in due-date order
    (:func:`._replay.replay_loan_events`, over
    :func:`._events.loan_event_stream`); the ledger books those
    amounts, and a reader counts whichever are visible.  Under the one clock a
    payment's visible date is its SETTLED date and an anchor's is its own date
    (:mod:`._visible`) -- the same day each line carries in ``entry_date``
    -- so a late-settled payment's principal is shown from the day its cash
    moved, while its split stays fixed to the installment it paid.  A
    PROJECTION's is its effective day (``max(due, as_of + 1d)``, ruling D1),
    carried on its event by the seam that built it, so a walk holding the
    loan's plan dates its future paydowns here by the same rule and one
    prefix-sum values the whole timeline (plan step recurrence:R16-c-1).

    **Dated FACTS, not a balance-at-T** (the fence ruling): each pair says
    what ONE event contributed and when it counts -- amounts already readable
    off the public splits and corrections.  Turning them into "what is owed on
    date D" is the prefix-sum, which stays seam-private
    (:func:`app.services.balance_at._fold.sample_cumulative`).

    Args:
        walk: The loan's :class:`LoanLedgerWalk` (:func:`walk_loan_ledger`).

    Returns:
        ``[(visible_on, delta), ...]`` ascending by ``(visible_on, tag)``,
        where a PAYMENT tags before an ANCHOR on a shared date -- mirroring the
        walk's own tie-break (:func:`._replay.replay_loan_events`), so
        reading the list shows the same chronology the walk applied.  The
        order within a date is immaterial to a prefix sum (addition commutes);
        mirroring it keeps the two chronologies reading identically.
    """
    if not walk.anchor_corrections:
        # No LoanParams -> no facts at all (walk_loan_ledger's N1 guard; a
        # configured loan ALWAYS has its opening fact, per
        # ``load_loan_anchor_facts``).  Nothing to date.
        return []
    # Tag 0 = payment, 1 = anchor: the same tie-break the walk applies, so a
    # payment sharing an anchor's date reads before it here too.
    tagged: list[tuple[date, int, Decimal]] = [
        (
            anchor_visible_on(correction.anchor.anchor_date),
            1,
            correction.anchor.anchor_balance - correction.owed_before,
        )
        for correction in walk.anchor_corrections
    ] + [
        (outcome.visible_on, 0, -outcome.principal)
        for outcome in walk.payment_splits
    ]
    tagged.sort(key=lambda step: (step[0], step[1]))
    return [(visible_on, delta) for visible_on, _tag, delta in tagged]
