"""WHOSE statement a review pass reads, and WHERE its spending is budgeted.

task#5051 of ``bank_import:X-hf`` (card step#1242), closing
finding#1511.  A pass had one account for two questions, and they are two facts:

* **the account the STATEMENT is for** -- whose lines these are, whose money
  each one moved, whose rows a line can match and whose balance the bank
  states;
* **the accounts the owner BUDGETS that spending on** -- where the envelopes a
  line can be filed into sit, which recurring envelopes a merchant's standing
  answer can name, and where an envelope made for a line goes.

On a checking account with no card they are the same account, which is why one
field served.  On a credit card they are not: the groceries bought on the card
come out of the Groceries envelope on Checking (design
``docs/design/credit_card_from_scratch.md`` 3.2), so a card's pass that budgets
on the card offers no envelope at all, and an envelope made for a line would
sit on the card, where nothing plans a paycheck.

**The budget accounts are the owner's checking and its cards TOGETHER, when the
statement's account is one of them**
(:meth:`~app.services.cash_flow_set.CashFlowSet.seen_from`, the rule the grid
reads its rows by): a row of any of them is one of the paycheck's rows, and
``entry_service.create_entry`` admits a purchase naming any of them under a row
of any other (ruling **R-CC37**).  An account outside that set, a savings
account or one the owner has archived, budgets on itself alone.

**Ids and not the accounts themselves**, because a pass outlives its own
commits: a door commits an act and renders the answer after, which expires
every row the session holds, and a value read back through an expired row is
re-read at a second instant.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, a frozen dataclass out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.extensions import db
from app.models.account import Account
from app.models.user import User
from app.services.account_resolver import resolve_cash_flow_set
from app.services.cash_flow_set import CashFlowSet
from app.services.movement_account import archived_refusal


@dataclass(frozen=True)
class PassAccounts:
    """The accounts one pass over one statement reads and budgets on.

    **One value holding the owner too**, so no reader can pair one owner's
    rules with another's accounts: everything that needs any of the three takes
    this.

    Attributes:
        owner_id: The user the caller proved owns the statement's account.
        statement_id: The account the statement is for.  Every line, match,
            movement and balance the pass touches is this account's.
        statement_name: What the owner calls that account, for a sentence
            that has to tell it from another of theirs
            (:attr:`~._already_held.AlreadyHeld.what_to_do`).
        add_refusal: Why nothing new can be added as a purchase from this
            statement, or ``None`` where it can: its account is archived
            (:func:`~app.services.movement_account.archived_refusal`, step#5116).
            Matching, skipping and undoing a match are about money the books
            already hold and stay open.
        budget_ids: The accounts whose envelopes this statement's spending can
            be filed into, never empty, the owner's PRIMARY account first where
            the statement's account is one of the owner's checking-and-cards
            set.  It holds :attr:`statement_id` always.
    """

    owner_id: int
    statement_id: int
    statement_name: str
    add_refusal: "str | None"
    budget_ids: "tuple[int, ...]"

    @classmethod
    def of(cls, owner_id: int, account_id: int) -> "PassAccounts":
        """Return the accounts a pass over *account_id*'s statement works on.

        **The owner's set with no override**: a page's ``?account_id=`` moves
        the grid's balance line and never where a statement's spending is
        budgeted, so the owner's saved primary is the one asked.  The ``User``
        read is an identity-map hit when the owner is the requester.

        Args:
            owner_id: The user the caller proved owns the account.
            account_id: The account the statement is for.

        Returns:
            The :class:`PassAccounts`.  An owner with no account the grid can
            show has no set (:func:`~app.services.account_resolver
            .resolve_cash_flow_set`), and the statement's account budgets on
            itself.
        """
        account = db.session.get(Account, account_id)
        owned = resolve_cash_flow_set(
            owner_id, db.session.get(User, owner_id).settings,
        )
        budget = (
            CashFlowSet.single(account) if owned is None
            else owned.seen_from(account)
        )
        archived = archived_refusal(account, "purchase")
        return cls(
            owner_id=owner_id, statement_id=account_id,
            statement_name=account.name,
            add_refusal=None if archived is None else f"{archived}.",
            budget_ids=budget.member_ids,
        )

    @property
    def new_envelope_id(self) -> int:
        """Return the account an envelope made for a line of this statement sits on.

        The FIRST budget account: the owner's PRIMARY one, which is the grid's
        default account and so Checking only while the owner leaves it so, for
        that account's statement and for a card's; and the statement's account
        itself for one that budgets on itself.  The purchase filed into it names
        :attr:`statement_id` all the same.
        """
        return self.budget_ids[0]
