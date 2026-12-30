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
  a loan (the card's closing paragraph, "Never out of a card or a loan";
  :func:`~app.services.transfer_service.accounts_a_transfer_may_leave`, which
  asks the one set the door asks).

**And TRANSFER is shut for money LEAVING an account no transfer may leave**:
on a card's statement a line of money going out is a purchase on the card,
and the pane says so in the door's own sentence.  A payment to the card that
went back out (:attr:`~._bars.CreationBar.PAYMENT_RETURNED`) is told the app
cannot record it at all (:data:`~._verbs.TRANSFER_SHUT_PAYMENT_RETURNED`).

**It is shut too where the door refuses the line's own DAY, whatever account
is picked** (task#5698): a day the bank posts after today, and a day no saved
paycheck holds.  Both are the door's refusals in its own words
(:func:`_day_refusal`).  A refusal that turns on the account picked is not
here: the pane asks it once one is picked
(:func:`~._transfer.transfer_question`).

Read once per pass (:attr:`~._reads.ReviewSet.transfer_ends`), as ids and
names rather than the accounts, for :class:`~._accounts.PassAccounts`'
reason: a pass outlives its own commits.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read, plain
data out, no Flask import.  **One clock read per line**, the status seam's
published predicate (:func:`~app.services.status_seam.day_is_in_the_future`),
asked once when the pass is built, so the card builders that read this value
read no clock.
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

from ._rules import is_inflow
from ._scope import future_line_refusal, no_period_refusal
from ._verbs import TRANSFER_SHUT_NO_OTHER_END, TRANSFER_SHUT_PAYMENT_RETURNED

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Iterable, Mapping

    from app.services.pay_calendar import PayCalendar

    from ._offers import BankLine
    from ._scope import ReviewScope
    from ._transfer import TransferQuestion


#: What a TRANSFER from a bank line is called in the refusals that name the
#: act (:func:`~._scope.no_period_refusal`,
#: :meth:`~._scope.ReviewScope.reject_line_before_books_open`).  One home for
#: the shut tab and the door (:mod:`._transfer`), which raises with it.
TRANSFER_SUBJECT = "this transfer"


def _day_refusal(posted_on: date, calendar: "PayCalendar") -> "str | None":
    """Return why the TRANSFER door refuses a line posted on *posted_on*, or ``None``.

    task#5698 of step#5047.  **The screen's half of two refusals the door
    raises, in the order the door raises them**, which is
    :func:`~._leftovers._add_refusal`'s shape for ADD: the door asks the day
    against today (:func:`~._transfer._graded`) before it asks which paycheck
    holds it (:meth:`~._scope.ReviewScope.period_holding`), and a line posted
    after today AND past the last saved paycheck is told the first.

    **Neither sentence is composed here.**  Both are read from the module the
    door raises them from, :mod:`._scope`; this function is the ORDER and
    the predicates.  The paycheck is the one holding the POSTED day, which is
    the day the door places the transfer by (ruling#5260: the press is on
    this line, so this line's day is the only one there is).

    **Nothing account-dependent is asked**, so nothing here can be wrong for
    one account and right for another: whether the other account's books
    reach the day is the pane's question (:func:`~._transfer
    .transfer_question`).  The day against THIS account's books is not asked
    either: the pass draws no card for a line its books already hold
    (:func:`~._gaps._split_at_books_open`).

    Args:
        posted_on: The day the bank posts the line.
        calendar: The pass's pay calendar, the one the door places by.

    Returns:
        :func:`~._scope.future_line_refusal` for a day after today, else
        :func:`~._scope.no_period_refusal` for a day no saved paycheck holds,
        else ``None``.
    """
    if day_is_in_the_future(posted_on):
        return future_line_refusal(posted_on)
    if calendar.period_containing(posted_on) is None:
        return no_period_refusal(posted_on, TRANSFER_SUBJECT)
    return None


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
            (:class:`~._transfer.TransferQuestion`), or ``None`` where
            :attr:`chosen` is, or where :attr:`refusal` is set.
        refusal: The door's refusal of :attr:`chosen`, drawn under the
            picker where the question would be, or ``None``.  **Reachable by
            an ordinary press** (task#5698): the pane offers an account whose
            books start after the line's day, so that picking it says why
            (:func:`~._transfer.transfer_question`), and a press made
            before that answer came back is refused at Apply.  Without this
            field the page drawn after that press would ask the refused
            question again and raise.
    """

    chosen: "TransferEnd | None"
    question: "TransferQuestion | None"
    refusal: "str | None"


@dataclass(frozen=True)
class TransferTab:
    """What the panel's TRANSFER tab offers for one line.

    Attributes:
        arriving: Whether the money ARRIVED in this account, so came from the
            account the owner picks, rather than leaving for it.  **A field the
            builder states**, for :attr:`~._panel.AddTab.records_a_refund`'s
            reason: the template never asks the line's sign.
        accounts: The accounts the owner may pick, in no order: the tab sorts
            the names it draws.  Never empty: a line with none has its TRANSFER shut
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
    def picks(self) -> str:
        """Return what the picker's choice is called where its sentence is looked up.

        One account can be paid from one line and pay into another, which are two
        sentences (:func:`~._said.said_of_each_pick`).
        """
        return "transfer-from" if self.arriving else "transfer-to"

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
        out_of_here: The sentence refusing a transfer out of the statement's
            own account, or ``None`` where one may leave it.
        sources: The owner's other active accounts a transfer may leave: what
            money ARRIVING here may have come from.
        destinations: The owner's other active accounts: where money LEAVING
            here may have gone.
        day_refusals: The door's refusal of each pass line's own day, or
            ``None`` where it takes the day (:func:`_day_refusal`), keyed by
            the line's id.  **Every line the pass draws a card for is a key**,
            a suggestion's line among them, so :meth:`waits` indexes it and a
            line the pass never asked about raises rather than reading as
            open.  **No default**, for :attr:`~._reads.ReviewSet.answers`'
            reason: an empty map would read as *no day refused*, the value that
            opens a verb the door refuses.
    """

    out_of_here: "str | None"
    sources: "tuple[TransferEnd, ...]"
    destinations: "tuple[TransferEnd, ...]"
    day_refusals: "Mapping[int, str | None]"

    @classmethod
    def of(
        cls, scope: "ReviewScope", lines: "Iterable[BankLine]",
    ) -> "TransferEnds":
        """Read which accounts the pass's transfers may name, and which days it refuses.

        Args:
            scope: The pass: its owner, the account the statement is for, and
                the pay calendar the door places by.
            lines: Every line the pass draws a card for.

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
            out_of_here=unmodeled_source_refusal(
                db.session.get(Account, scope.account_id),
            ),
            sources=tuple(
                TransferEnd(account_id=account.id, name=account.name)
                for account in accounts_a_transfer_may_leave(others)
            ),
            destinations=tuple(
                TransferEnd(account_id=account.id, name=account.name)
                for account in others
            ),
            day_refusals={
                line.line_id: _day_refusal(line.posted_on, scope.calendar)
                for line in lines
            },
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

        **In the door's order**: it asks the account first, so what is shut
        for want of any account comes before what is shut for the line's day
        (:attr:`day_refusals`).

        Returns:
            For money leaving an account no transfer may leave, the door's
            refusal, or for a returned payment the sentence saying the app
            cannot record it; where no account could be the other end, the
            sentence saying so; where the door refuses the line's day, its
            refusal; else ``None``.

        Raises:
            KeyError: For a line the pass drew no card for, which no caller
                holds: each asks of a line :meth:`~._reads.ReviewSet
                .card_subject` or a card builder was handed.
        """
        if not is_inflow(line.amount) and self.out_of_here is not None:
            return TRANSFER_SHUT_PAYMENT_RETURNED if returned else self.out_of_here
        if not self.offered_for(line):
            return TRANSFER_SHUT_NO_OTHER_END
        return self.day_refusals[line.line_id]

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
