"""What an owner puts into each investment account per paycheck, and the match.

The "you $X / employer $Y" figure a page states beside an account, as ONE
producer (plan task plan#4844).  It answers for a typical paycheck rather than
for one: a monthly transfer lands on one paycheck in two or three, so the
amount of whichever paycheck is current would read as nothing on one visit and
as the whole month's money on the next.

    you      = this paycheck's payroll deduction, as the year's limit leaves it
               + a year of recurring transfers in / the year's paychecks
    employer = the employer rule over that same "you", at this paycheck's gross

A ONE-TIME transfer is in neither: it is not what the owner puts in each
paycheck.  It is in the projected balance, which reads the fold.

Beside them it states how much of the year's contribution limit is used so far,
off the same paycheck's record (plan task plan#4846), so a page showing the
limit resolves that paycheck once.  There a one-time transfer does count.

It sits above the balance seam because the two halves come from two producers
that already exist, the seam's contribution walk
(:func:`app.services.balance_at.current_paycheck_contributions`) and the
recurring commitments' one monthly total
(:func:`app.services.obligations_aggregator.committed_monthly_by_key`), and the
second reads the seam.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from app.models.account import Account
from app.models.investment_params import InvestmentParams
from app.services import balance_at, growth_engine, obligations_aggregator
from app.services.balance_at import BalanceContext
from app.services.investment_projection import employer_contribution_params
from app.services.recurring_transfer_query import (
    owners_active_recurring_transfer_templates,
)
from app.utils.money import ZERO, round_money


@dataclass(frozen=True)
class PaycheckContribution:
    """What goes into one account per paycheck.

    Attributes:
        employee: The owner's own money: the payroll deduction and the
            recurring transfers in.
        employer: The employer's contribution sized on :attr:`employee`.
        year_to_date: How much of the year's contribution limit is used
            through the current paycheck, as
            :attr:`~app.services.balance_at.PaydayContribution.year_to_date`
            counts it: every transfer in and every payroll deduction of that
            paycheck's calendar year.  ``$0.00`` before the first payday, and
            for an account with no yearly limit that no job funds, whose
            transfers nothing counts.
    """

    employee: Decimal
    employer: Decimal
    year_to_date: Decimal


def contributions_per_paycheck(
    accounts: list[Account],
    ctx: BalanceContext,
    params_by_account: Mapping[int, InvestmentParams],
) -> dict[int, PaycheckContribution]:
    """Return what each account gets per paycheck, from the owner and the employer.

    Args:
        accounts: The investment and retirement accounts to answer for, the
            pass owner's.
        ctx: The read pass.  Its ``as_of`` names the current paycheck and the
            day each recurring transfer is priced and judged ended on.
        params_by_account: ``{account_id: InvestmentParams}``, holding the
            employer rule, for every one of *accounts* that has a row.  The
            walk answers no paycheck for an account without one.

    Returns:
        ``{account_id: PaycheckContribution}``, total over *accounts* and in
        whole cents; ``$0.00`` throughout for an account nothing funds.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is ``None``.
        AmountUnresolvable: When a transfer into an account has no price.
    """
    templates_into: dict[int, list] = {account.id: [] for account in accounts}
    for template in owners_active_recurring_transfer_templates(ctx.user_id):
        if template.to_account_id in templates_into:
            templates_into[template.to_account_id].append(template)
    monthly_in = obligations_aggregator.committed_monthly_by_key(
        templates_into, ctx,
    )
    paychecks = balance_at.current_paycheck_contributions(accounts, ctx)
    cadence = ctx.calendar().cadence

    answers: dict[int, PaycheckContribution] = {}
    for account in accounts:
        paycheck = paychecks[account.id]
        employee = round_money(
            (ZERO if paycheck is None else paycheck.employee)
            + cadence.monthly_to_per_paycheck(monthly_in[account.id])
        )
        # No paycheck on record, or no funding job recorded for the account
        # (developer, 2026-09-04), means no gross to take a percentage of, so
        # the employer puts in nothing.
        employer = ZERO if paycheck is None or paycheck.gross is None else (
            growth_engine.calculate_employer_contribution(
                employer_contribution_params(params_by_account[account.id]),
                employee,
                paycheck.gross,
            )
        )
        answers[account.id] = PaycheckContribution(
            employee=employee,
            employer=employer,
            year_to_date=ZERO if paycheck is None else paycheck.year_to_date,
        )
    return answers


__all__ = ["PaycheckContribution", "contributions_per_paycheck"]
