"""Which bank lines may be made a TRANSFER, and which of the owner's accounts one may name.

task#5274 of step#5047 (ruling#5048).  A line's *Transfer* asks one thing the line cannot say:
which of the owner's other accounts the money moved to or came from.  The door proves the
answer (``_transfer._other_account``); this is what the page OFFERS, so it offers no account the
door refuses for being the wrong kind:

* never the statement's own account, nor an archived one, which takes no new money
  (``account_service.list_active_accounts``, the list every account picker reads);
* for money ARRIVING here, never an account no transfer may leave: a card or a loan
  (:func:`~app.services.transfer_service.accounts_a_transfer_may_leave`, which asks the one set
  the door asks).

**And a line has no Transfer where the door would refuse it whatever account is picked**
(:func:`may_transfer`, task#5698), since a control whose submission can never succeed is a
defect.  A refusal that turns on the account picked is not here: the page asks it once one is
picked (:func:`~._transfer.transfer_question`).

Read once per pass (:attr:`~._reads.ReviewSet.transfer_ends`), as ids and
names rather than the accounts, for :class:`~._accounts.PassAccounts`'
reason: a pass outlives its own commits.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read, plain
data out, no Flask import.  **One clock read per line**, the status seam's
published predicate (:func:`~app.services.status_seam.day_is_in_the_future`),
asked once when the pass is built, so what reads this value reads no clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.account import Account
from app.services.account_service import list_active_accounts
from app.services.status_seam import day_is_in_the_future
from app.services.transfer_service import (
    accounts_a_transfer_may_leave,
    unmodeled_source_refusal,
)

from ._sign import is_inflow

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Iterable, Mapping

    from app.services.pay_calendar import PayCalendar

    from ._offers import BankLine
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._transfer import TransferQuestion


#: What a TRANSFER from a bank line is called in the refusals that name the
#: act (:func:`~._scope.no_period_refusal`,
#: :meth:`~._scope.ReviewScope.reject_line_before_books_open`).
TRANSFER_SUBJECT = "this transfer"


def _takes_the_day(posted_on: date, calendar: "PayCalendar") -> bool:
    """Return whether the TRANSFER door takes a line posted on *posted_on*.

    Its two refusals of the line's own day: one the bank posts after today, and one in no
    saved paycheck.  The paycheck is the one holding the POSTED day, which the door places the
    transfer by (ruling#5260).

    **Nothing account-dependent is asked**: whether the other account's books reach the day is
    asked once an account is picked.  The day against THIS account's books is not asked either:
    the pass lists no line its books already hold (:func:`~._gaps._split_at_books_open`).

    Args:
        posted_on: The day the bank posts the line.
        calendar: The pass's pay calendar, the one the door places by.
    """
    return (
        not day_is_in_the_future(posted_on)
        and calendar.period_containing(posted_on) is not None
    )


@dataclass(frozen=True)
class TransferEnd:
    """One account the owner may name as the other end of a transfer.

    Attributes:
        account_id: The account's id, which the page submits.
        name: What the owner calls it, which the page prints.
    """

    account_id: int
    name: str


@dataclass(frozen=True)
class CameBackTransfer:
    """A TRANSFER the last press refused, as it is drawn again.

    task#5524 of step#5047, ruling **bank_import:R-BI3**: the line comes back with its
    *Transfer* open on the account its owner picked, and what picking it asks drawn
    in the document, answered as they left it, because with scripting off the
    picker's own request never runs (:func:`~._transfer.transfers_came_back`).

    Attributes:
        chosen: The account the press named, or ``None`` where the page
            offers it no longer: the picker then opens on none.
        question: What picking it asks now, answered as the press left it
            (:class:`~._transfer.TransferQuestion`), or ``None`` where
            :attr:`chosen` is, or where :attr:`refusal` is set.
        refusal: The door's refusal of :attr:`chosen`, drawn under the
            picker where the question would be, or ``None``.  **Reachable by
            an ordinary press** (task#5698): the page offers an account whose
            books start after the line's day, so that picking it says why
            (:func:`~._transfer.transfer_question`), and a press made
            before that answer came back is refused.  Without this
            field the page drawn after that press would ask the refused
            question again and raise.
    """

    chosen: "TransferEnd | None"
    question: "TransferQuestion | None"
    refusal: "str | None"


@dataclass(frozen=True)
class TransferTab:
    """What one line's *Transfer* offers.

    Attributes:
        arriving: Whether the money ARRIVED in this account, so came from the
            account the owner picks, rather than leaving for it.  **A field the
            builder states**, so the template never asks the line's sign.
        accounts: The accounts the owner may pick, in no order: the page sorts
            the names it draws.  Never empty: a line with none has no Transfer
            (:func:`may_transfer`).
        came_back: The TRANSFER the last press refused for this line
            (:class:`CameBackTransfer`), or ``None`` for a line nobody has
            pressed, which opens on no account and asks nothing until one is
            picked.
    """

    arriving: bool
    accounts: "tuple[TransferEnd, ...]"
    came_back: "CameBackTransfer | None"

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
        """Return what is drawn under the picker before anything is picked.

        Returns:
            What the account the refused press named asks, answered as it was
            left; else ``None``, and the picker's own request draws it.
        """
        return None if self.came_back is None else self.came_back.question

    @property
    def refusal(self) -> "str | None":
        """Return the door's refusal drawn under the picker before anything is picked.

        Returns:
            The door's refusal of the account the refused press named
            (:attr:`CameBackTransfer.refusal`); else ``None``.
        """
        return None if self.came_back is None else self.came_back.refusal


@dataclass(frozen=True)
class TransferEnds:
    """The accounts a TRANSFER from this statement's lines may name.

    Attributes:
        may_leave: Whether a transfer may leave the statement's own account: never a card or
            a loan, where money going out is spending on it.
        sources: The owner's other active accounts a transfer may leave: what
            money ARRIVING here may have come from.
        destinations: The owner's other active accounts: where money LEAVING
            here may have gone.
        takes_day: Whether the door takes each pass line's own day (:func:`_takes_the_day`),
            by the line's id.  **Every waiting line is a key**, one with a suggested match
            among them, so a line the pass never asked about raises rather than reading as
            open.
    """

    may_leave: bool
    sources: "tuple[TransferEnd, ...]"
    destinations: "tuple[TransferEnd, ...]"
    takes_day: "Mapping[int, bool]"

    @classmethod
    def of(
        cls, scope: "ReviewScope", lines: "Iterable[BankLine]",
    ) -> "TransferEnds":
        """Read which accounts the pass's transfers may name, and which days it refuses.

        Args:
            scope: The pass: its owner, the account the statement is for, and
                the pay calendar the door places by.
            lines: Every waiting line of the pass.

        Returns:
            The :class:`TransferEnds`: one read of the owner's active
            accounts, each account's type loaded to ask whether a transfer
            may leave it, and one answer per line about its day.
        """
        others = tuple(
            account for account in list_active_accounts(scope.owner_id)
            if account.id != scope.account_id
        )
        return cls(
            may_leave=unmodeled_source_refusal(
                db.session.get(Account, scope.account_id),
            ) is None,
            sources=tuple(
                TransferEnd(account_id=account.id, name=account.name)
                for account in accounts_a_transfer_may_leave(others)
            ),
            destinations=tuple(
                TransferEnd(account_id=account.id, name=account.name)
                for account in others
            ),
            takes_day={
                line.line_id: _takes_the_day(line.posted_on, scope.calendar)
                for line in lines
            },
        )

    def offered_for(self, line: "BankLine") -> "tuple[TransferEnd, ...]":
        """Return the accounts the page offers *line* as its other end.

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
            line: The bank line.
            account_id: The account submitted.

        Returns:
            The :class:`TransferEnd`, or ``None`` where the page offers no
            such account for this line.
        """
        return next(
            (
                end for end in self.offered_for(line)
                if end.account_id == account_id
            ),
            None,
        )

    def takes(self, line: "BankLine") -> bool:
        """Return whether some account could be the other end of *line*, on its own day.

        Args:
            line: A waiting line of the pass.

        Raises:
            KeyError: For a line the pass never asked about, which no caller holds.
        """
        if not is_inflow(line.amount) and not self.may_leave:
            return False
        return bool(self.offered_for(line)) and self.takes_day[line.line_id]


def may_transfer(review: "ReviewSet", line: "BankLine") -> bool:
    """Return whether one waiting line may be made a transfer.

    The one statement of it, for what the page offers (:func:`transfer_tab`), for which refused
    TRANSFERs come back (:func:`~._transfer.transfers_came_back`), and for the route that draws
    what an account picked asks.  **It is every refusal the door raises of a waiting line
    whatever account is picked** (task#5698): the card's cash back, money leaving an account no
    transfer may leave, no account to pick, and the line's own day.

    **A suggested match is not among them**: its owner may say the line is none of those items,
    and the press then says so (step#7759).

    Args:
        review: The pass.
        line: The bank line.
    """
    return not review.held_rows.cash_back.is_one(line) and review.transfer_ends.takes(line)


def transfer_tab(
    review: "ReviewSet", line: "BankLine", came_back: "CameBackTransfer | None",
) -> "TransferTab | None":
    """Return what one waiting line's *Transfer* offers, or ``None`` where it has none.

    Args:
        review: The pass.
        line: The bank line.
        came_back: The TRANSFER the last press refused for it, or ``None``.
    """
    if not may_transfer(review, line):
        return None
    return TransferTab(
        arriving=is_inflow(line.amount), accounts=review.transfer_ends.offered_for(line),
        came_back=came_back,
    )
