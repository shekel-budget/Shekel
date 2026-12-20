"""
Shekel Budget App -- Debt Strategy Service

Pure-function service for cross-account debt payoff strategy calculations.
Implements three strategies for allocating extra payments across multiple
debts:

  1. Avalanche -- targets the highest interest rate first.  Minimizes
     total interest paid (mathematically optimal).
  2. Snowball -- targets the smallest balance first.  Provides faster
     initial payoffs for psychological motivation.
  3. Custom -- targets debts in a user-specified priority order.

The service receives debt data as DebtAccount instances and returns a
StrategyResult with per-account payoff timelines and aggregate metrics.
No database access, no Flask imports -- this is a pure function service
that the route layer calls with pre-fetched data.

**Every figure is the one loan replay's** (plan step recurrence:R16-f, ruling
plan#3986).  A debt is its loan's CONTRACT line
(:func:`app.services.loan_ledger.contract_line`): its recorded facts, then
every installment its lender still bills, on its own due day, at the rate and
level payment recorded for that day, the term's last closing it.  A strategy
only adds money to those bills and replays them
(:func:`app.services.loan_ledger.replay_loan_stream`), so this page and the
loan pages charge, allocate and close a loan by one rule.  *Until that step
this module amortized with a loop of its own: months counted from the day the
page was opened, the current rate for every future month, no closing payment,
and a 600-month horizon to stop a debt its payment never cleared.  The
contract's last installment closes every loan, so there is nothing for a
horizon to stop.*

**One whole loan at a time, in payoff order** (ruling plan#4930).  Money
reaches a loan only once every loan ahead of it is paid off, so until then
that loan's walk IS its contract line, and what the loans behind the first
free is known before the first is walked.  Each loan is therefore replayed
at most once, over its own bills plus the money the others free
(:func:`_cascade`), and the replay needs no form that steps.

**Money waits for the next bill** (ruling plan#4931).  What a paid-off loan's
last payment did not need, and each later payment it would have taken, is
there on that payment's own day and joins the first bill due on or after it.
It is never counted toward a bill already past, and never sent as a payment
of its own between two bills.
"""

from bisect import bisect_left
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.services.installment_calendar import installment_dates
from app.services.loan_ledger import (
    LoanLedgerWalk,
    PaymentOutcome,
    replay_loan_stream,
)
from app.services.rate_period_engine import period_billing
from app.utils.dates import month_ordinal

ZERO = Decimal("0.00")

# Strategy name constants -- used by the route layer for form values.
STRATEGY_AVALANCHE = "avalanche"
STRATEGY_SNOWBALL = "snowball"
STRATEGY_CUSTOM = "custom"
_VALID_STRATEGIES = frozenset(
    {STRATEGY_AVALANCHE, STRATEGY_SNOWBALL, STRATEGY_CUSTOM}
)

# The reference the strategies are compared with: no strategy at all.  Not a
# form value, so not one of the valid strategies.
AS_BILLED = "as_billed"


@dataclass(frozen=True)
class DebtAccount:
    """A single debt account, as a strategy orders it and pays it.

    Represents one installment loan (mortgage, auto, student, personal,
    HELOC).  The balance and the rate are what the strategies ORDER debts by
    and what the page lists; everything a debt is charged and pays comes off
    its contract line.

    Attributes:
        account_id: Unique identifier for the account.
        name: Display name (e.g., "Mortgage", "Auto Loan").
        current_principal: Balance owed on the day of the read.  Must be
            >= 0.
        interest_rate: Annual interest rate in effect on the day of the
            read, as a decimal (0.065 = 6.5%).  Must be >= 0.
        contract: The loan's contract line
            (:func:`app.services.balance_at.loan_contract_line`).  It names a
            payoff unless the loan owes nothing or its record already reaches
            past its term, which leaves the contract nothing to bill; a
            strategy refuses an active debt of the second kind
            (:func:`_validate_inputs`).
    """

    account_id: int
    name: str
    current_principal: Decimal
    interest_rate: Decimal
    contract: LoanLedgerWalk

    def __post_init__(self):
        """Validate field types and constraints at construction time.

        Catches invalid data immediately rather than producing wrong
        results deep in the cascade.

        Raises:
            TypeError: If a field has the wrong type.
            ValueError: If a numeric field violates its constraint.
        """
        if not isinstance(self.account_id, int):
            raise TypeError(
                f"account_id must be an int, "
                f"got {type(self.account_id).__name__}"
            )
        if not isinstance(self.name, str):
            raise TypeError(
                f"name must be a str, "
                f"got {type(self.name).__name__}"
            )
        if not isinstance(self.current_principal, Decimal):
            raise TypeError(
                f"current_principal must be a Decimal, "
                f"got {type(self.current_principal).__name__}"
            )
        if not isinstance(self.interest_rate, Decimal):
            raise TypeError(
                f"interest_rate must be a Decimal, "
                f"got {type(self.interest_rate).__name__}"
            )
        if self.current_principal < 0:
            raise ValueError(
                f"current_principal must be >= 0, "
                f"got {self.current_principal}"
            )
        if self.interest_rate < 0:
            raise ValueError(
                f"interest_rate must be >= 0, "
                f"got {self.interest_rate}"
            )


