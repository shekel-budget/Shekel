"""The CONTRACT's cash: each installment a loan still owes, paid as its lender bills it.

Plan step **recurrence:R16-f** (ruling **R-R53**).  A loan's contract line --
what it is charged and pays if every remaining installment is paid as the
contract bills it -- is the ONE replay
(:func:`.._replay.replay_loan_events`) run over the loan's recorded facts
with a third cash source behind them: these projections, beside the plan's
(:attr:`.._stream.LoanEventStream.projections`) and the settled payments.
So the contractual, the planned and the settled views are one fold with
three cash sources, and the contract's figures cannot part from the
balance and the history the same facts give.  Until this step the contract
line was a walk of its own (``amortization_engine.project_forward``), with
its own seed, its own extra clamp and its own closing rule.

Each projection is one installment the record has not reached
(:func:`~app.services.installment_calendar.installment_after` the record's
last event, ruling plan#3382) through the contract's last
(:func:`~app.services.installment_calendar.final_installment_date`):

* its cash is the installment's level P&I and its escrow, read off the
  installment's own charge (:func:`.._charges.contract_charges`, the one
  statement of an installment's rate period and escrow), and the term's last
  is a CLOSING payment (:class:`.._stream.ClosingCash`), which the replay
  resolves to whatever closes the loan when it walks it;
* it is dated at its installment in contract time, and counts from its due
  date or the day after the read, whichever is later
  (:func:`app.utils.plan_landing.landing_day`): an installment due before the
  read that nothing paid is billed the day after the read and splits as its
  installment would, as the plan treats a recurring payment's missed
  occurrence (rulings plan#3983, plan#4029).

The contract LINE is those projections behind the facts, replayed
(:func:`contract_line`), and what the term's last installment bills on a
loan's record is that line's closing payment (:func:`closing_cash`), the
price of a derive-mode payment's last installment (ruling plan#3980).  Both
live in this leaf since that ruling: the line was composed in the balance
seam beside the plan's timeline, where the amount model, a tier below the
seam, could not reach it.

Pure: plain data in, plain values out.  No I/O, no clock, no Flask.  All money
is :class:`~decimal.Decimal`.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.services.installment_calendar import (
    final_installment_date,
    installment_after,
)
from app.utils.money import round_money
from app.utils.plan_landing import landing_day

from ._charges import LoanCalendar, contract_charges
from ._stream import (
    ClosingCash,
    LoanCashEvent,
    LoanEventStream,
    latest_recorded_on,
    with_contract_charges,
)
from ._walk import LoanLedgerWalk, replay_loan_stream

_ZERO_MONEY = Decimal("0.00")


def contract_projections(
    facts: LoanEventStream,
    calendar: LoanCalendar,
    as_of: date,
    standing_extra: Decimal = _ZERO_MONEY,
) -> list[LoanCashEvent]:
    """Return one projection per installment the contract still bills after *facts*.

    The contract's remaining installments as cash events, for the seam to
    append to the facts and replay: every installment from the first due
    strictly after the record's last event
    (:func:`.._stream.latest_recorded_on`: its latest payment's own due date
    or its latest assertion's date) through the term's last.  None is dated
    on or before that event, so the replay never pushes one past a recorded
    fact (:func:`.._stream.projection_boundary`).  A record already past the
    term leaves none.

    Each one's cash is ``round_money(period_pi + escrow + standing_extra)`` of
    its own installment, as its charge states the first two, save the term's
    last, which closes the loan
    (:attr:`.._stream.ClosingCash.WHAT_CLOSES_THE_LOAN`) and so carries no
    extra, nothing being left for one to pay.
    Each is visible from ``max(due, as_of + 1d)``
    (:func:`app.utils.plan_landing.landing_day`), so a missed installment --
    one due before the read, which no record reaches because every
    installment here is after the record's last event -- is billed the day
    after the read at its own installment.  Made-up figures (ruling
    plan#4029's): $3,000.00 at 5% over three months from Jan 15, nothing
    paid, read Mar 20: $1,008.34 due Feb 15 and Mar 15, both visible Mar 21,
    and the closing payment due Apr 15.

    The charges are read from origination, as the stream's own composer
    charges it (:func:`.._stream.with_contract_charges`), so each
    installment's figures come off the one statement of them rather than a
    second lookup of its rate period and escrow.

    Args:
        facts: The loan's recorded stream; its latest recorded fact -- the
            opening assertion at the least, which every production stream
            carries -- is where the contract's remaining installments begin.
        calendar: The loan's contract terms (:class:`.._charges.LoanCalendar`),
            the ones *facts* was charged on.
        as_of: The read's as-of, the day before which no projection counts.
        standing_extra: The extra principal a recurring payment is billed
            with on every installment before the last, a missed one too.
            ``0.00``, the default, is what the lender bills.

    Returns:
        The projections in installment order, each carrying the installment's
        :class:`.._charges.AccrualCharge` as its ``source``.
    """
    first = installment_after(
        calendar.origination_date, calendar.payment_day,
        latest_recorded_on(facts),
    )
    last = final_installment_date(
        calendar.origination_date, calendar.payment_day, calendar.term_months,
    )
    return [
        LoanCashEvent(
            on_date=charge.on_date,
            cash=(
                ClosingCash.WHAT_CLOSES_THE_LOAN if charge.on_date == last
                else round_money(
                    charge.period.period_pi + charge.escrow + standing_extra,
                )
            ),
            source=charge,
            visible_on=landing_day(charge.on_date, as_of),
        )
        for charge in contract_charges(calendar, last)
        if charge.on_date >= first
    ]


def contract_line(
    facts: LoanEventStream, as_of: date, standing_extra: Decimal = _ZERO_MONEY,
) -> LoanLedgerWalk:
    """Return the loan's CONTRACT line: its facts, then each installment it still owes as billed.

    What the loan is charged and pays if every installment the contract
    still bills is paid as the contract bills it: *facts* with the contract's
    remaining installments as its projections (:func:`contract_projections`),
    charged by the one composer from the calendar the facts were charged on
    (:func:`.._stream.with_contract_charges`, ruling **R-R100**) and replayed
    once (:func:`.._walk.replay_loan_stream`).  Handed a pass's facts, the
    fact prefix is that pass's facts walk exactly, as the plan's timeline's is
    (``balance_at._loan_stream.merged_stream``), so the contract line, the
    plan and the history agree on every recorded payment by construction,
    and the term's last installment closes the loan on whatever balance the
    walk reached.  A loan the record paid ahead can clear on an earlier
    installment, and the line ends there (finding **REC-539**).  An
    installment due before the read that nothing paid counts from the day
    after it and splits as its installment would (ruling plan#4029).

    Made-up figures (ruling plan#4029's): $3,000.00 at 5% over three months
    from Jan 15, nothing paid, read on Mar 20.  Feb 15's $1,008.34 and Mar
    15's both count from Mar 21, paying $12.50 and $8.35 of interest; Apr 15
    closes it for $1,008.35, $25.03 of interest in all.

    Args:
        facts: The loan's recorded stream (a pass's: the
            :attr:`.._walk.LoanLedgerWalk.stream` of its memoized walk).
        as_of: The read's as-of, the day before which no projection counts.
        standing_extra: The extra each installment still to come but the
            closing one is billed with (:func:`contract_projections`).
            ``0.00``, the default, is the contract itself; :func:`closing_cash`
            passes its payment's.  An extra an owner only TRIES OUT is never
            this: it starts with the next bill not due yet
            (:mod:`._dated_money`).

    Returns:
        The contract line's :class:`.._walk.LoanLedgerWalk` -- the facts'
        outcomes, then the contract's as projected outcomes.  The facts
        replayed as they stand when they carry no calendar (an account that
        is not a configured loan, whose stream is empty).
    """
    calendar = facts.calendar
    if calendar is None:
        return replay_loan_stream(facts)
    return replay_loan_stream(with_contract_charges(
        replace(facts, projections=contract_projections(
            facts, calendar, as_of, standing_extra,
        )),
        calendar,
    ))


def closing_cash(record: LoanEventStream, standing_extra: Decimal) -> Decimal:
    """Return what the term's last installment bills: what closes the loan on its *record*.

    Ruling **plan#3980** (finding **REC-517**): the last installment of a loan
    is not its level payment, so a derive-mode payment's last installment
    bills what closes the loan on its record, assuming each installment before
    it is paid as billed.  That is the closing payment of the contract line
    (:func:`contract_line`) over the record's facts dated BEFORE that
    installment: its settled payments at the cash each moved and its balance
    assertions, then each installment the record has not reached at its level
    P&I and escrow and the payment's *standing_extra*, which every one of
    those bills carries (``cash_ledger._loan_installment``), then the closing
    payment, which pays the running balance and every charge standing
    (:attr:`.._stream.ClosingCash.WHAT_CLOSES_THE_LOAN`) and carries no extra,
    nothing being left for one to pay.  The line is read on the day of the
    record's last fact before the installment, so every installment after it
    counts on its own due date; the read day moves no figure, since the replay
    reads no visibility.

    **No price reads a price, its own or another's.**  Only an unsettled
    payment is priced, and nothing unsettled is in a record at all: a settled
    one carries the figure its transfer stores as having moved
    (``row_valuation.settled_contribution``).  **Nothing dated on or after
    the installment is read**, so no fact in its own future moves its bill: a
    payment due on the last installment itself, settled or not, is not part
    of the record that installment is billed on.

    Made-up figures (the root-cause check's on plan#1249, re-derived through
    this producer): $200,000.00 at 6% over 360 months, nothing recorded but
    the opening, bills $1,200.14 on its last installment against a level
    payment of $1,199.10; $3,000.00 at 5% over three months bills $1,008.35
    against $1,008.34.  A loan the record has already paid off bills
    ``0.00``, and so does one an earlier installment clears: the line ends
    where the loan is paid off and never reaches the closing payment.  With a
    $100.00 standing extra the second loan's two earlier installments bill
    $1,108.34 and its last $807.10.

    Args:
        record: The loan's recorded stream, carrying the calendar it was
            charged on (:meth:`.._calendars.LoanCalendars.recorded_stream_of`).
        standing_extra: The standing extra the payment being priced bills on
            every installment before the last (``0.00`` when it has none).

    Returns:
        The last installment's cash: the balance it closes plus the interest
        and escrow standing, all of them cents.
    """
    calendar = record.calendar
    last = final_installment_date(
        calendar.origination_date, calendar.payment_day, calendar.term_months,
    )
    before = replace(
        record,
        payments=[event for event in record.payments if event.on_date < last],
        resets=[reset for reset in record.resets if reset.on_date < last],
    )
    return next(
        (
            outcome.cash
            for outcome in contract_line(
                before, latest_recorded_on(before), standing_extra,
            ).projected_splits
            if outcome.event.closes
        ),
        _ZERO_MONEY,
    )
