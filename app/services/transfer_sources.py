"""
Shekel Budget App -- which accounts a new recurring transfer may come FROM

Three screens set a new recurring transfer up and ask where its money comes
from: the transfer form, a loan's page and an investment account's page.
:func:`sources_among` answers both halves of that box for all three, the
accounts it lists and the one it opens on; the two pages, which pay into the
account they are about, reach it through :func:`sources_into`.

**One answer since step#5006** (ruling#6729, ruling#6730).  The two pages
wrote their own queries, and each had drifted from the service's rule
(:func:`~app.services.transfer_service.reject_unmodeled_source`): the loan
page's left out loans and kept credit cards, and the investment page's kept
both.  Each also opened on the first checking account by a rule of its own,
which parted from the owner's primary account
(:func:`~app.services.account_resolver.resolve_grid_account`) for an owner
with two checking accounts or a grid that opens elsewhere.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads, plain data
out, no Flask import.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from app.extensions import db
from app.models.account import Account
from app.models.user import User
from app.services.account_resolver import resolve_grid_account
from app.services.account_service import list_active_accounts
from app.services.transfer_service import accounts_a_transfer_may_leave


@dataclass(frozen=True)
class TransferSources:
    """What the From box of a new recurring transfer lists, and opens on.

    Attributes:
        accounts: The accounts the money may come from, in no order: the
            template sorts the names it draws.
        opens_on_id: The id of the one the box opens on, or ``None`` for the
            "Choose an account" line.
    """

    accounts: tuple[Account, ...]
    opens_on_id: int | None


def sources_among(owner: User, accounts: Iterable[Account]) -> TransferSources:
    """Return which of *accounts* a transfer may leave, and which to open on.

    It opens on *owner*'s primary account, the one the grid and a new bill's
    form open on (ruling#6729), or on none where that is not among the
    sources: a credit card, which the grid may open on, or an account
    *accounts* leaves out.  None rather than another account, which would
    guess where the money comes from.

    Args:
        owner: The owner of *accounts*.
        accounts: The accounts to choose among, each with its
            ``account_type`` loaded.

    Returns:
        The :class:`TransferSources`.
    """
    sources = tuple(accounts_a_transfer_may_leave(accounts))
    primary = resolve_grid_account(owner.id, owner.settings)
    return TransferSources(
        accounts=sources,
        opens_on_id=(
            primary.id if primary is not None and primary in sources else None
        ),
    )


def sources_into(destination: Account) -> TransferSources:
    """Return where a transfer into *destination* may come from.

    Args:
        destination: The account the transfer pays into, whose owner's
            accounts are read.

    Returns:
        :func:`sources_among`'s answer over the owner's other active
        accounts.
    """
    return sources_among(
        db.session.get(User, destination.user_id),
        [
            account for account in list_active_accounts(destination.user_id)
            if account.id != destination.id
        ],
    )