@dataclass(frozen=True)
class AccountPayoff:
    """Per-account payoff results from a strategy calculation.

    Attributes:
        account_id: Account identifier.
        name: Display name.
        payoff_month: How many calendar months after the read's month the
            debt is paid off: 0 in the read's own month, 1 in the next.
        payoff_date: The day the paying-off payment is made: its
            installment's due date, or the day after the read for one
            already due.
        total_interest: Total interest paid on this debt from the read to
            its payoff.
        total_paid: Total amount paid (principal + interest) on this
            debt, escrow excluded.
        balance_timeline: Month-end balances for charting.  Index 0 is the
            balance owed on the day of the read, index 1 the balance at the
            end of the month after the read's, etc.  Zero from the payoff
            month through the end of the strategy period, so all accounts
            share the same timeline length.
    """

    account_id: int
    name: str
    payoff_month: int
    payoff_date: date
    total_interest: Decimal
    total_paid: Decimal
    balance_timeline: list[Decimal]


@dataclass(frozen=True)
class StrategyResult:
    """Aggregate results from a debt payoff strategy calculation.

    Attributes:
        per_account: Per-account results in strategy priority order.
        total_interest: Sum of all per-account total_interest.
        total_paid: Sum of all per-account total_paid.
        debt_free_date: The latest per-account payoff_date.
        total_months: The latest per-account payoff_month.
        strategy_name: 'avalanche', 'snowball' or 'custom', or
            :data:`AS_BILLED` for the reference no strategy made.
    """

    per_account: list[AccountPayoff]
    total_interest: Decimal
    total_paid: Decimal
    debt_free_date: date
    total_months: int
    strategy_name: str


@dataclass(frozen=True)
class StrategyRequest:
    """Input parameters for a single debt payoff strategy calculation.

    Attributes:
        debts: List of DebtAccount instances.  Debts with
            current_principal <= 0 are filtered out automatically.
        extra_monthly: Additional monthly payment toward debt reduction.
            Must be >= 0.  Zero means scheduled payments only (a paid-off
            debt's payments still go to the next).
        strategy: One of 'avalanche', 'snowball', 'custom'.
        as_of: The day of the read every debt's contract line was built on.
        custom_order: For custom strategy, account_ids in priority
            order.  Must contain exactly the same IDs as the active
            debts.  Ignored for avalanche and snowball.
    """

    debts: list[DebtAccount]
    extra_monthly: Decimal
    strategy: str
    as_of: date
    custom_order: list[int] | None = None


def _active_debts(debts: Iterable[DebtAccount]) -> list[DebtAccount]:
    """Return the debts that still owe something, refusing one nothing bills.

    Args:
        debts: The caller's debts, in any order.

    Returns:
        Those with current_principal > 0, in the caller's order.

    Raises:
        ValueError: When none is left, or when one's contract line names no
            payoff: its record reaches past its term, so no installment is
            left to bill and no strategy has a payment to add money to.
    """
    active = [debt for debt in debts if debt.current_principal > ZERO]
    if not active:
        raise ValueError(
            "No active debts to process -- all debts have zero or "
            "negative principal, or the debts list is empty."
        )
    for debt in active:
        if debt.contract.payoff is None:
            raise ValueError(
                f"the contract of active debt {debt.name!r} "
                f"(account_id={debt.account_id}) bills no payment after its "
                f"record, so it has no payoff to project"
            )
    return active


