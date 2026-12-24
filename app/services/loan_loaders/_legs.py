"""WHICH transfers are an account's payments, and which of them have HAPPENED.

The half of :mod:`app.services.loan_loaders` that answers *which payments*,
against :mod:`._terms`' *what are this loan's contractual facts*: the payments
that have happened (:func:`settled_payments`), the ones still planned
(:func:`projected_income_legs`), and the scenarios a loan has a payment in
(:func:`scenarios_with_loan_payments`).

A payment INTO an account is the to-side LEG of a transfer into it
(:class:`~app.services.transfer_legs.TransferLeg`): a payment received by a
loan, or a contribution into an investment account.

**A payment has happened when its money arrived, and that is asked of the
money** (step#6231).  :func:`app.services.money_moved.reached_by_transfer` is
the reader every account balance is built on, so a loan and the checking account
that paid it cannot disagree about whether, when or how much.  Until then this
module picked payments by their transfer's status, a second rule for one fact.

**A transfer closed at $0.00 moved nothing, and still settles a month.**  It is a
fact about the PLAN, so it is asked of the plan (:func:`_closed_at_nothing`): a
month closed at nothing has an installment, whose charges go unpaid.  A
:class:`SettledPayment` is one or the other, and says which.

Flask-isolated, reads only, no commits.
"""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import or_

from app.extensions import db
from app.models.transfer import Transfer
from app.services.money_moved import Share, reached_by_transfer
from app.services.transfer_legs import (
    TransferLeg,
    planned_transfer_legs,
    transfer_side_leg,
)
from app.utils.amount_relationships import transfer_period_load_option
from app.utils.balance_predicates import (
    balance_excluded_status_ids,
    is_projected_clause,
    settled_status_ids,
)
from app.utils.kinds_of_day import MovedOn
from app.utils.money import ZERO


@dataclass(frozen=True)
class SettledPayment:
    """One payment into an account that is behind it: money that arrived, or a close at nothing.

    Attributes:
        leg: The transfer's arriving side, whose paycheck and due date say which
            installment it pays.
        arrived: The money that reached the account, or ``None`` where the
            transfer was closed at ``$0.00`` and none did.
    """

    leg: TransferLeg
    arrived: Share | None

    @property
    def amount(self) -> Decimal:
        """What reached the account, ``0.00`` for a close at nothing."""
        return ZERO if self.arrived is None else self.arrived.amount

    @property
    def arrived_on(self) -> MovedOn | None:
        """The day this account's bank took the money in, or ``None`` where none moved."""
        return None if self.arrived is None else self.arrived.side.bank_day


def settled_payments(account_id: int, scenario_id: int) -> list[SettledPayment]:
    """Return an account's payments that have happened, in payment order.

    Every reader of a payment that has happened reads this ONE list, so no two
    can disagree on which those are: the loan replay's event stream
    (:func:`app.services.loan_ledger.loan_event_stream`), the read pass's record
    of it (:meth:`app.services.loan_ledger.LoanCalendars.recorded_stream_of`),
    the contribution pass (``balance_at._recorded_transfers``) and the
    tracking-start refusal (``loan_anchor_service``, ruling **R-BAL155**).

    **It bounds nothing by date, on either end:**

    * no LOWER bound.  The replay walks every payment from origination, because
      a typed balance is a RESET of the running balance and not an exclusion of
      the payments before it.
    * no UPPER bound.  A payment is here the moment its money is recorded, so the
      split between interest and principal is booked with the money.  A reader
      bounds what it SHOWS by the day the money moved
      (:func:`app.services.loan_ledger.payment_visible_on`, finding **N-187**).

    **The order is load-bearing for the replay, and is applied once, here.**  Pay
    period start, then transfer id: two payments due on one day split
    differently in another order, so money that arrived and closes at nothing are
    put in one order before either is read.

    Args:
        account_id: The account receiving the transfers.
        scenario_id: The budget scenario to scope to.

    Returns:
        Its :class:`SettledPayment`\\ s, ascending by ``(pay_period.start_date,
        transfer id)``; ``[]`` when it has none.

    Raises:
        ValueError: As :func:`_closed_at_nothing`.
    """
    return _settled_payments_by_account([account_id], scenario_id).get(
        account_id, [],
    )


