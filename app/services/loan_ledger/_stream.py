"""A loan's EVENT STREAM as the one replay reads it: the events, and what composes them.

The input half of the loan replay (:mod:`._replay`), which moved here out of
that module at plan step **recurrence:R16-f** (plan task plan#4004) when the
two together reached pylint's 1000-line ceiling.  What an event IS lives here
-- cash arriving (:class:`LoanCashEvent`), an asserted balance
(:class:`LoanResetEvent`), and the four lists a replay folds
(:class:`LoanEventStream`) -- with the two things read off a stream before any
replay: its charges (:func:`with_contract_charges`) and the day its recorded
facts end (:func:`latest_recorded_on`, :func:`projection_boundary`).  The
RULE, the order between the kinds and what a payment's cash does are
:mod:`._replay`'s alone.

Pure: plain data in, plain values out.  No I/O, no clock, no Flask.  All money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum

from ._charges import AccrualCharge, LoanCalendar, contract_charges

_ONE_DAY = timedelta(days=1)


class ClosingCash(Enum):
    """The cash of a payment that CLOSES the loan, which the replay resolves.

    A payment's cash is either a figure its caller states or this: whatever
    closes the loan when the replay walks the payment -- the running balance
    and every charge standing (:func:`._replay.replay_loan_events`).  One member,
    because a closing payment has exactly one rule; it is a type rather than
    a flag beside a figure so a closing event cannot ALSO state cash the
    replay would then ignore, and rather than ``None`` so a figure that is
    missing by mistake can never close a loan.
    """

    WHAT_CLOSES_THE_LOAN = "what closes the loan"


@dataclass(frozen=True)
class LoanCashEvent:
    """Cash arriving against a loan, at its due date in contract time.

    One payment as the replay sees it: WHEN it lands in contract time, HOW MUCH
    cash it moved, and an opaque *source* echoed back on its outcome so the
    caller can rejoin it to the record it came from.  The replay reads no other
    property, which is what lets a settled transfer shadow, a projected shadow at
    its live price and a synthesized contractual installment all replay alike.

    Attributes:
        on_date: The payment's due date in CONTRACT time, never the day the
            cash settled (ruling R-A).  It orders the event against the
            charges; the charge a payment walked on this date clears is the
            installment whose interval the date falls in (ruling R-R89), which
            is this date itself only for a payment due on the contractual day.
        cash: The cash this payment moved, or
            :attr:`ClosingCash.WHAT_CLOSES_THE_LOAN` for a payment that closes
            the loan (the contract's last installment), whose figure the
            replay resolves as it walks.  A stated figure is never negative:
            the caller reads a record's own figure, and the allocation
            surfaces an underpayment as NEGATIVE principal rather than as
            negative cash (plan D5).  Read the moved figure off the outcome
            (:attr:`._replay.PaymentOutcome.cash`), which answers for both.
        source: The caller's record, carried through untouched.  The settled
            transfer's :class:`~app.services.transfer_legs.TransferLeg` for a
            recorded payment, a ``PlannedPayment`` for a projected one.
        visible_on: The day this cash COUNTS from in a balance read -- the ONE
            clock (:mod:`._visible`): a recorded payment's SETTLED day, a
            projection's effective day (``max(due, as_of + 1d)``, ruling D1).
            The replay never reads it; it is computed once by the stream's
            builder and carried onto the outcome so the two consumers that
            re-key the walk by visibility (:func:`.._walk.dated_deltas`, the
            confirmed view) read one statement of it rather than each
            deriving their own from the source.
    """

    on_date: date
    cash: Decimal | ClosingCash
    source: object
    visible_on: date

    @property
    def closes(self) -> bool:
        """Whether this payment closes the loan rather than paying a stated figure."""
        return self.cash is ClosingCash.WHAT_CLOSES_THE_LOAN


@dataclass(frozen=True)
class LoanResetEvent:
    """An asserted balance that OVERWRITES the running balance at its date.

    A loan's opening and every user true-up: an authoritative statement of what
    is owed, which the replay applies as a reset rather than as a payment (see
    :func:`.._walk.walk_loan_ledger` for why resetting at EVERY assertion, not
    only the latest, is what keeps the sum of the loan's worked-out lines from
    origination equal to the walk's own balance).

    Attributes:
        on_date: The date the assertion is made ABOUT.
        balance: The balance owed the assertion states.
        source: The caller's record, carried through untouched (a
            :class:`~app.services.loan_loaders.LoanAnchorFact` for the settled
            walk).
        is_opening: ``True`` for the loan's ORIGINATION assertion -- the
            balance it opens at, synthesized from the immutable params -- and
            ``False`` for every later assertion (a true-up, a tracking start).
            The replay reads it in one place, to find the loan's first balance
            AFTER its opening (:func:`._replay._first_tracking_start`); the flag is
            otherwise for the readers that must name the opening: the pass's
            visibility bound keeps it whatever its date, and the target-date
            search bounds its doubling by it for a loan not yet originated.
        is_tracking_start: ``True`` for a ``tracking_start`` assertion -- the
            balance stated at setup or with the dashboard's tracking-start
            door (:attr:`~app.services.loan_loaders.LoanAnchorFact
            .is_tracking_start`, which the stream's builder copies) -- and
            ``False`` for the opening and every true-up.  Read beside
            ``is_opening`` in :func:`._replay._first_tracking_start`: when the loan's
            first balance after its opening is a tracking start, the months
            before it are cleared month by month (ruling **R-R117**).
            **Both kinds are keyword-only and REQUIRED**, so a constructor
            that forgot one raises instead of silently switching R-R117 off:
            a start read as a true-up is never the first tracking start, and
            an opening read as a later balance becomes the "first balance"
            itself.
    """

    on_date: date
    balance: Decimal
    source: object
    is_opening: bool = field(kw_only=True)
    is_tracking_start: bool = field(kw_only=True)


@dataclass(frozen=True)
class LoanEventStream:
    """The three kinds of fact a loan replay folds, each PRE-ORDERED by its caller.

    Three lists rather than one merged list, because the merge is exactly what
    the two walks were each stating for themselves.  :func:`._replay.replay_loan_events`
    owns the order BETWEEN kinds (charge, then payment, then reset, ascending by
    date) and adds **no tie-break WITHIN a kind** -- it sorts stably, so each
    list's own order survives.

    That division is plan step X-an-b's, applied to a third caller: the loader is
    the one home of its own chronology, and a second statement of it here would
    be both duplication and, as X-an-b measured, an INCOMPLETE one.  So the
    settled walk hands payments in ``(pay_period.start_date, id)`` order and
    anchors in ``(anchor_date, created_at, event_id)`` order, and the forward fold
    hands payments in ``(due_date, effective_date)`` order; all three orders are
    preserved without this module knowing any of them.

    Attributes:
        charges: The loan's :class:`~._charges.AccrualCharge` list, ascending
            by ``on_date``: every contractual installment from origination
            through the stream's last event, for a production stream
            (:func:`with_contract_charges`, ruling **R-R100**); a hand-built
            stream states its own.
        payments: The RECORDED cash events -- settled payments -- in the
            caller's own within-date order.
        resets: The asserted balances, in the caller's own within-date order.
        projections: The cash events that have NOT happened -- the forward
            plan's projected rows and estimated occurrences -- in the caller's
            own order.  Walked after every recorded fact, through the one that
            pays the loan off and no further (:mod:`._replay`'s docstring), so
            a caller names every payment its plan holds and states no stop;
            empty for the ledger's replay, which books facts and nothing else.
        calendar: The loan's :class:`~._charges.LoanCalendar` the charges were
            built from (:func:`with_contract_charges`), or ``None`` for a
            hand-built stream that states its charges itself.  Its rate
            periods are read for a payment NO charge stands over -- one dated
            before the loan's first installment, ruling R-C's early extra --
            so its outcome still names the period governing it.  **The stream
            carries the calendar it was charged on** (plan step
            recurrence:R16-c-2, rule 14), so the read pass's forward plan
            reads the loan's contract terms off its facts walk rather than
            building them a second time (:func:`app.services.balance_at._plan
            .loan_plan`), and a screen's timeline is charged on the same
            calendar object as the facts it extends.
    """

    charges: Sequence[AccrualCharge]
    payments: Sequence[LoanCashEvent]
    resets: Sequence[LoanResetEvent] = field(default_factory=tuple)
    projections: Sequence[LoanCashEvent] = field(default_factory=tuple)
    calendar: LoanCalendar | None = None


def with_contract_charges(
    stream: LoanEventStream, calendar: LoanCalendar,
) -> LoanEventStream:
    """Return *stream* charged every contractual installment through its LAST event.

    **The ONE composer of a production stream's charges** (ruling **R-R100**,
    plan step recurrence:R16-c-2).  The ledger's stream (its recorded
    facts) and a screen's (the same facts, then the forward plan's payments)
    both reach their charges here, so the two cannot be charged on two
    calendars: every installment from the loan's first
    (:func:`.._charges.contract_charges`) through the latest date any of the
    stream's events -- a payment, an assertion or a projection -- is due on.
    That reach is the whole of what a replay needs: a charge after the last
    payment is cleared by nothing and moves no outcome, so charging further is
    arithmetic nobody reads, and charging less would leave a late payment's
    own installment uncharged, so that month's interest would never be
    charged at all.

    Args:
        stream: The loan's events; its own ``charges`` and ``calendar`` are
            replaced.
        calendar: The loan's :class:`~._charges.LoanCalendar`.

    Returns:
        A copy of *stream* carrying *calendar* and its charges; no charge at
        all when the stream holds no event.
    """
    last = max(
        (
            event.on_date
            for event in (*stream.payments, *stream.resets, *stream.projections)
        ),
        default=None,
    )
    return replace(
        stream,
        charges=() if last is None else contract_charges(calendar, last),
        calendar=calendar,
    )


def latest_recorded_on(stream: LoanEventStream) -> date | None:
    """Return the date of *stream*'s latest RECORDED fact, or ``None`` when it records none.

    The loan record's LAST EVENT: its last settled payment or its last
    assertion, in contract time -- a payment's own due date
    (:attr:`LoanCashEvent.on_date`), an assertion's own date.  Charges and
    projections are not records of anything having happened, so neither moves
    it.  Two readers ask it, and this is its one statement: the day after it
    is where projections may walk (:func:`projection_boundary`), and the
    installment after it is where the contract's remaining installments begin
    (:func:`.._contract.contract_projections`; ruling plan#3382).  *The
    confirmed view carried it as ``last_recorded_on`` for the composer's
    contractual forward to start from, until plan task plan#4165 deleted the
    field that forward's deletion, at plan step recurrence:R16-f, left unread.*

    Args:
        stream: The loan's :class:`LoanEventStream`.

    Returns:
        The latest recorded ``on_date``, or ``None`` for a stream with no
        recorded fact.
    """
    return max(
        (event.on_date for event in (*stream.payments, *stream.resets)),
        default=None,
    )


def projection_boundary(stream: LoanEventStream) -> date | None:
    """Return the first day on which *stream*'s projections may be walked.

    The day after the loan's latest RECORDED fact
    (:func:`latest_recorded_on`), or ``None`` when the stream records
    nothing.  A projection whose own date is earlier is keyed here
    instead (:func:`._replay._ordered`), so no projection is ever replayed ahead of a
    fact, and the ``extra_per_period`` what-if accrues only at charges on or
    after it (:func:`._replay.replay_loan_events`).  Charges do not move it: a charge is
    the calendar, not a record of anything having happened.

    Public so a test can state the day it expects a projection to land on;
    the seam composes a stream and never re-dates an event against it.

    Args:
        stream: The loan's :class:`LoanEventStream`.

    Returns:
        The boundary ``date``, or ``None`` for a stream with no recorded fact.
    """
    latest = latest_recorded_on(stream)
    return None if latest is None else latest + _ONE_DAY