def _validate_inputs(
    active_debts: list[DebtAccount],
    extra_monthly: Decimal,
    strategy: str,
    custom_order: list[int] | None,
) -> None:
    """Validate all preconditions before running the strategy algorithm.

    Checks business rules that __post_init__ cannot enforce: cross-field
    constraints, custom order validity, and extra_monthly sign.

    Args:
        active_debts: Debts with current_principal > 0
            (:func:`_active_debts`).
        extra_monthly: Additional monthly payment toward debt reduction.
        strategy: One of 'avalanche', 'snowball', 'custom'.
        custom_order: For custom strategy, account_ids in priority order.

    Raises:
        TypeError: If extra_monthly is not a Decimal.
        ValueError: With a specific, descriptive message for each
            business rule violation.
    """
    if not isinstance(extra_monthly, Decimal):
        raise TypeError(
            f"extra_monthly must be a Decimal, "
            f"got {type(extra_monthly).__name__}"
        )

    if extra_monthly < ZERO:
        raise ValueError(
            f"extra_monthly must be >= 0, got {extra_monthly}"
        )

    if strategy not in _VALID_STRATEGIES:
        raise ValueError(
            f"strategy must be one of {sorted(_VALID_STRATEGIES)}, "
            f"got {strategy!r}"
        )

    if strategy == STRATEGY_CUSTOM:
        _validate_custom_order(active_debts, custom_order)


def _validate_custom_order(
    active_debts: list[DebtAccount],
    custom_order: list[int] | None,
) -> None:
    """Validate custom_order matches the active debts exactly.

    Custom order must contain exactly the same set of account_ids as
    the active debts -- no missing, no extras, no duplicates.

    Args:
        active_debts: Debts with current_principal > 0.
        custom_order: User-provided priority list of account_ids.

    Raises:
        ValueError: If custom_order is None, empty, has duplicates,
            or does not match the active debts.
    """
    if custom_order is None:
        raise ValueError(
            "custom_order is required for custom strategy."
        )

    if not custom_order:
        raise ValueError(
            "custom_order must not be empty for custom strategy."
        )

    # Check for duplicates.
    if len(custom_order) != len(set(custom_order)):
        seen = set()
        duplicates = set()
        for aid in custom_order:
            if aid in seen:
                duplicates.add(aid)
            seen.add(aid)
        raise ValueError(
            f"custom_order contains duplicate account_ids: "
            f"{sorted(duplicates)}"
        )

    active_ids = {d.account_id for d in active_debts}
    order_ids = set(custom_order)

    missing = active_ids - order_ids
    if missing:
        raise ValueError(
            f"custom_order is missing account_ids that are in "
            f"the active debts list: {sorted(missing)}"
        )

    extra = order_ids - active_ids
    if extra:
        raise ValueError(
            f"custom_order contains account_ids not in the "
            f"active debts list: {sorted(extra)}"
        )


def _sort_debts(
    debts: list[DebtAccount],
    strategy: str,
    custom_order: list[int] | None,
) -> list[DebtAccount]:
    """Sort debts according to the selected strategy.

    Deterministic tiebreaking ensures stable ordering for tests:

    - Avalanche: highest interest_rate first.  Ties broken by smallest
      current_principal (optimal: smaller debt first among equal rates).
      Final tiebreaker: account_id ascending.
    - Snowball: smallest current_principal first.  Ties broken by
      highest interest_rate (optimal: save more interest among equal
      balances).  Final tiebreaker: account_id ascending.
    - Custom: ordered by position in custom_order.

    Args:
        debts: Active debts (principal > 0).
        strategy: One of 'avalanche', 'snowball', 'custom'.
        custom_order: For custom strategy, account_ids in priority order.

    Returns:
        A new list of DebtAccount sorted by the strategy's priority.
    """
    if strategy == STRATEGY_AVALANCHE:
        return sorted(
            debts,
            key=lambda d: (
                -d.interest_rate,
                d.current_principal,
                d.account_id,
            ),
        )

    if strategy == STRATEGY_SNOWBALL:
        return sorted(
            debts,
            key=lambda d: (
                d.current_principal,
                -d.interest_rate,
                d.account_id,
            ),
        )

    # Custom: sort by position in custom_order.
    position = {aid: idx for idx, aid in enumerate(custom_order)}
    return sorted(debts, key=lambda d: position[d.account_id])


