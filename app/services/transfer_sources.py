"""
Shekel Budget App -- which accounts a page may set a recurring transfer up FROM

A loan's page and an investment account's page each offer to set up the one
recurring transfer that pays into that account, and ask only where the money
comes from.  :func:`sources_into` answers both: the accounts the From box
lists, and the one it opens on.

**One answer since step#5006** (ruling#6730).  Each page wrote its own query,
and each had drifted from the service's rule
(:func:`~app.services.transfer_service.reject_unmodeled_source`): the loan
page's left out loans and kept credit cards, and the investment page's kept
both, so each offered accounts whose transfer is refused.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read, plain
data out, no Flask import.
"""

from dataclasses import dataclass

from app import ref_cache
from app.enums import AcctTypeEnum
from app.models.account import Account
from app.services.account_service import list_active_accounts
from app.services.transfer_service import accounts_a_transfer_may_leave


@dataclass(frozen=True)
class TransferSources:
    """What the From box of a page setting one transfer up lists, and opens on.

    Attributes:
        accounts: The accounts the money may come from.
        opens_on_id: The id of the one the box opens on, or ``None`` where
            the owner has no checking account to open it on.
    """

    accounts: tuple[Account, ...]
    opens_on_id: int | None


def sources_into(destination: Account) -> TransferSources:
    """Return where a transfer into *destination* may come from.

    Args:
        destination: The account the transfer pays into, whose owner's
            accounts are read.

    Returns:
        The :class:`TransferSources`: the owner's other active accounts a
        transfer may leave, and among them the first checking account, by
        the owner's ``sort_order`` and then by name.
    """
    accounts = sorted(
        (
            account for account in accounts_a_transfer_may_leave(
                list_active_accounts(destination.user_id),
            )
            if account.id != destination.id
        ),
        key=lambda account: (account.sort_order, account.name),
    )
    checking_type_id = ref_cache.acct_type_id(AcctTypeEnum.CHECKING)
    return TransferSources(
        accounts=tuple(accounts),
        opens_on_id=next(
            (
                account.id for account in accounts
                if account.account_type_id == checking_type_id
            ),
            None,
        ),
    )
