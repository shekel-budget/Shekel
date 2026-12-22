"""Which of the owner's accounts a TRANSFER from one bank line may name, and where it is shut.

task#5274 of step#5047 (ruling#5048).  The Transfer pane asks one thing the
line cannot say: which of the owner's other accounts the money moved to or
came from.  The door proves the answer (``_transfer._other_account``); this
is what the pane OFFERS, so it offers no account the door refuses for being
the wrong kind:

* never the statement's own account, nor an archived one, which takes no new
  money (``account_service.list_active_accounts``, the list every account
  picker reads);
* for money ARRIVING here, never an account no transfer may leave: a card or
  a loan (item 13 of the card, :func:`~app.services.transfer_service
  .unmodeled_source_refusal`, which asks the one set the door asks).

**And TRANSFER is shut for money LEAVING an account no transfer may leave**:
on a card's statement a line of money going out is a purchase on the card,
and the pane says so in the door's own sentence.  A payment to the card that
went back out (:attr:`~._bars.CreationBar.PAYMENT_RETURNED`) is told the app
cannot record it at all (:data:`~._verbs.TRANSFER_SHUT_PAYMENT_RETURNED`).

Read once per pass (:attr:`~._reads.ReviewSet.transfer_ends`), as ids and
names rather than the accounts, for :class:`~._accounts.PassAccounts`'
reason: a pass outlives its own commits.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read, plain
data out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.account import Account
from app.services.account_service import list_active_accounts
from app.services.transfer_service import unmodeled_source_refusal

from ._rules import is_inflow
from ._verbs import TRANSFER_SHUT_NO_OTHER_END, TRANSFER_SHUT_PAYMENT_RETURNED

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._offers import BankLine
    from ._transfer import TransferQuestion


@dataclass(frozen=True)
class TransferEnd:
    """One account the owner may name as the other end of a transfer.

    Attributes:
        account_id: The account's id, which the pane submits.
        name: What the owner calls it, which the pane prints.
    """

    account_id: int
    name: str


@dataclass(frozen=True)
class CameBackTransfer:
    """A TRANSFER the last press refused, as its pane is drawn again.

    task#5524 of step#5047, ruling **bank_import:R-BI3**: the card opens on
    TRANSFER with the account its owner picked, and what picking it asks drawn
    in the document, answered as they left it, because with scripting off the
    picker's own request never runs (:func:`~._transfer.transfers_came_back`).

    Attributes:
        chosen: The account the press named, or ``None`` where the pane
            offers it no longer: the picker then opens on none.
        question: What picking it asks now, answered as the press left it
            (:class:`~._transfer.TransferQuestion`), or ``None`` exactly
            where :attr:`chosen` is.
    """

    chosen: "TransferEnd | None"
    question: "TransferQuestion | None"


@dataclass(frozen=True)
class TransferTab:
    """What the panel's TRANSFER tab offers for one line.

    Attributes:
        arriving: Whether the money ARRIVED in this account, so came from the
            account the owner picks, rather than leaving for it.  **A field the
            builder states**, for :attr:`~._panel.AddTab.records_a_refund`'s
            reason: the template never asks the line's sign.
        accounts: The accounts the owner may pick, in the order the accounts
            page sets.  Never empty: a line with none has its TRANSFER shut
            (:meth:`TransferEnds.waits`) and carries no tab.
        came_back: The TRANSFER the last press refused for this line
            (:class:`CameBackTransfer`), or ``None`` on a card nobody has
            pressed, which opens on no account and asks nothing until one is
            picked.
    """

    arriving: bool
    accounts: "tuple[TransferEnd, ...]"
    came_back: "CameBackTransfer | None"

    @property
    def leaving(self) -> bool:
        """Return whether the money LEFT this account for the one picked.

        The complement of :attr:`arriving`, so the pane renders one sentence
        each with no ``else`` (:attr:`~._panel.AddTab.records_a_charge`'s
        partition).
        """
        return not self.arriving

    @property
    def chosen(self) -> "TransferEnd | None":
        """Return the account the picker opens on.

        Returns:
            The account the refused press named, where it is still offered;
            else ``None``, for none (ruling **R-HS**: nothing justifies one
            the owner has not picked).
        """
        return None if self.came_back is None else self.came_back.chosen

    @property
    def question(self) -> "TransferQuestion | None":
        """Return what the pane draws under the picker before anything is picked.

        Returns:
            What the account the refused press named asks, answered as it was
            left; else ``None``, and the picker's own request draws it.
        """
        return None if self.came_back is None else self.came_back.question


@dataclass(frozen=True)
class TransferEnds:
    """The accounts a TRANSFER from this statement's lines may name.

    Attributes:
        out_of_here: The sentence refusing a transfer out of the statement's
            own account, or ``None`` where one may leave it.
        sources: The owner's other active accounts a transfer may leave: what
            money ARRIVING here may have come from.
        destinations: The owner's other active accounts: where money LEAVING
            here may have gone.
    """

    out_of_here: "str | None"
    sources: "tuple[TransferEnd, ...]"
    destinations: "tuple[TransferEnd, ...]"

    @classmethod
    def of(cls, owner_id: int, account_id: int) -> "TransferEnds":
        """Read which accounts a transfer from *account_id*'s lines may name.

        Args:
            owner_id: The user the caller proved owns the account.
            account_id: The account the statement is for.

        Returns:
            The :class:`TransferEnds`: one read of the owner's active
            accounts, each account's type loaded to ask whether a transfer
            may leave it.
        """
        others = tuple(
            account for account in list_active_accounts(owner_id)
            if account.id != account_id
        )
        return cls(
            out_of_here=unmodeled_source_refusal(
                db.session.get(Account, account_id),
            ),
            sources=tuple(
                TransferEnd(account_id=account.id, name=account.name)
                for account in others
                if unmodeled_source_refusal(account) is None
            ),
            destinations=tuple(
                TransferEnd(account_id=account.id, name=account.name)
                for account in others
            ),
        )

    def offered_for(self, line: "BankLine") -> "tuple[TransferEnd, ...]":
        """Return the accounts the pane offers *line* as its other end.

        Args:
            line: The bank line.

        Returns:
            :attr:`sources` for money arriving here, else
            :attr:`destinations`.
        """
        return self.sources if is_inflow(line.amount) else self.destinations

    def named(self, line: "BankLine", account_id: int) -> "TransferEnd | None":
        """Return the offered account *account_id* names, or ``None``.

        Args:
            line: The bank line whose pane asks.
            account_id: The account submitted.

        Returns:
            The :class:`TransferEnd`, or ``None`` where the pane offers no
            such account for this line.
        """
        return next(
            (
                end for end in self.offered_for(line)
                if end.account_id == account_id
            ),
            None,
        )

    def waits(self, line: "BankLine", *, returned: bool) -> "str | None":
        """Return why TRANSFER may not be pressed for *line*, or ``None``.

        Args:
            line: The bank line.
            returned: Whether the line is a payment to this card that went
                back out (:attr:`~._bars.CreationBar.PAYMENT_RETURNED`).

        Returns:
            For money leaving an account no transfer may leave, the door's
            refusal, or for a returned payment the sentence saying the app
            cannot record it; where no account could be the other end, the
            sentence saying so; else ``None``.
        """
        if not is_inflow(line.amount) and self.out_of_here is not None:
            return TRANSFER_SHUT_PAYMENT_RETURNED if returned else self.out_of_here
        if not self.offered_for(line):
            return TRANSFER_SHUT_NO_OTHER_END
        return None

    def tab_for(
        self, line: "BankLine", waits: "str | None",
        came_back: "CameBackTransfer | None",
    ) -> "TransferTab | None":
        """Return what *line*'s TRANSFER tab offers, or ``None`` where it is shut.

        Args:
            line: The bank line.
            waits: Why TRANSFER is shut for it, as its card's offer carries.
            came_back: The TRANSFER the last press refused for it, or
                ``None``.

        Returns:
            The :class:`TransferTab`, or ``None`` where *waits* says the verb
            is shut.
        """
        if waits is not None:
            return None
        return TransferTab(
            arriving=is_inflow(line.amount), accounts=self.offered_for(line),
            came_back=came_back,
        )