@dataclass(frozen=True)
class _Money:
    """Cash for whichever debt is being paid off, and the first day it is there.

    Attributes:
        available_on: The day from which a bill can take it.
        amount: How much, ``>= 0``.
    """

    available_on: date
    amount: Decimal


@dataclass(frozen=True)
class _PaidDebt:
    """One debt walked to its payoff.

    Attributes:
        debt: The debt.
        walk: Its contract line, with whatever money joined its bills.
        left_over: What the payment that paid it off did not need.
    """

    debt: DebtAccount
    walk: LoanLedgerWalk
    left_over: Decimal

    @property
    def payoff(self) -> PaymentOutcome:
        """The payment that pays the debt off; a contract line always has one."""
        return self.walk.payoff


def _walked(
    debt: DebtAccount, walk: LoanLedgerWalk, joined: Mapping[date, Decimal],
) -> _PaidDebt:
    """Return *debt* as *walk* pays it off, with what its last payment did not need.

    A payment stating its cash reports that: the replay's ``excess``, the cash
    beyond what closes the loan.  A CLOSING payment states none and pays
    exactly what is owed (:class:`~app.services.loan_ledger.ClosingCash`), so
    what was ready for it is the installment's level payment and the money
    that joined it, and the rest of that is left over -- nothing, where it
    pays more than was ready.  Escrow is in neither figure: a paid-off loan's
    taxes and insurance are still owed, so they are never freed.

    Args:
        debt: An active debt.
        walk: Its contract line, with *joined* in its bills.
        joined: The money that joined each bill, by due date.

    Returns:
        The debt walked to its payoff.
    """
    payoff = walk.payoff
    if not payoff.event.closes:
        return _PaidDebt(debt, walk, payoff.excess)
    ready = payoff.period.period_pi + joined.get(payoff.due_date, ZERO)
    return _PaidDebt(
        debt, walk, max(ready - payoff.interest - payoff.principal, ZERO),
    )


def _as_billed(debt: DebtAccount) -> _PaidDebt:
    """Return *debt* paid only as its lender bills it: its contract line as it stands."""
    return _walked(debt, debt.contract, {})


def _pay(debt: DebtAccount, money: Iterable[_Money]) -> _PaidDebt:
    """Replay *debt*'s contract line with *money* joined to its bills.

    Each amount joins the first bill due on or after the day it is there
    (ruling plan#4931), and the whole line is replayed once.  Money no bill is
    left to take joins nothing, and the closing bill, which pays what is owed
    whatever is ready, takes its money through what it leaves over
    (:func:`_walked`).

    Args:
        debt: An active debt, whose contract line names a payoff.
        money: What may join its bills, in any order.

    Returns:
        The debt walked to its payoff.
    """
    bills = debt.contract.stream.projections
    due_dates = [bill.on_date for bill in bills]
    joined: dict[date, Decimal] = {}
    for cash in money:
        position = bisect_left(due_dates, cash.available_on)
        if position < len(due_dates):
            due = due_dates[position]
            joined[due] = joined.get(due, ZERO) + cash.amount
    walk = replay_loan_stream(replace(debt.contract.stream, projections=[
        bill if bill.closes
        else replace(bill, cash=bill.cash + joined.get(bill.on_date, ZERO))
        for bill in bills
    ]))
    return _walked(debt, walk, joined)