def _settled_payments_by_account(
    account_ids: Collection[int], scenario_id: int,
) -> dict[int, list[SettledPayment]]:
    """Return each account's :func:`settled_payments`, keyed by its id.

    That door's body over a set of accounts, which an owner's load
    (:func:`._records.load_loan_records`) runs over every loan at once
    (task#2649): the money that arrived in one statement, the closes at nothing
    in one, and each one's paychecks in one, whatever the number of accounts.

    Args:
        account_ids: The accounts whose payments to load.
        scenario_id: The budget scenario to scope to.

    Returns:
        ``{account id: its payments, in payment order}``; an account with none
        is absent.

    Raises:
        ValueError: As :func:`_closed_at_nothing`.
    """
    payments = [
        SettledPayment(leg=share.plan, arrived=share)
        for share in reached_by_transfer(account_ids, scenario_id)
    ] + [
        SettledPayment(leg=leg, arrived=None)
        for leg in _closed_at_nothing(account_ids, scenario_id)
    ]
    payments.sort(key=lambda payment: (
        payment.leg.pay_period.start_date, payment.leg.transfer.id,
    ))
    by_account: dict[int, list[SettledPayment]] = {}
    for payment in payments:
        by_account.setdefault(payment.leg.account_id, []).append(payment)
    return by_account


def _closed_at_nothing(
    account_ids: Collection[int], scenario_id: int,
) -> list[TransferLeg]:
    """Return the arriving sides of the transfers into *account_ids* closed at ``$0.00``.

    **Asked of the plan, because no money moved** (the Decision on step#6231): the
    owner closed the month at nothing, no table of money holds a trace of it, and
    the reader of money that moved never answers with a ``$0.00`` movement.  Such a
    close is dated by the installment it skips (ruling **R-BAL139**,
    :func:`app.services.loan_ledger.payment_visible_on`).

    **It refuses a transfer no half of an account's payments could hold.**  One is
    planned (Projected, :func:`projected_income_legs`), out of every balance
    (Cancelled), or settled, whose money arrived or was nothing.  Another kind of
    status would fall out of the loan's schedule and balance in silence, so a
    transfer carrying one is loaded here and refused by name.

    Args:
        account_ids: The accounts the transfers are into.
        scenario_id: The budget scenario to scope to.

    Returns:
        One :class:`~app.services.transfer_legs.TransferLeg` per live transfer,
        in no order.

    Raises:
        ValueError: A transfer carries a status that is neither settled nor
            ``Projected`` nor out of every balance.
    """
    settled_ids = settled_status_ids()
    transfers = (
        db.session.query(Transfer)
        .options(transfer_period_load_option())
        .filter(
            Transfer.to_account_id.in_(account_ids),
            Transfer.scenario_id == scenario_id,
            Transfer.is_deleted.is_(False),
            ~Transfer.status_id.in_(balance_excluded_status_ids()),
            ~is_projected_clause(Transfer),
            or_(
                Transfer.settled_figure == ZERO,
                ~Transfer.status_id.in_(settled_ids),
            ),
        )
        .all()
    )
    for transfer in transfers:
        if transfer.status_id not in settled_ids:
            raise ValueError(
                f"transfer {transfer.id} into account "
                f"{transfer.to_account_id} carries "
                f"status_id {transfer.status_id}, which is neither settled nor "
                f"Projected: nothing says whether the payment has happened"
            )
    return [
        transfer_side_leg(transfer, is_income=True) for transfer in transfers
    ]


