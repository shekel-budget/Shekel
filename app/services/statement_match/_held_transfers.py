"""What TRANSFER asks before it makes a transfer: ADD's question, with one more place to look.

step#5047, ruling#5258 and ruling#5461.  The Transfer button makes the
transfer a bank line is, and the books may already hold that same money: a
$450.00 card payment planned for the paycheck, and the bank's $500.00 line
paying it, or a $480.00 "Capital One payment" the owner wrote on Checking,
where that line is Checking's.  Made beside either, the money leaves Checking
twice.  So TRANSFER asks
first, and **it asks ADD's question through ADD's producer**
(:func:`~._already_held.already_held`, ruling#5461), with one more place to
look (:class:`~._homes.TransferHome`): the rows named for the line's
merchant on any of the owner's accounts, the transfers between the line's
account and the one the owner named, and the rows another line's suggestion
took that name this merchant.
The owner answers one of two ways:

* **it is that row**: they MATCH the line to it.  A transfer takes the
  bank's amount (:attr:`~._subjects.CandidateRow.figure_is_correctable`),
  unless the other account's statement has already shown it at another;
* **it is separate from all of them**: the press carries the rows they were
  shown, each at its revision
  (:attr:`~._creations.TransferCreation.separate_from`), and the transfer is
  made.

**And as ADD does, it refuses a line the app suggests a row for until its owner
has turned that row down** (:func:`~._adding.reject_suggested_line`): the books
hold that money at the line's own figure, and MATCH is the answer (item 4 of the
card) unless they say it is not that one.

**Asked again at the press, never carried from the page**
(:func:`reject_unanswered`): the review the pass reads once its matches have
landed (:func:`~._batch.apply_reviewed`), so a row written since the page
was drawn, or one the page showed and the owner has edited since, is asked
about rather than passed.  A row this press's own MATCH claimed is no longer
held, and so no longer asked about.

**A transfer only PLANNED is asked about as one recorded is**, where the line
is within :data:`~._pairing.DAY_WINDOW` days of its paycheck, whatever day the
file ends on (a Decision on step#5198): a $500.00 payment the bank shows the
day before the payday it was planned for at $450.00 is asked about.

**Its two misses, stated.**

* A transfer recorded from the WRONG account has no side on this one: $500.00
  planned from Savings to the card, which the bank took from Checking, is made
  a second time unasked (step#6032).
* The same money written as a bill or a deposit on the OTHER account moves the
  other way from this line, and only a row moving the line's way is asked
  about.  That "Capital One payment" on Checking is asked about from
  Checking's line and not from the card's own, which shows the money arriving
  (step#6032).

A card payback was one more (finding#5475) until step#1034 retired the
paybacks.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, no
Flask import, no query.  It READS and never writes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ._adding import Act, reject_suggested_line, reject_unanswered_rows
from ._already_held import already_held
from ._homes import TransferHome

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.models.account import Account
    from app.models.statement_import import BankStatementLine

    from ._already_held import AlreadyHeld
    from ._creations import TransferCreation
    from ._offers import BankLine
    from ._reads import ReviewSet

#: TRANSFER, as the refusals name it.
TRANSFERRING = Act(
    name="TRANSFER", done="made a transfer",
    doing="making a transfer of it", again="press Transfer again",
)


def held_for_transfer(
    review: "ReviewSet", line: "BankLine", other: "Account",
) -> "AlreadyHeld | None":
    """Return the rows *line* could already be, were it made a transfer with *other*.

    The one statement of where TRANSFER looks, for the door and for the
    Transfer pane that draws the question (task#5274).

    Args:
        review: The review the question is asked of.
        line: The bank line, as the review holds it.
        other: The account the owner names as the other end.

    Returns:
        The :class:`~._already_held.AlreadyHeld`, or ``None`` where no row
        could be the line.
    """
    return already_held(
        review.held_rows, line,
        TransferHome(
            other_account_id=other.id, other_account_name=other.name,
        ),
    )


def reject_unanswered(
    review: "ReviewSet",
    creation: "TransferCreation",
    line: "BankStatementLine",
    other: "Account",
) -> None:
    """Refuse to make a transfer of a line the owner has not answered for as it now stands.

    The TRANSFER door calls it after everything it refuses the line, the
    accounts and the day for, and before it writes anything.

    Args:
        review: The review as it stands once the pass's matches have landed.
        creation: What was submitted: the line, the other account, and the
            rows the owner said it is not.
        line: The same line as it stands now, under the door's lock.
        other: The account at the other end, already proved the owner's.

    Raises:
        ValidationError: When a row the app suggests for this line, or
            another it could be, was not answered for, or has changed since:
            its figure or its revision is not the one the owner was shown.
        RuntimeError: When the review holds no card for a line the door let
            through.
    """
    subject = reject_suggested_line(
        review, line, creation.separate_from, TRANSFERRING,
    )
    reject_unanswered_rows(
        held_for_transfer(review, subject.line, other),
        creation.separate_from, line, TRANSFERRING,
    )