def _freed_by(paid: _PaidDebt, as_of: date, through: date) -> list[_Money]:
    """Return the money *paid* leaves for the next debt once it is paid off.

    What its last payment did not need, then its level payment (principal and
    interest) on each of its later due dates, past its own term too: the owner
    goes on paying the same amount, to another loan.  Only dates after the
    read: a debt one missed payment clears never billed the missed ones behind
    it, and money of a month already gone is not there to pass on, as no extra
    is (:func:`_extra_money`).

    Args:
        paid: The paid-off debt.
        as_of: The day of the read.
        through: The last day any debt is billed; money after it pays nothing.

    Returns:
        One amount per payment, ascending by day.
    """
    calendar = paid.walk.stream.calendar
    return [_Money(paid.payoff.visible_on, paid.left_over)] + [
        _Money(due, period_billing(calendar.periods, due).period_pi)
        for due in installment_dates(
            calendar.origination_date, calendar.payment_day, through,
        )
        if due > max(paid.payoff.due_date, as_of)
    ]


def _extra_money(
    first: DebtAccount, extra_monthly: Decimal, as_of: date, through: date,
) -> list[_Money]:
    """Return the owner's monthly extra, one amount per month, as dated money.

    It goes with the FIRST debt's payment, from that debt's first bill still
    ahead of the read, and keeps that day once the debt is paid off, as the
    debt's own payment does.  So each month from that bill on has one,
    whichever debt it reaches.  The months before it have none: a debt whose
    record is paid ahead has no bill in them for an extra to go with, and a
    bill already due is not joined, its month's extra never having been
    planned.

    Args:
        first: The debt the strategy pays off first.
        extra_monthly: The amount a month.
        as_of: The day of the read.
        through: The last day any debt is billed.

    Returns:
        One amount per month from that bill on, ascending by day.
    """
    calendar = first.contract.stream.calendar
    first_bill = first.contract.stream.projections[0].on_date
    return [
        _Money(due, extra_monthly)
        for due in installment_dates(
            calendar.origination_date, calendar.payment_day, through,
        )
        if due > as_of and due >= first_bill
    ]


def _cascade(
    ordered: list[DebtAccount], extra_monthly: Decimal, as_of: date,
) -> list[_PaidDebt]:
    """Walk every debt to its payoff, in priority order, one whole debt at a time.

    The debt being paid off takes all the money there is: the extra, what the
    debts already paid off free, and what a debt BEHIND it frees by clearing
    on its own bills first.  Nothing else can reach a debt behind it, so each
    of those is still its contract line and what it frees is known.  Money
    there by the payoff day is spent by then -- every bill up to the payoff
    has taken it, and the payoff's own ``left_over`` is the rest -- so only
    later money goes on, with what this debt frees.

    Made-up figures, 0% interest, every bill on one day, $100.00 extra:
    $500.00 paying $200.00 a month, then $1,000.00 paying $100.00.  The first
    takes $300.00 and then $200.00, leaving $100.00 that joins the second's
    bill that day; from the next month the second takes $100.00 + $200.00 +
    $100.00, and clears in month 4.

    Args:
        ordered: Active debts in priority order.
        extra_monthly: The owner's extra a month.
        as_of: The day of the read.

    Returns:
        One walk per debt, in *ordered*'s order.
    """
    through = max(debt.contract.payoff.due_date for debt in ordered)
    as_billed = {debt.account_id: _as_billed(debt) for debt in ordered}
    paid: dict[int, _PaidDebt] = {}
    money = _extra_money(ordered[0], extra_monthly, as_of, through)
    for debt in ordered:
        if debt.account_id in paid:
            continue
        freed_behind = {
            other.account_id: _freed_by(
                as_billed[other.account_id], as_of, through,
            )
            for other in ordered
            if other is not debt and other.account_id not in paid
        }
        current = _pay(debt, [
            *money, *(cash for freed in freed_behind.values() for cash in freed),
        ])
        paid[debt.account_id] = current
        paid_off_on = current.payoff.due_date
        for account_id, freed in freed_behind.items():
            if as_billed[account_id].payoff.visible_on <= paid_off_on:
                paid[account_id] = as_billed[account_id]
                money += freed
        money = [cash for cash in money if cash.available_on > paid_off_on]
        money += _freed_by(current, as_of, through)
    return [paid[debt.account_id] for debt in ordered]


