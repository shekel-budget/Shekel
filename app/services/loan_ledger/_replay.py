"""The ONE replay of a loan's event stream: charges accumulate, payments clear.

Plan step **X-au-g-2c-3b-2**.  Every walk over a loan answers the same question
in the same way -- *time charges the loan, cash covers what is charged, and the
remainder pays the debt down* -- and until this step the application stated that
rule TWICE:

* the SETTLED walk (:func:`.._walk.walk_loan_ledger`), which replays a loan's
  anchors and its real payments, and
* the FORWARD fold (``balance_at._plan_fold._split_plan``), which replays the
  projected plan.

They were not copies of each other by choice.  ``balance_at`` has an import
closure of 50 modules and reaches ``loan_ledger`` (closure 23) -- both figures
measured 2026-09-02, and worth re-measuring before either is quoted again -- so
the arrow runs one way and the seam could not hand its fold down.  *The DIRECTION
is what the argument needs and it is checkable in a line:* no module under
``loan_ledger`` imports ``balance_at``, and ``_plan_fold`` imports
``loan_ledger``.  **That is the third time this
arc has found one rule duplicated because it sat on the wrong side of the import
graph** -- the ALLOCATION at plan step X-au-g-2c-3a, the CHARGE CALENDAR at
X-au-g-2c-3b-1, and now the REPLAY that consumes them both -- which is what
argues the shape is structural rather than incidental.  The remedy is the same
one each time: put the rule at the tier every walk can reach.

## The rule, in full

```text
balance := seed
standing := (interest 0.00, escrow 0.00, extra 0.00)

CHARGE   (a period began)  on or before the loan's first tracking start,
                                            clear standing first (R-R117)
                           balance <= 0  -> nothing accrues, nothing impounds
                           otherwise     -> standing += (accrue(balance, rate),
                                                         escrow, extra_per_period)
PAYMENT  (cash arrived)    allocate cash + standing.extra against standing,
                           advance the balance, and clear standing; a
                           CLOSING payment's cash is balance +
                           standing.interest + standing.escrow, no extra,
                           so the loan closes at 0.00
PROJECTION (cash planned)  balance <= 0  -> the walk ends (REC-539)
                           otherwise     -> a PAYMENT
RESET    (an assertion)    record the balance just before, overwrite it, and
                           clear standing (R-R72 part (2)) -- save the loan's
                           first balance when that balance is a tracking
                           start, with no Record balance on its day and the
                           standing installment's own payment still to walk,
                           which charges that installment again on the
                           balance it states (R-R118)
```

**Fused, the CHARGE and the PAYMENT made the payment COUNT the clock** (plan step
R16-a): while a month's interest was charged inside the per-payment step, N
payments inside one month charged N months.  Measured on a production clone, 30
payments of ``$531.94`` fourteen days apart charged the identical ``$1,096.34``
as 30 a month apart, split for split.  Separated, a second payment inside one
accrual period arrives with nothing standing and pays pure principal.

**A RESET clears whatever charges stand before it** (ruling **R-R72** part (2),
applied at plan step **recurrence:R16-c-1**): "the balance on this date is X"
supersedes every earlier month, interest owed included, so the standing
interest, escrow and hypothetical extra are zeroed with the balance overwritten.
The arm was UNREACHABLE until plan step **recurrence:R16-c-2**, when every
contractual installment from origination began to be charged
(:func:`.._charges.contract_charges`): a month nobody paid now leaves its
charge standing when a later assertion arrives -- a pre-tracking month of a
loan configured mid-life, cleared by its tracking start (when that start is
the loan's first balance, only the last month before it still stands when it
lands: see the next paragraph).

**A loan's FIRST tracking start clears the months before it one by one**
(ruling **R-R117**).  Clearing only when the reset walks is too late for a
payment the start holds -- one due before it and marked paid after it: that
payment walks first, by its due date, and paid every unrecorded month since
origination, arrears first, as its interest.  So when the loan's first
balance after its opening is a tracking start, each charge dated on or before
it REPLACES what stands (:func:`_first_tracking_start`): a month before the
start is paid for only by a payment of its own, and the months after it are
charged as ever.  A true-up (a Record balance), and a tracking start dated
after another balance, keep the reset's own clearing alone.

**That start charges the month it lands in on its OWN figure when that
month's payment walks after it** (ruling **R-R118**).  A payment due off the
contractual day, after the start but inside the interval of the installment
standing when the start walks, walks after the start; the start's own
clearing alone would leave it nothing to pay, so it would pay pure principal
(finding **REC-555**).  The ruling's "lender's day" design (the REC-552
study's option A*) walks the start before that installment's charge, so the
installment accrues on the start's figure.  So when no payment has walked
since the standing charge, and the next event after the start that is a
charge or a payment is a payment (:func:`_flag_recharging_starts`), the
start re-charges that installment on the balance it states
(:func:`_accrued`, the charge arm's own accrual).  The start's displaced
balance does not move, since a charge never touches the balance.  A second
payment inside the interval, after one walked before the start, clears
nothing fresh and pays pure principal, as any second payment does.  Any
other balance keeps R-R72 part (2) ("a Record balance in the same place
keeps your Sept 11 rule", in the ruling's words), and the start re-charges
nothing when a true-up shares its day, whichever of the two the loader
orders first: the design walks a Record balance at its own date, after the
standing charge, so it clears what stands, and the interval's payment
after it pays pure principal, as the ruling's design (A*, the REC-552
study's design.md s.3) does.  **One residual on that day, not this
ruling's:**
the design also walks the start BEFORE the charge, so the Record balance
always closes the day, where the loader closes it on whichever statement
was recorded later (plan step X-an-b's chronology, finding N-196,
:func:`~app.services.loan_loaders.load_loan_anchor_facts`; unchanged).  A
Record balance of $25,000.00 recorded before a start of $24,604.17 on the
same day leaves $24,104.17 after the example's $500.00; the design would
leave $24,500.00.

**One stream, PAST and FUTURE** (plan step **recurrence:R16-c-1**, rulings
**R-R90** and **R-R72**).  The stream carries the loan's recorded FACTS -- its
assertions and its settled payments -- and, after them, its PROJECTION: the
payments it has not yet made (:attr:`._stream.LoanEventStream.projections`).  Since plan
step **recurrence:R16-c-2** it carries ONE list of charges, the contract's
installments from origination through its LAST event
(:func:`._stream.with_contract_charges`, ruling **R-R100**); until then the plan raised
a second list of its own against its projections.  **A projected payment is
never placed before a recorded fact.**  Its walk key is ``max(on_date,
boundary)`` where the boundary is the day after the loan's latest recorded
payment or assertion (:func:`._stream.projection_boundary`); payments pushed to the
boundary keep their order among themselves by their OWN date, and no event's
``on_date`` is rewritten.  A charge is never pushed: an installment dated
before the boundary is part of the facts' own calendar, so a month skipped
behind a later settled payment is cleared by THAT payment -- arrears first,
exactly what the servicer's books say, save a month on or before the loan's
first tracking start, which that start drops (ruling R-R117, above) -- and
the overdue catch-up behind it
pays what then stands.  So the splits of the recorded facts are a function of
the facts ALONE, whether or not a projection follows them.  That is what lets
the posted ledger (which replays the facts and nothing else) and a screen
(which replays the facts and then the plan) agree to the cent on every
recorded payment: the fact prefix of both replays is the same list in the same
order.  The hypothetical ``extra_per_period`` joins the cash at the charges on
or after the boundary only -- "an extra $100 a month" is money the owner has
not paid yet, so it never reprices a recorded month.

**A CLOSING payment pays what closes the loan, resolved as it walks** (plan
step recurrence:R16-f).  The contract's last installment is not its level
payment: $3,000.00 at 5% over three months pays $1,008.34 twice and leaves
$1,004.17, whose last month's interest is $4.18, so the third installment is
$1,008.35, where a third $1,008.34 would leave $0.01 owing.  Which figure
closes the loan depends on everything walked before it (an extra, a missed
month, a true-up), so its cash is not a figure the caller can state: the
event says it closes (:attr:`._stream.ClosingCash.WHAT_CLOSES_THE_LOAN`), and the
replay pays the running balance and every charge standing, arrears included.
The hypothetical ``extra_per_period`` does not join it, since nothing is left
for it to pay.  The contractual projection's own walk stated this rule for
itself (``amortization_engine._projection._apply_contractual_payment``'s
``is_last_month``) until a later task of that step deleted the walk.

**Nothing is projected on a loan that owes nothing** (plan step
recurrence:R16-f, finding **REC-539**).  A plan names its payments without
knowing where they clear the loan: a recurring payment's occurrences run years
past its contract, and the contract's own run to the term's last installment
whatever was paid early.  Every recorded fact walks before any projection
(:func:`._stream.projection_boundary`), so when a projection meets a loan
owing nothing no fact is left to walk, no balance can rise again, and the
walk ends: the last projection walked is the one that paid the loan off
(:attr:`PaymentOutcome.is_projected_payoff`), and a loan its facts had
already closed walks none.  A FACT is never dropped: a settled payment made
after the loan closed moved real cash, which its outcome refunds.  Until that
step the replay walked every projection it was handed, each one past the
payoff a refund in full into a zero balance, and each reader of the plan
stated for itself where to stop.

Pure: plain data in, plain values out.  No I/O, no clock, no Flask.  All money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.rate_period_engine import RatePeriod, period_billing
from app.utils.money import (
    PaymentCashSplit,
    apply_payment_cash,
    installment_interest,
)

from ._charges import AccrualCharge
from ._stream import (
    LoanCashEvent,
    LoanEventStream,
    LoanResetEvent,
    projection_boundary,
)

_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class _Due:
    """What stands against the loan until cash clears it.

    The rule's ``standing`` triple (see the module docstring); in
    :func:`replay_loan_events` the name ``standing`` is the CHARGE the
    triple stands under, and this value is ``due``.

    Attributes:
        interest: The interest charged and not yet cleared.
        escrow: The escrow impounded and not yet cleared.
        extra: The hypothetical ``extra_per_period`` joined so far, which the
            next payment's cash carries (never a real charge).
    """

    interest: Decimal
    escrow: Decimal
    extra: Decimal

    def plus(self, other: "_Due") -> "_Due":
        """Return this standing with *other* added to it, part by part."""
        return _Due(
            self.interest + other.interest,
            self.escrow + other.escrow,
            self.extra + other.extra,
        )


_NOTHING_DUE = _Due(_ZERO_MONEY, _ZERO_MONEY, _ZERO_MONEY)


def _is_closed(balance: Decimal) -> bool:
    """Return whether a loan at *balance* owes nothing.

    The replay's ONE test of a closed loan: such a loan is charged nothing
    (:func:`_accrued`), is projected no payment (:func:`replay_loan_events`),
    and the projection that left it so is its payoff
    (:attr:`PaymentOutcome.is_projected_payoff`).

    Args:
        balance: The running balance owed.

    Returns:
        ``True`` at or below ``0.00``.
    """
    return balance <= _ZERO_MONEY


# The kind order applied WITHIN one date, and the whole of what this module
# decides about ordering.  A CHARGE lands before the payments that clear it,
# because interest accrues on a balance no payment has yet reduced; a RESET lands
# last, because an assertion about the balance owed is made after the day's
# money has moved (the settled walk's own rule since step E1c: a payment due
# exactly on an anchor's date is walked, then overwritten by that anchor).  A
# PROJECTED payment ranks as its recorded twin -- the two kinds are distinct
# only so the fold can flag an outcome as projected.
_CHARGE, _PAYMENT, _RESET, _PROJECTION = 0, 1, 2, 3
_KIND_ORDER = {
    _CHARGE: 0,
    _PAYMENT: 1, _PROJECTION: 1,
    _RESET: 2,
}


@dataclass(frozen=True)
class PaymentOutcome:
    """What one payment's cash did: the event, the charge it faced, and the split.

    Attributes:
        event: The :class:`._stream.LoanCashEvent` this outcome answers -- carrying the
            caller's own ``source`` record back to it.
        charge: The :class:`~._charges.AccrualCharge` standing over this payment
            -- the most recent one the walk applied.  For a payment walked on
            its own date that is the installment whose INTERVAL it falls in:
            the latest one due on or before it (ruling **R-R89**, "B: contract
            interval"; plan step recurrence:R16-c-2), since every installment
            is charged and a charge walks before a payment sharing its date.
            An ad-hoc extra between two installments reads the installment it
            sits after.  For an overdue projection pushed to the projection
            boundary it is the last installment walked before the boundary --
            the one the latest recorded payment already cleared, so the
            catch-up pays what stands (ruling R-R89's reading: a payment's
            period is the charge the replay hands it).  **The replay returns
            it because it already knows it**, and a caller that re-derived the
            pairing would be stating a SECOND association rule beside this
            one.  ``None`` for a payment walked before any charge: ruling R-C's
            early extra, a payment after origination and before the first
            installment, which pays what stands (nothing) and reads its
            ``period`` from the stream's calendar.
        split: The :class:`~app.utils.money.PaymentCashSplit` the ONE allocation
            produced, including the running ``balance_after``.  A payment that
            FOLLOWS another inside one accrual period faces the same ``charge``
            and clears nothing: its ``interest`` and ``escrow`` are ``0.00``.
            The four parts are read HERE, off the allocation's own value: the
            per-field copy the walk used to make of them (``LoanPaymentSplit``,
            deleted at plan step recurrence:R16-c-1) was a second home for one
            value.
        period: The :class:`~app.services.rate_period_engine.RatePeriod`
            governing this payment: the standing charge's -- resolved ONCE, on
            the accrual period the charge IS, so for a payment clearing one
            charge the displayed rate is provably the rate its interest accrued
            at (plan step X-au-g-2c-3b-2); one clearing arrears across a rate
            change displays its latest charge's -- or,
            for a payment no charge stands over, the period a payment due
            that day bills (:func:`~app.services.rate_period_engine
            .period_billing` over the stream's ``periods``).
        is_projected: ``True`` for an event from
            :attr:`._stream.LoanEventStream.projections` -- a payment that has not
            happened -- ``False`` for a recorded one.  The kind travels as a
            flag set by the replay from the list the event came from, never
            recovered from the ``source``'s type.
    """

    event: LoanCashEvent
    charge: AccrualCharge | None
    split: PaymentCashSplit
    period: RatePeriod
    is_projected: bool

    # The parts every reader wants, read THROUGH the two values that hold them.
    # Delegation, not a copy: each name below has exactly one home, and the
    # flat spelling is the one idiom (the confirmed view, the tax reader and
    # the loan page all read ``outcome.principal``, and the worked-out ledger
    # each non-principal component).

    @property
    def source(self) -> object:
        """The record this payment was read off (:attr:`._stream.LoanCashEvent.source`)."""
        return self.event.source

    @property
    def due_date(self) -> date:
        """The payment's own due date (:attr:`._stream.LoanCashEvent.on_date`), its walk-order key.

        The installment it PAYS -- the one the loan page names it by -- is the
        installment this date falls in
        (:func:`~app.services.installment_calendar.installment_paid_by`, rulings
        **R-R104**, **R-R108**); the two are one date only for a payment due on
        the loan's contractual day.
        """
        return self.event.on_date

    @property
    def visible_on(self) -> date:
        """The day this cash counts from (:attr:`._stream.LoanCashEvent.visible_on`)."""
        return self.event.visible_on

    @property
    def cash(self) -> Decimal:
        """The cash this payment moved.

        A stated payment's own figure (:attr:`._stream.LoanCashEvent.cash`).  A CLOSING
        payment states none (:class:`._stream.ClosingCash`): the replay resolved it as
        it walked, so its cash is what its allocation divided, the four parts
        of :attr:`split` -- the balance it closed, the interest and escrow
        standing, and an ``excess`` that is ``0.00`` by construction.
        """
        if self.event.closes:
            return (
                self.split.interest + self.split.escrow
                + self.split.principal + self.split.excess
            )
        return self.event.cash

    @property
    def interest(self) -> Decimal:
        """The interest charge this payment cleared (``>= 0``)."""
        return self.split.interest

    @property
    def escrow(self) -> Decimal:
        """The escrow charge this payment cleared (``>= 0``)."""
        return self.split.escrow

    @property
    def principal(self) -> Decimal:
        """The debt this payment paid down; NEGATIVE for an underpayment (plan D5)."""
        return self.split.principal

    @property
    def excess(self) -> Decimal:
        """Cash beyond what closes the loan, routed to a refund (plan D4)."""
        return self.split.excess

    @property
    def balance_after(self) -> Decimal:
        """The running balance owed after this payment."""
        return self.split.balance_after

    @property
    def is_projected_payoff(self) -> bool:
        """Whether this payment, not made yet, is the one that pays the loan off.

        The projection that leaves the loan owing nothing.  The replay walks
        no projection after it (:func:`replay_loan_events`), so a walk holds
        at most one and nothing follows it.  A RECORDED payment that closed
        the loan is not one, whatever its balance: what it did is the past's,
        a later assertion can reopen the loan, and the day a loan last closed
        is the seam's fold to say (``balance_at.loan_closing_date``).
        """
        return self.is_projected and _is_closed(self.balance_after)

    @property
    def charge_date(self) -> date | None:
        """The standing charge's date -- the accrual period's identity -- or ``None``."""
        return None if self.charge is None else self.charge.on_date


@dataclass(frozen=True)
class ResetOutcome:
    """One asserted balance and the running balance it displaced.

    Attributes:
        event: The :class:`._stream.LoanResetEvent` this outcome answers.
        balance_before: The running balance JUST BEFORE the reset -- the value a
            correction is booked against, so that the ledger's implied owed moves
            from it to the asserted balance and the two legs sum to zero.
    """

    event: LoanResetEvent
    balance_before: Decimal


@dataclass(frozen=True)
class LoanReplay:
    """A replay's full output: every payment's split and every reset's displacement.

    Both lists are in the order the replay APPLIED them, which is chronological,
    so a caller reading either one reads the loan's own sequence.

    Attributes:
        payments: One :class:`PaymentOutcome` per :class:`._stream.LoanCashEvent`, the
            recorded payments and then the projections -- ONE list, in the order
            the replay applied them; ``is_projected`` tells them apart.  Every
            recorded payment is here; the projections end with the one that
            pays the loan off (:attr:`PaymentOutcome.is_projected_payoff`),
            and a loan its recorded facts closed has none.
        resets: One :class:`ResetOutcome` per :class:`._stream.LoanResetEvent` (empty when
            the stream asserts nothing).
    """

    payments: list[PaymentOutcome]
    resets: list[ResetOutcome]


def _ordered(
    stream: LoanEventStream, boundary: date | None,
) -> list[tuple[int, object]]:
    """Return *stream*'s lists merged into ONE walk order.

    Every event is keyed ``(walk_date, on_date, kind rank)``: a charge's or a
    recorded event's walk date is its own date; a projection's is
    ``max(on_date, boundary)``, so no projected payment precedes a recorded
    fact.  The second key keeps the projections pushed to the boundary in
    CONTRACT order among themselves -- April's catch-up before May's --
    exactly as they would have walked had nothing pushed them, and ahead of an
    installment falling on the boundary day itself; for every other event it
    equals the first key and changes nothing.  A charge is never pushed: the
    installments before the boundary are the recorded facts' own calendar
    (plan step recurrence:R16-c-2).  The rank orders one date: charge ->
    payment -> reset (see :data:`_CHARGE`), a projection ranking as a
    payment.  The sort is STABLE, so each input list's own within-date order
    survives untouched -- the contract :class:`._stream.LoanEventStream` states -- and
    a projection listed after the recorded payments walks after them at an
    equal key.

    Args:
        stream: The caller's pre-ordered event lists.
        boundary: The stream's :func:`._stream.projection_boundary`, computed once by
            the replay.

    Returns:
        ``[(kind, event), ...]`` in walk order, the kind travelling as the
        discriminant rather than being recovered with an ``isinstance`` at the
        fold, so an event class that gained a sibling field could not silently
        change arms.
    """

    def _pushed(on_date: date) -> date:
        """The walk date of a projection dated *on_date*."""
        return on_date if boundary is None else max(on_date, boundary)

    tagged = (
        [(charge.on_date, _CHARGE, charge) for charge in stream.charges]
        + [(payment.on_date, _PAYMENT, payment) for payment in stream.payments]
        + [(reset.on_date, _RESET, reset) for reset in stream.resets]
        + [
            (_pushed(payment.on_date), _PROJECTION, payment)
            for payment in stream.projections
        ]
    )
    tagged.sort(
        key=lambda event: (event[0], event[2].on_date, _KIND_ORDER[event[1]]),
    )
    return [(kind, event) for _when, kind, event in tagged]


def _first_tracking_start(resets: Sequence[LoanResetEvent]) -> date | None:
    """Return the date of the loan's first balance, when that balance is a tracking start.

    The day before which ruling **R-R117** clears a loan's months one by one:
    the date of its earliest-dated assertion other than the opening, provided
    a TRACKING START stands on that date -- the balance stated at setup, or
    with the dashboard's tracking-start door, as the first thing the app
    records about the loan after its origination.  ``None`` when the loan
    asserts nothing after its opening, and when its first such balance is a
    true-up alone (a Record balance): R-R117 leaves those, and a tracking
    start dated after another balance, to R-R72 part (2)'s clearing at the
    reset itself (review 6 of the REC-552 study, finding M3, measured the
    month-by-month rule misfiring on both).  A true-up SHARING the earliest
    date does not disqualify the start: the ruling leaves untouched a start
    dated AFTER another balance, and one on the same day is not.

    **Not the loan's recorded start.**
    :attr:`app.services.balance_at._resolution.ResolvedLoan.recorded_start`
    is the date of the loan's first tracking start WHATEVER precedes it, the
    day its record begins (rulings R-R111, R-R114); this is that start only
    when no other balance is dated before it.  A loan with a Record balance
    and then a tracking start has a recorded start and no R-R117 date.

    Args:
        resets: The stream's assertions, in any order.

    Returns:
        The first tracking start's date, or ``None``.
    """
    first = min(
        (reset.on_date for reset in resets if not reset.is_opening),
        default=None,
    )
    if first is None or not any(
        reset.is_tracking_start and reset.on_date == first for reset in resets
    ):
        return None
    return first


def _flag_recharging_starts(
    order: list[tuple[int, object]], first_start: date | None,
) -> list[tuple[int, object, bool]]:
    """Return *order* with each event flagged ``True`` where its reset re-charges.

    The whole of ruling **R-R118**'s trigger, decided over the walk order
    before the walk: a reset re-charges the installment standing when it walks
    (:func:`replay_loan_events`) when ALL of these hold --

    * it is a tracking start on the loan's first tracking start's date
      (*first_start*, :func:`_first_tracking_start`), so a true-up and a
      later start keep ruling R-R72 part (2)'s clearing;
    * no true-up (a Record balance) shares that date.  The ruling's design
      walks a Record balance at its own date, after the standing charge, so
      it clears the installment whichever of the two the loader orders
      first.  The day's closing FIGURE still follows the loader's order (the
      later statement's), as it did before the ruling, where the design
      would close the day on the Record balance: the residual the module
      docstring states.  R-R117's clearing is not disqualified by such a
      true-up (:func:`_first_tracking_start`); this re-charge is;
    * a charge has walked before it and no payment has walked since that
      charge -- the standing installment has had no payment of its own, so a
      payment after the start is that installment's FIRST, not a second one
      that pays pure principal; and
    * the next event after it that is a charge or a payment is a payment,
      recorded or projected (:func:`_cash_before_the_next_charge`), so the
      installment's own payment walks after the start.  Without one, the
      start clears the installment as it always has: nothing pays it, and a
      charge left standing would be paid first by the NEXT installment's
      payment, as arrears.

    A reset leaves "no payment since the charge" as it was, so two tracking
    starts sharing *first_start* both re-charge, the later on its own
    figure.

    Args:
        order: The walk order (:func:`_ordered`).
        first_start: The loan's first tracking start's date, or ``None``.

    Returns:
        ``[(kind, event, recharges), ...]`` in *order*'s order.
    """
    recharge_on = None if any(
        kind == _RESET
        and not event.is_opening
        and not event.is_tracking_start
        and event.on_date == first_start
        for kind, event in order
    ) else first_start
    flagged: list[tuple[int, object, bool]] = []
    unpaid_charge = False
    for index, (kind, event) in enumerate(order):
        if kind == _CHARGE:
            unpaid_charge = True
        elif kind in (_PAYMENT, _PROJECTION):
            unpaid_charge = False
        flagged.append((
            kind,
            event,
            kind == _RESET
            and unpaid_charge
            and event.is_tracking_start
            and event.on_date == recharge_on
            and _cash_before_the_next_charge(order, index),
        ))
    return flagged


def _cash_before_the_next_charge(
    order: list[tuple[int, object]], index: int,
) -> bool:
    """Return whether a payment walks after ``order[index]`` before any charge.

    Resets between are passed over: one after the start clears what stands
    by its own arm whatever the start did.

    Args:
        order: The walk order (:func:`_ordered`).
        index: The position to look past.

    Returns:
        ``True`` when the first charge or payment after *index* is a payment
        (recorded or projected); ``False`` when it is a charge or there is
        none.
    """
    for kind, _event in order[index + 1:]:
        if kind == _CHARGE:
            return False
        if kind in (_PAYMENT, _PROJECTION):
            return True
    return False


def _accrued(
    charge: AccrualCharge,
    balance: Decimal,
    extra_per_period: Decimal,
    boundary: date | None,
) -> _Due:
    """Return what *charge* adds to what stands, accrued on *balance*.

    **The ONE accrual of an installment in the replay**: the CHARGE arm adds
    it to what stands, and the loan's first tracking start re-charges its
    standing installment with it on the balance it states (ruling
    **R-R118**), so one installment cannot be accrued two ways.  A CLOSED
    loan (``balance <= 0``) accrues nothing and impounds nothing (see
    :func:`replay_loan_events` for why that skip is kept); the hypothetical
    *extra_per_period* joins at a charge on or after the projection
    *boundary* only.

    Args:
        charge: The installment.
        balance: The balance its interest accrues on.
        extra_per_period: The what-if extra (``0.00`` for every real read).
        boundary: The stream's :func:`._stream.projection_boundary`.

    Returns:
        The :class:`_Due` the installment adds.
    """
    if _is_closed(balance):
        return _NOTHING_DUE
    return _Due(
        interest=installment_interest(
            balance, charge.period.annual_rate, charge.opens_on,
            charge.on_date, charge.period.convention,
        ),
        escrow=charge.escrow,
        extra=(
            extra_per_period
            if boundary is None or charge.on_date >= boundary
            else _ZERO_MONEY
        ),
    )


def replay_loan_events(
    seed: Decimal,
    stream: LoanEventStream,
    extra_per_period: Decimal = _ZERO_MONEY,
) -> LoanReplay:
    """Replay *stream* from *seed* into every payment's split and every reset's jump.

    **The ONE loan replay in the application** (see the module docstring for the
    rule and for why it is one).  It walks the stream in contract order
    (:func:`_ordered`) -- the recorded facts, then the projections behind them
    -- accumulating each accrual period's charge and allocating each payment's
    cash against whatever stands
    (:func:`~app.utils.money.apply_payment_cash`, the ONE allocation, over
    :func:`~app.utils.money.installment_interest`, the ONE accrual).

    A CLOSED loan (``balance <= 0``) accrues nothing and impounds nothing
    (:func:`_accrued`), so its charge adds nothing to what stands; a RECORDED
    payment that follows is a refund in full, which the allocator's own
    closed-loan arm answers.  A PROJECTED one is never walked: the walk ends at
    the first projection that meets a closed loan (finding **REC-539**; the
    module docstring says why nothing is left to walk by then).

    A CLOSING payment (:class:`._stream.ClosingCash`) is allocated ``balance +
    standing interest + standing escrow``, so its principal is the whole
    balance, its excess ``0.00`` and the loan closes at ``0.00``.  It is a
    projection, so on a loan already closed it is not walked.

    **That skip is a TRANSCRIPTION of the fold it replaced, and no current test
    distinguishes it** -- an adversarial review deleted the skip and all 101
    tests in the loan files stayed green, which is worth recording rather than
    hiding.  The reason it cannot be observed today: a balance reaches ``<= 0``
    only at exactly ``0.00`` (principal caps at the balance), the interest
    on a zero balance is ``0.00`` anyway, and whatever escrow the arm would
    accumulate is discarded by the allocator's own closed-loan arm at the next
    payment, or cleared by the next balance statement first.  It is kept as
    the rule's own statement, that a closed loan is charged nothing, rather
    than left to follow from three other facts.  *Until plan step
    recurrence:R16-f ended the walk at the payoff it also kept
    ``extra_per_period`` out of a closed loan's projected refunds; no
    projection is walked there now.*

    Args:
        seed: The balance the replay starts from.  ``0.00`` for every
            production stream, whose first event is the loan's opening
            assertion -- the ONE seed since plan step recurrence:R16-c-1, when
            the forward fold stopped starting from a balance a separate fold
            had resolved and joined this replay behind the recorded facts.
        stream: The loan's :class:`._stream.LoanEventStream`.
        extra_per_period: A HYPOTHETICAL extra added to the cash once per ACCRUAL
            PERIOD, for the target-date search (``_plan_fold.required_extra``).
            ``0.00`` -- the default, and what every real read passes -- replays
            the stream as it stands.  Per PERIOD rather than per PAYMENT since
            plan step R16-a: added per record, "an extra $100 a month" was $2,600
            a year for a definition paying every fortnight.  Accrues at the
            charges on or after the :func:`._stream.projection_boundary` only: it is
            money not yet paid, so it never reprices a recorded month -- and a
            month skipped behind a later settled payment is a RECORDED month
            since plan step recurrence:R16-c-2 (its charge walks with the
            facts), so an overdue catch-up carries no hypothetical extra.  A
            closing payment carries none either: it pays off the loan.

    Returns:
        The :class:`LoanReplay`.
    """
    balance = seed
    due = _NOTHING_DUE
    standing: AccrualCharge | None = None
    payments: list[PaymentOutcome] = []
    resets: list[ResetOutcome] = []
    boundary = projection_boundary(stream)
    first_start = _first_tracking_start(stream.resets)
    for kind, event, recharges in _flag_recharging_starts(
        _ordered(stream, boundary), first_start,
    ):
        if kind == _PROJECTION and _is_closed(balance):
            # Every recorded fact has walked (``projection_boundary``), so
            # what is left is charges a closed loan does not accrue and
            # payments nobody will make.
            break
        if kind == _CHARGE:
            # Recorded BEFORE the closed-loan test, so a payment always carries
            # its own accrual period's charge -- what governs its rate is a fact
            # about the period, not about whether the period accrued anything.
            standing = event
            if first_start is not None and event.on_date <= first_start:
                # Ruling R-R117: up to the loan's first tracking start, a
                # month's charge REPLACES what stands rather than adding to
                # it, so a month before the start that no payment of its own
                # cleared is dropped -- even when a payment the start holds
                # walks after it and would otherwise pay it, arrears first.
                # On or before, not before: a payment due on the start's own
                # day walks between that day's charge and the start, and it
                # pays that month alone.
                due = _NOTHING_DUE
            due = due.plus(_accrued(event, balance, extra_per_period, boundary))
        elif kind in (_PAYMENT, _PROJECTION):
            split = apply_payment_cash(
                # A closing payment pays the balance and every charge
                # standing, arrears included, and no hypothetical extra:
                # nothing is left for it to pay (see the module docstring).
                balance + due.interest + due.escrow
                if event.closes else event.cash + due.extra,
                balance, due.interest, due.escrow,
            )
            balance = split.balance_after
            due = _NOTHING_DUE
            payments.append(PaymentOutcome(
                event=event,
                charge=standing,
                split=split,
                period=(
                    period_billing(
                        () if stream.calendar is None
                        else stream.calendar.periods,
                        event.on_date,
                    )
                    if standing is None else standing.period
                ),
                is_projected=kind == _PROJECTION,
            ))
        else:
            resets.append(
                ResetOutcome(event=event, balance_before=balance)
            )
            balance = event.balance
            # The assertion supersedes every charge standing before it
            # (ruling R-R72 part (2); reachable since plan step
            # recurrence:R16-c-2 -- see the module docstring) -- save the
            # loan's first tracking start when the standing installment's
            # own payment walks after it: that installment is charged again
            # on the balance the start states (ruling R-R118).
            due = (
                _accrued(standing, balance, extra_per_period, boundary)
                if recharges else _NOTHING_DUE
            )
    return LoanReplay(payments=payments, resets=resets)
