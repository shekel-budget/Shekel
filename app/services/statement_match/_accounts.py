"""WHOSE statement a review pass reads, and WHICH envelopes its lines may go in.

task#5051 of ``bank_import:X-hf`` (card step#1242), closing finding#1511.  A pass
had one account for two questions, and they are two facts:

* **the account the STATEMENT is for** -- whose lines these are, whose money
  each one moved, whose rows a line can match and whose balance the bank
  states;
* **the accounts whose ENVELOPES a line may go in** -- which ones the page
  offers, which a merchant's standing answer can name, and which account an
  envelope made for a line sits on.

On a checking account with no card they are the same account, which is why one
field served.  On a credit card they are not: the groceries bought on the card
come out of the Groceries envelope on Checking (design
``docs/design/credit_card_from_scratch.md`` 3.2).

**A line may go in any envelope a purchase on that account may be filed under
by hand** (step#5116, a recorded Decision): the purchase door's own rule, asked
of the account rather than of the envelope
(:func:`~app.services.movement_account.purchase_row_accounts`), so the page and
the door cannot part.  It was the owner's checking and its cards together, read
off the account Settings says the grid opens on, so naming another account
there stopped a card's answers with nothing said.

**An envelope made for a line goes on the account the money leaves** (step#5116,
a recorded Decision): the statement's own, or for a card the account that pays
it, which its one payment says
(:func:`~app.services.card_payoff.payer_account_id`).

**Ids and not the accounts themselves**, because a pass outlives its own
commits: a door commits an act and renders the answer after, which expires
every row the session holds, and a value read back through an expired row is
re-read at a second instant.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, a frozen dataclass out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from app.extensions import db
from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_payoff import payer_account_id
from app.services.movement_account import (
    archived_refusal,
    owner_accounts,
    purchase_row_accounts,
)


@dataclass(frozen=True)
class PassAccounts:
    """The accounts one pass over one statement reads and files into.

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
        envelope_account_ids: The accounts whose envelopes a line of this
            statement may go in, the statement's own first and never absent.
    """

    owner_id: int
    statement_id: int
    statement_name: str
    add_refusal: "str | None"
    envelope_account_ids: "tuple[int, ...]"

    @classmethod
    def of(cls, owner_id: int, account_id: int) -> "PassAccounts":
        """Return the accounts a pass over *account_id*'s statement works on.

        Args:
            owner_id: The user the caller proved owns the account.
            account_id: The account the statement is for.

        Returns:
            The :class:`PassAccounts`, off one read of the owner's accounts.
        """
        owner = owner_accounts(owner_id)
        account = owner.by_id[account_id]
        archived = archived_refusal(account, "purchase")
        return cls(
            owner_id=owner_id, statement_id=account_id,
            statement_name=account.name,
            add_refusal=None if archived is None else f"{archived}.",
            envelope_account_ids=tuple(
                one.id for one in purchase_row_accounts(account, owner)
            ),
        )

    @cached_property
    def new_envelope_id(self) -> int:
        """Return the account an envelope made for a line of this statement sits on.

        The statement's own, or for a card the account that pays it.  The
        purchase filed into it names :attr:`statement_id` all the same.

        **Worked out when a new envelope is first asked about**, and once for
        the pass: only a card has a second account to read, and only a line
        that makes an envelope needs it.

        Raises:
            RuntimeError: When the statement is a card's and the card has no
                payment, which no door makes
                (:func:`~app.services.card_payoff.payer_account_id`).
        """
        account = db.session.get(Account, self.statement_id)
        return payer_account_id(account) if is_revolving(account) else account.id