def calculate_strategy(request: StrategyRequest) -> StrategyResult:
    """Calculate a debt payoff strategy across multiple accounts.

    Every debt is paid as its lender bills it, and the extra goes to one debt
    at a time in the strategy's order.  When a debt is paid off, what its last
    payment did not need and each payment it would have taken after that go to
    the next debt, with that debt's next bill.

    Args:
        request: The strategy inputs.  See :class:`StrategyRequest`.

    Returns:
        StrategyResult with per-account payoff timelines and aggregate
        metrics.

    Raises:
        TypeError: If request.extra_monthly is not a Decimal.
        ValueError: If inputs fail validation (empty debts, a debt whose
            contract bills nothing, negative extra, invalid strategy,
            mismatched custom_order).
    """
    active_debts = _active_debts(request.debts)
    _validate_inputs(
        active_debts, request.extra_monthly, request.strategy,
        request.custom_order,
    )
    ordered = _sort_debts(
        active_debts, request.strategy, request.custom_order,
    )
    return _build_result(
        _cascade(ordered, request.extra_monthly, request.as_of),
        request.as_of, request.strategy,
    )


def as_billed_result(
    debts: list[DebtAccount], as_of: date,
) -> StrategyResult:
    """Return what happens with no strategy: each debt paid as its lender bills it.

    The reference every strategy is compared with (ruling plan#4932): the
    contract lines themselves, with no extra and nothing a paid-off debt frees
    passed on, so it says what the loan pages' own contract figures say.  The
    strategies at $0.00 extra still pass a paid-off debt's payments on, so
    against this reference they show what that alone saves.

    Args:
        debts: The debts, in the order to list them; those owing nothing are
            filtered out.
        as_of: The day of the read their contract lines were built on.

    Returns:
        The StrategyResult, named :data:`AS_BILLED`.

    Raises:
        ValueError: For no active debt, or one whose contract bills nothing
            (:func:`_active_debts`).
    """
    return _build_result(
        [_as_billed(debt) for debt in _active_debts(debts)], as_of, AS_BILLED,
    )


def _build_result(
    paid_debts: list[_PaidDebt], as_of: date, strategy: str,
) -> StrategyResult:
    """Assemble a StrategyResult from every debt's walk.

    Args:
        paid_debts: Each debt walked to its payoff, in the order to list them.
        as_of: The day of the read, whose month the months are counted from.
        strategy: Strategy name string.

    Returns:
        A fully populated StrategyResult.
    """
    total_months = max(
        _months_after(as_of, paid.payoff.visible_on) for paid in paid_debts
    )
    per_account = [
        _account_payoff(paid, as_of, total_months) for paid in paid_debts
    ]
    return StrategyResult(
        per_account=per_account,
        total_interest=sum((a.total_interest for a in per_account), ZERO),
        total_paid=sum((a.total_paid for a in per_account), ZERO),
        debt_free_date=max(a.payoff_date for a in per_account),
        total_months=total_months,
        strategy_name=strategy,
    )


def _account_payoff(
    paid: _PaidDebt, as_of: date, total_months: int,
) -> AccountPayoff:
    """Return one debt's figures, read off its walk's payments still to come.

    Args:
        paid: The debt walked to its payoff.
        as_of: The day of the read.
        total_months: How many months the timeline runs.

    Returns:
        The debt's :class:`AccountPayoff`.
    """
    payments = paid.walk.projected_splits
    # The last payment of a month stands for it: payments are in order.
    month_end: Mapping[int, Decimal] = {
        _months_after(as_of, payment.visible_on): payment.balance_after
        for payment in payments
    }
    timeline = [paid.debt.current_principal]
    balance = month_end.get(0, paid.debt.current_principal)
    for month in range(1, total_months + 1):
        balance = month_end.get(month, balance)
        timeline.append(balance)
    interest = sum((payment.interest for payment in payments), ZERO)
    principal = sum((payment.principal for payment in payments), ZERO)
    return AccountPayoff(
        account_id=paid.debt.account_id,
        name=paid.debt.name,
        payoff_month=_months_after(as_of, paid.payoff.visible_on),
        payoff_date=paid.payoff.visible_on,
        total_interest=interest,
        total_paid=interest + principal,
        balance_timeline=timeline,
    )


def _months_after(as_of: date, day: date) -> int:
    """Return how many calendar months *day*'s month is after *as_of*'s."""
    return month_ordinal(day) - month_ordinal(as_of)
