"""The Reconcile page: what needs an answer, what has one, and how far apart the two are.

step#7759, ruling#7757.  :func:`reconcile_page` is the whole page and :func:`lines_now` is any
of its lines as the books hold them, which is what a press answers with.  Both draw a line by
one producer (:func:`~._waiting.waiting_lines`, :func:`~._done.done_on`), so a line reads the
same whichever answered.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.account import Account

from ._came_back import FormEcho
from ._compared import Comparison, comparison
from ._done import DoneLine, DoneList, Listed, done_lines, done_on
from ._facts import Fact, facts
from ._opened_panes import NO_PANES, OpenedPanes, opened_panes
from ._reads import review_set
from ._scope import ReviewScope
from ._waiting import Waiting, waiting_lines

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection

    from app.services.balance_at import BalanceContext
    from app.services.bank_agreement import BankAgreement


@dataclass(frozen=True)
class ReconcilePage:
    """Everything the Reconcile page draws.

    Attributes:
        waiting: The lines with no answer, in their lists.
        done: The lines with one.
        compared: How far apart the bank and Shekel are, or ``None`` where no day can be
            compared yet.
        facts: What the page did not look at or compare, for its explanation.
        opened: The lists of his items drawn in the page, under *On my grid already*.
    """

    waiting: Waiting
    done: DoneList
    compared: "Comparison | None"
    facts: "tuple[Fact, ...]"
    opened: OpenedPanes

    @property
    def is_caught_up(self) -> bool:
        """Return whether no line needs him and the bank and Shekel agree on every day.

        Each can be so without the others: with nothing left to answer, an item typed twice
        still leaves the two apart, and the two can agree on the last day a statement gives a
        balance for with a record of his after it, which nothing has checked (ruling#2346).
        """
        return (
            self.waiting.count == 0 and self.compared is not None
            and self.compared.apart == 0 and self.compared.later_days == 0
        )


@dataclass(frozen=True)
class LinesNow:
    """Some of the page's lines, as the books hold them now.

    Attributes:
        done: Those with an answer.
        waiting: Those with none, in their lists.
        opened: The lists of his items drawn under them.
        gone: The ids of those the page has no longer: a line whose import was taken back
            since, or one of another account.
    """

    done: "tuple[DoneLine, ...]"
    waiting: Waiting
    opened: OpenedPanes
    gone: "tuple[int, ...]"


def reconcile_page(
    scope: ReviewScope, agreement: "BankAgreement | None", *,
    listed: Listed = Listed.SINCE_THE_IMPORT, echo: FormEcho = FormEcho(),
) -> ReconcilePage:
    """Return everything the Reconcile page draws for one account.

    Args:
        scope: The pass.
        agreement: The account's two records day by day, or ``None`` for an account with no
            import.
        listed: Which of the account's answers Done lists.
        echo: What the request's form holds for the lines to draw.

    Returns:
        The :class:`ReconcilePage`.

    Raises:
        ValueError: When *agreement* is another account's.
    """
    if agreement is not None and agreement.account_id != scope.account_id:
        raise ValueError(
            f"The pass is for account {scope.account_id} and the agreement for account "
            f"{agreement.account_id}; one page cannot show one account's lines beside "
            f"another's balances."
        )
    review = review_set(scope)
    waiting = waiting_lines(scope, review, echo)
    compared = comparison(
        agreement, db.session.get(Account, scope.account_id).account_type,
    )
    return ReconcilePage(
        waiting=waiting,
        done=done_lines(scope.owner_id, scope.account_id, listed),
        compared=compared,
        facts=facts(review.bounds, compared),
        opened=opened_panes(scope, review, waiting.line_ids, echo),
    )


def lines_now(
    ctx: "BalanceContext", account_id: int, line_ids: "Collection[int]",
    echo: FormEcho = FormEcho(),
) -> LinesNow:
    """Return some of an account's lines as the books hold them now.

    What a press answers with: a line it answered is in *done*, and one it did not is back in
    its list with the reason.  **The review is worked out only where a line still waits**,
    since it is most of what a page costs and an answered line needs none of it.

    Args:
        ctx: The read pass, which names the owner.
        account_id: The account, which the route proved is his.
        line_ids: The bank lines.
        echo: What the press submitted and the doors refused.

    Returns:
        The :class:`LinesNow`.
    """
    done = done_on(ctx.user_id, account_id, line_ids)
    still = frozenset(line_ids) - {one.line.line_id for one in done}
    if not still:
        return LinesNow(done=done, waiting=Waiting(lines=()), opened=NO_PANES, gone=())
    scope = ReviewScope.build(ctx, account_id)
    review = review_set(scope)
    waiting = waiting_lines(scope, review, echo, still)
    return LinesNow(
        done=done, waiting=waiting,
        opened=opened_panes(scope, review, waiting.line_ids, echo),
        gone=tuple(sorted(still - waiting.line_ids)),
    )
