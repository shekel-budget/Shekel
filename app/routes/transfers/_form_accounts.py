"""
Shekel Budget App -- Transfer route package: the accounts the transfer form offers

What each account box of ``transfers/form.html`` lists and which account it
opens on, for the new form and the edit form (step#5006).  The template draws
the answer and decides none of it.

**Nothing decided it until then.**  One list, every active account, filled
both boxes and a line was marked only where a link named an account, so a
browser opened both on the first account by name: the same account on both
sides, and a credit card or a loan wherever its name came first.  Pressing
Create was refused either way.  Now:

* **From** lists the accounts a transfer may leave
  (:func:`~app.services.transfer_service.accounts_a_transfer_may_leave`,
  ruling#6730) and **To** lists every active account: a card and a loan are
  paid into.
* **A new form opens From on the owner's primary account**, the one the grid
  and a new bill's form open on
  (:func:`~app.services.transfer_sources.sources_among`, which the loan and
  investment pages' prompts read too), **and To on none** (ruling#6729), so
  where the money goes is always chosen.
* **A link names an account and this places it** (ruling#6731): From where a
  transfer may leave it, else To.
* **An edit form opens on what is stored**, and each box keeps its stored
  account where the list above leaves it out.
"""

from dataclasses import dataclass

from app.models.account import Account
from app.models.transfer_template import TransferTemplate
from app.models.user import User
from app.services.account_projection import revolving_ids
from app.services.account_service import list_active_accounts, with_its_own
from app.services.transfer_service import accounts_a_transfer_may_leave
from app.services.transfer_sources import sources_among


@dataclass(frozen=True)
class FormAccounts:
    """What the transfer form's two account boxes list, and open on.

    Attributes:
        sources: The accounts From lists, in no order: the template sorts the
            names it draws.
        destinations: The accounts To lists, in no order.
        opens_from: The id From opens on, or ``None`` for the "Choose an
            account" line.
        opens_to: The id To opens on, or ``None`` for the same line.
        needs_another_account: Whether the boxes hold no pair that could be
            saved, which a new form says in a sentence.
        card_ids: Those of *destinations* that are cards, whose lines are marked
            (:func:`~app.services.account_projection.revolving_ids`).
    """

    sources: tuple[Account, ...]
    destinations: tuple[Account, ...]
    opens_from: int | None
    opens_to: int | None
    needs_another_account: bool
    card_ids: frozenset[int]


def accounts_for_a_new_transfer(
    owner: User, *, linked: int | None, linked_to: int | None,
) -> FormAccounts:
    """Return what a new transfer's form offers *owner*, and opens on.

    **From never opens on the account To does.**  A link can name the primary
    account as To (a savings goal on Checking), and From then opens on none
    rather than on a pair the save refuses.

    An id that is not one of the owner's active accounts is ignored, as if no
    link named it: another owner's, an archived one and no account at all are
    not told apart.

    Args:
        owner: The signed-in owner.
        linked: The account a link names for either side (``account=``, the
            Accounts page's menu), or ``None``.
        linked_to: The account a link names as To (``to_account=``, a savings
            goal's), or ``None``.

    Returns:
        The :class:`FormAccounts`.
    """
    accounts = list_active_accounts(owner.id)
    sources = sources_among(owner, accounts)
    offered = {account.id for account in accounts}
    may_leave = {account.id for account in sources.accounts}

    opens_to = linked_to if linked_to in offered else None
    if opens_to is None and linked in offered - may_leave:
        opens_to = linked

    opens_from = linked if linked in may_leave else sources.opens_on_id
    if opens_from == opens_to:
        opens_from = None

    return FormAccounts(
        sources=sources.accounts,
        destinations=tuple(accounts),
        opens_from=opens_from,
        opens_to=opens_to,
        needs_another_account=not sources.accounts or len(accounts) == 1,
        card_ids=revolving_ids(accounts),
    )


def accounts_for_an_edit(template: TransferTemplate) -> FormAccounts:
    """Return what *template*'s edit form offers, and opens on: what is stored.

    **Each box keeps the account it stores, whatever would leave it out
    today** (:func:`~app.services.account_service.with_its_own`): an archived
    account in either, and in From an account re-typed to a card since.
    Without its line a box opens on another account, so a Save that touched
    nothing would move the transfer there.  Only its own box lists it: an
    archived To is no choice in From.

    Args:
        template: The stored definition, owner-checked by the route.

    Returns:
        The :class:`FormAccounts`.
    """
    accounts = list_active_accounts(template.user_id)
    destinations = tuple(with_its_own(accounts, template.newest_to_account))
    return FormAccounts(
        sources=tuple(with_its_own(
            accounts_a_transfer_may_leave(accounts), template.newest_from_account,
        )),
        destinations=destinations,
        opens_from=template.newest_from_account_id,
        opens_to=template.newest_to_account_id,
        needs_another_account=False,
        card_ids=revolving_ids(destinations),
    )
