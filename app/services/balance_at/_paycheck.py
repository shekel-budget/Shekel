"""Balance-at-T seam -- what each paycheck puts into each account.

Not a balance: the contribution tier's own record of a payday
(:class:`~._asset_contributions.PaydayContribution`), published because a page
states it beside the balance it built ("you $X / employer $Y") and a second
resolution of the deduction, the year's limit or the employer match could
disagree with the one the fold credits (plan task plan#4844).  Two reads of it:
the current paycheck (:func:`current_paycheck_contributions`), and every one
through a date (:func:`contribution_schedules`).

**What the deductions are SET to and what this paycheck TOOK are two facts**
(task plan#4916, ruling plan#4915).  They part once the year's limit is full:
``$1,400.00`` is still the amount the owner chose, and ``$0.00`` is what the
paycheck put in.  A page that copied the second as the first offered ``$0.00``
as the current amount of a plan paying ``$1,400.00`` again from January.

The current paycheck is the one the pass's ``as_of`` falls in.  No lever
reaches it (:meth:`~._levers.LeversInForce.governs`), so it is the stored plan's
whatever a page is asking "what if" about, and one read serves every plan point.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.
"""

from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
from app.utils.money import ZERO

from ._asset_contributions import ContributionInputs, PaydayContribution
from ._asset_fold import modelled_fold
from ._inputs import _contribution_inputs_for_accounts, _require_scenario
from ._levers import ProjectionLevers

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, plan task plan#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class CurrentPaycheck:
    """What one account's deductions are set to, and what this paycheck took.

    Attributes:
        amount_set: What the payroll deductions are set to put in per
            paycheck, at this paycheck's pay, before every yearly cap and
            unrounded (:meth:`~app.services.investment_projection
            .AccountPayrollFeed.amount_set_at`).  ``0`` with no
            :attr:`record`.
        record: This paycheck's :class:`PaydayContribution`, or ``None`` when
            the account models no contribution and has no yearly limit, or the
            owner's first payday is still ahead.
        starts_again: When a yearly cap cut this paycheck, the first payday of
            next year that puts payroll money in again; ``None`` when no cap
            cut it, or next year's transfers leave payroll no room.
    """

    amount_set: Decimal = ZERO
    record: PaydayContribution | None = None
    starts_again: date | None = None


def current_paycheck_contributions(
    accounts: list[Account], ctx: BalanceContext,
) -> dict[int, CurrentPaycheck]:
    """Return what the paycheck the pass falls in puts into each account.

    The feeds load once for the set, as :func:`~._forward.forward_balances`
    loads them.  A paycheck past the last saved one is answered as a saved one
    is: the tier walks the owner's projected paydays too.

    Args:
        accounts: The accounts to read, the pass owner's, each with its
            ``account_type`` loaded for the classifier.
        ctx: The read pass.  Its ``as_of`` names the paycheck.

    Returns:
        ``{account_id: CurrentPaycheck}``, total over *accounts*.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is ``None``.
        AmountUnresolvable: When a transfer into an account has no price, as
            its balance would refuse.
    """
    _require_scenario(ctx)
    inputs = _contribution_inputs_for_accounts(accounts, ctx)
    return {
        account.id: _current_paycheck(account, ctx, inputs[account.id])
        for account in accounts
    }


def contribution_schedules(
    accounts: list[Account],
    ctx: BalanceContext,
    through: date,
    levers: Mapping[int, ProjectionLevers] | None = None,
) -> dict[int, tuple[PaydayContribution, ...]]:
    """Return what every paycheck through *through* puts into each account.

    The schedule each account's balance was built from, so a page asking how
    much of a future year's limit the plan uses reads the plan's own answer for
    that year rather than multiplying one paycheck's out (ruling plan#4915).

    Args:
        accounts: The accounts to read, the pass owner's, each with its
            ``account_type`` loaded for the classifier.
        ctx: The read pass.
        through: The last day a payday may fall on.
        levers: What a page asks to assume after the read's now, per account,
            as :func:`~._forward.forward_balances` takes them.  Handed the same
            set and the same last day, both read one fold.

    Returns:
        ``{account_id: records}``, total over *accounts*: one
        :class:`PaydayContribution` per payday from the owner's first, in
        payday order.  Empty for an account that models no contribution and has
        no yearly limit.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is ``None``.
        AmountUnresolvable: When a transfer into an account has no price, as
            its balance would refuse.
    """
    _require_scenario(ctx)
    inputs = _contribution_inputs_for_accounts(accounts, ctx, levers)
    return {
        account.id: _paydays_through(account, ctx, through, inputs[account.id])
        for account in accounts
    }


def _paydays_through(
    account: Account, ctx: BalanceContext, through: date,
    inputs: ContributionInputs,
) -> tuple[PaydayContribution, ...]:
    """Return *account*'s records through *through*, off the fold its balance reads.

    The fold may run further than it was asked to
    (:func:`~._asset_fold.modelled_fold`), so the paydays past *through* are
    dropped here.
    """
    paydays = modelled_fold(account, ctx, through, inputs).tier.paydays
    return paydays[
        :bisect_right(paydays, through, key=lambda entry: entry.payday)
    ]


def _current_paycheck(
    account: Account, ctx: BalanceContext, inputs: ContributionInputs,
) -> CurrentPaycheck:
    """Return *account*'s :class:`CurrentPaycheck`, off the fold its balance reads."""
    paydays = _paydays_through(account, ctx, ctx.as_of, inputs)
    if not paydays:
        return CurrentPaycheck()
    record = paydays[-1]
    [period] = ctx.calendar().projection_axis(record.payday, record.payday)
    return CurrentPaycheck(
        amount_set=inputs.feed.amount_set_at(period),
        record=record,
        starts_again=(
            _first_payday_of_next_year(account, ctx, inputs, record.payday.year)
            if record.is_cut else None
        ),
    )


def _first_payday_of_next_year(
    account: Account, ctx: BalanceContext, inputs: ContributionInputs,
    year: int,
) -> date | None:
    """Return the first payday after *year* that puts payroll money into *account*.

    Every yearly cap is a calendar year's, so nothing a cap stopped starts
    again before January.

    Args:
        account: The account.
        ctx: The read pass.
        inputs: The account's contribution inputs.
        year: The year whose cap is used up.

    Returns:
        The payday, or ``None`` when no payday of the next year puts any in.
    """
    return next((
        entry.payday
        for entry in _paydays_through(
            account, ctx, date(year + 1, 12, 31), inputs,
        )
        if entry.payday.year == year + 1 and entry.employee > ZERO
    ), None)


__all__ = [
    "CurrentPaycheck",
    "contribution_schedules",
    "current_paycheck_contributions",
]
