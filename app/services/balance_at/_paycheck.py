"""Balance-at-T seam -- what the CURRENT paycheck puts into each account.

Not a balance: the contribution tier's own record of one payday
(:class:`~._asset_contributions.PaydayContribution`), published because a page
states it beside the balance it built ("you $X / employer $Y") and a second
resolution of the deduction, the year's limit or the employer match could
disagree with the one the fold credits (plan task plan#4844).

The paycheck is the one the pass's ``as_of`` falls in.  No lever reaches it
(:meth:`~._levers.LeversInForce.governs`), so it is the stored plan's whatever
a page is asking "what if" about, and one read serves every plan point.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.
"""

from app.models.account import Account

from ._asset_contributions import PaydayContribution
from ._asset_fold import payday_contribution_on
from ._context import BalanceContext
from ._inputs import _contribution_inputs_for_accounts, _require_scenario


def current_paycheck_contributions(
    accounts: list[Account], ctx: BalanceContext,
) -> dict[int, PaydayContribution | None]:
    """Return what the paycheck the pass falls in puts into each account.

    The feeds load once for the set, as :func:`~._forward.forward_balances`
    loads them.  A paycheck past the last saved one is answered as a saved one
    is: the tier walks the owner's projected paydays too.

    Args:
        accounts: The accounts to read, the pass owner's, each with its
            ``account_type`` loaded for the classifier.
        ctx: The read pass.  Its ``as_of`` names the paycheck.

    Returns:
        ``{account_id: PaydayContribution | None}``, total over *accounts*.
        ``None`` for an account that models no contribution and has no yearly
        limit, and for every account while the owner's first payday is still
        ahead.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is ``None``.
        AmountUnresolvable: When a transfer into an account has no price, as
            its balance would refuse.
    """
    _require_scenario(ctx)
    feeds = _contribution_inputs_for_accounts(accounts, ctx)
    return {
        account.id: payday_contribution_on(
            account, ctx, ctx.as_of, feeds[account.id],
        )
        for account in accounts
    }


__all__ = ["current_paycheck_contributions"]