def projected_income_legs(
    account_id: int, scenario_id: int,
) -> list[TransferLeg]:
    """Return a loan's PROJECTED payments as legs of their parents, in payment order.

    The forward analogue of :func:`settled_payments`: one
    :class:`~app.services.transfer_legs.TransferLeg` per live
    still-projected transfer INTO the account, derived from the parent row
    in ``budget.transfers`` (ruling **R-BAL13**), through
    :func:`~app.services.transfer_legs.planned_transfer_legs`.  It was
    ``projected_income_shadows``, the shadow-income query narrowed to the
    PROJECTED status, until plan step **balance:X-bi-6a**; the payment
    RECORDS a loan's forward projection folds (plan step C6, the PLANNED
    tier) are the parents now, and from then on the shadow rows had no
    projected reader left.

    **No payment is in both lists, and none in neither** (ruling
    **R-BAL140**), which is what lets the C6c settled-slot de-dup stay
    deleted.  This list takes the Projected transfers; :func:`settled_payments`
    takes the money that arrived and the closes at nothing.  The status-band
    rule (:mod:`app.side_band_infrastructure`) refuses at commit a transfer that
    is Projected and holds a record of money, or is settled above ``$0.00`` and
    holds none (``TestTheSettledHalfComplementsThePlanHalf`` grades the two
    lists over every state).

    **The income side is the TO-side.**  The leaf loader returns every leg the
    account is on; a payment INTO the account is the leg whose parent names
    it as ``to_account_id``, which is the same rule the transfer service
    wrote as the income shadow's TYPE until plan step balance:X-bi-6-4d-2
    deleted the shadows.  A transfer OUT of a loan account is
    not a payment and is not returned.

    Carries no period bound and NO cash: the plan builder prices the legs
    (:func:`app.services.cash_ledger.amounts_by_key`, one set) and dates each
    (:func:`loan_payment_due_date`, which takes a leg) as the plan is
    assembled.  It reads no escrow per payment: the loan's calendar charges
    escrow by installment (plan step R16-a).  Beside the transfers it loads
    ``Transfer.pay_period`` alone, because THIS function reads it -- it is
    the sort key; a caller that prices the legs leaves their pricing inputs
    to the amount model's door, which loads what pricing reads
    (ruling#4121).

    Args:
        account_id: The loan account whose projected payments to load.
        scenario_id: The budget scenario to scope to.

    Returns:
        Every projected leg into the account, ascending by
        ``(pay_period.start_date, transfer id)``; ``[]`` when the loan has no
        projected payment.
    """
    legs = [
        leg for leg in planned_transfer_legs(
            account_id, scenario_id, options=(transfer_period_load_option(),),
        )
        if leg.is_income
    ]
    legs.sort(key=lambda leg: (leg.pay_period.start_date, leg.transfer.id))
    return legs


def scenarios_with_loan_payments(loan_account_id: int) -> list[int]:
    """Return the scenarios that carry a payment for a loan.

    The distinct ``scenario_id`` set over the live transfers INTO the loan,
    which the tracking-start door, its one caller, reads the money days of
    (``loan_anchor_service._earliest_payment_moved_on``, rulings **R-R114**,
    **R-R115**): a tracking start is a fact of the loan ACCOUNT and re-bases
    its walk in every scenario the loan has a payment in, so a payment in any
    one of them contradicts it.  It read the loan's non-deleted income SHADOWS
    until plan step balance:X-bi-6-4b; every live transfer carried one live
    income shadow in its own scenario then (Transfer Invariants 1 and 3), so
    the two sets were one (measured equal on the 2026-09-23 21:17 production
    dump).  A projected-only scenario is included: the set is of payments,
    not of payments that moved, and the caller reads only the settled
    payments of each.

    *It lived in the loan posting package until task#3133*, whose
    loan-global re-sync walked the same set (adding the owner's baseline) to
    re-post a loan's corrections in each scenario; that task deleted the
    re-sync with the stored ledger's other writers, and moved the query here
    first, beside the leg loaders the tracking-start door reads it with.

    Args:
        loan_account_id: The loan whose payment scenarios to enumerate.

    Returns:
        The distinct scenario ids, ascending.
    """
    rows = (
        db.session.query(Transfer.scenario_id)
        .filter(
            Transfer.to_account_id == loan_account_id,
            Transfer.is_deleted.is_(False),
        )
        .distinct()
        .all()
    )
    return sorted(row[0] for row in rows)
