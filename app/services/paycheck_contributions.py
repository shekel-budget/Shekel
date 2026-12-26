"""What an owner puts into each investment account per paycheck, and the match.

The "you $X / employer $Y" figures a page states beside an account, as ONE
producer (task#4844).  They are two facts, and each is named for
what it is (task#4916, ruling#4915):

    the amount set   = the payroll deduction before every yearly cap
                       + a year of recurring transfers in / the year's paychecks
    this paycheck    = what it really put in, the owner's and the employer's

**The amount set is what every paycheck is planned to put in**, so it is the
figure a what-if is typed over.  It answers for a typical paycheck: a monthly
transfer lands on one paycheck in two or three, so the amount of whichever
paycheck is current would read as nothing on one visit and as the whole
month's money on the next.

**This paycheck's own figure is stated beside it only when a yearly cap cut
it** (:class:`LimitReached`).  One number served for both until then, copied
off the current paycheck after the caps, so once the year's limit was full the
page offered ``$0.00`` as the current amount of a plan paying again from
January.  The employer's is always this paycheck's own.

A ONE-TIME transfer is not in the amount set: it is not what the owner puts in
each paycheck.  It is in the projected balance, which reads the fold, and in
what this paycheck put in.

Beside them it states how much of the year's contribution limit is used so far,
off the same paycheck's record (task#4846), so a page showing the
limit resolves that paycheck once.  There a one-time transfer does count.

It sits above the balance seam because the halves come from two producers
that already exist, the seam's contribution walk
(:func:`app.services.balance_at.current_paycheck_contributions`) and the
recurring commitments' one monthly total
(:func:`app.services.obligations_aggregator.committed_monthly_by_key`), and the
second reads the seam.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.services import balance_at, obligations_aggregator
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import accounts_of
from app.services.recurring_transfer_query import (
    owners_active_recurring_transfer_templates,
)
from app.utils.money import ZERO, round_money


@dataclass(frozen=True)
class LimitReached:
    """What a yearly cap left of the current paycheck.

    Attributes:
        this_paycheck: What the owner really puts in on it: what the cap left
            of the deduction, and the transfers filed under it.
        starts_again: The payday next year the deduction starts again, or
            ``None`` when next year's transfers leave it no room.
    """

    this_paycheck: Decimal
    starts_again: date | None


@dataclass(frozen=True)
class PaycheckContribution:
    """What goes into one account per paycheck.

    Attributes:
        amount_set: The owner's own money as they set it: the payroll
            deduction before every yearly cap, and the recurring transfers in
            spread over the year's paychecks.
        employer: What the employer puts in on the current paycheck.
        year_to_date: How much of the year's contribution limit is used
            through the current paycheck, as
            :attr:`~app.services.balance_at.PaydayContribution.year_to_date`
            counts it: every transfer in and every payroll deduction of that
            paycheck's calendar year.  ``$0.00`` before the first payday, and
            for an account with no yearly limit that no job funds, whose
            transfers nothing counts.
        limit_reached: What the current paycheck put in and when the deduction
            starts again, or ``None`` when no yearly cap cut it and
            :attr:`amount_set` is the whole answer.
    """

    amount_set: Decimal
    employer: Decimal
    year_to_date: Decimal
    limit_reached: LimitReached | None = None


def contributions_per_paycheck(
    accounts: list[Account], ctx: BalanceContext,
) -> dict[int, PaycheckContribution]:
    """Return what each account gets per paycheck, from the owner and the employer.

    Args:
        accounts: The investment and retirement accounts to answer for, the
            pass owner's.
        ctx: The read pass.  Its ``as_of`` names the current paycheck and the
            day each recurring transfer is priced, and its account and end judged, on.

    Returns:
        ``{account_id: PaycheckContribution}``, total over *accounts* and in
        whole cents; ``$0.00`` throughout for an account nothing funds.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is ``None``.
        AmountUnresolvable: When a transfer into an account has no price.
    """
    templates_into: dict[int, list] = {account.id: [] for account in accounts}
    for template in owners_active_recurring_transfer_templates(ctx.user_id):
        goes_to = accounts_of(template).on(ctx.as_of).to_account_id
        if goes_to in templates_into:
            templates_into[goes_to].append(template)
    monthly_in = obligations_aggregator.committed_monthly_by_key(
        templates_into, ctx,
    )
    cadence = ctx.calendar().cadence
    return {
        account_id: _per_paycheck(
            paycheck, cadence.monthly_to_per_paycheck(monthly_in[account_id]),
        )
        for account_id, paycheck in balance_at.current_paycheck_contributions(
            accounts, ctx,
        ).items()
    }


def _per_paycheck(
    paycheck: balance_at.CurrentPaycheck, transfers: Decimal,
) -> PaycheckContribution:
    """Return one account's answer from its paycheck and its recurring transfers.

    Args:
        paycheck: The account's current paycheck, off the balance seam.
        transfers: A year of its recurring transfers in, per paycheck.

    Returns:
        The :class:`PaycheckContribution`.
    """
    record = paycheck.record
    amount_set = round_money(paycheck.amount_set + transfers)
    if record is None:
        return PaycheckContribution(
            amount_set=amount_set, employer=ZERO, year_to_date=ZERO,
        )
    return PaycheckContribution(
        amount_set=amount_set,
        employer=record.employer,
        year_to_date=record.year_to_date,
        limit_reached=LimitReached(
            this_paycheck=record.owners, starts_again=paycheck.starts_again,
        ) if record.is_cut else None,
    )


__all__ = ["LimitReached", "PaycheckContribution", "contributions_per_paycheck"]
