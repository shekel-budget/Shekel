"""Which of the owner's rows a card's cash-back line may be matched to.

step#1038's task#6256.  A line the card's own statement calls cash back is a
redemption, and only an entry under the card's one Cash back item is one
(ruling#5568).  The ADD door records such a line there.  MATCH did not ask: it
suggested, offered and took any row at the line's figure, so a card holding
$30.00 of cash back whose $25.00 redemption was matched to an income row still
read $30.00, where it holds $5.00.

**One rule, and it runs from the LINE to the ROW**
(:meth:`CashBackLines.may_match`): a cash-back line may be matched to an entry
under the item and to nothing else.  A redemption recorded by hand may be
matched to any line, because a source may not call its own line cash back.

**Three readers ask it**: what the page suggests
(:func:`propose_for_the_page`); what the MATCH pane lists and the card says of
the other rows (:mod:`._already_held`); and what may be written
(:func:`reject_not_a_redemption`, :func:`reject_a_new_row`), asked by
:func:`~._accept.record_match`, the one function that writes a match, so no
door can write one that breaks the rule.  The pane's preview of that act asks
the same.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
plain data out, no Flask import, no writes.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
from typing import TYPE_CHECKING

from app.exceptions import ValidationError
from app.services.card_cash_back import RedeemedUnder, redeemed_under

from ._propose import ProposedMatches, propose

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.models.statement_import import BankStatementLine

    from ._landing import DifferenceLanding
    from ._offers import BankLine
    from ._scope import ReviewScope
    from ._sides import MatchSides
    from ._subjects import CandidateRow
    from ._vocabulary import FiledMerchants


@dataclass(frozen=True)
class CashBackLines:
    """Which of one statement's lines are its card's cash back, and what may explain one.

    Attributes:
        filed: What the account's sources say of its merchants, which is what
            says a line is cash back
            (:meth:`~._vocabulary.FiledMerchants.redeems_cash_back`).
        account_id: The account the statement is for: the card, wherever a
            line of it is cash back.
    """

    filed: "FiledMerchants"
    account_id: int

    @classmethod
    def of(cls, scope: "ReviewScope") -> "CashBackLines":
        """Return the rule for one pass, reading the card's item as it stands now.

        **Not a property of the pass's scope**: which lines are cash back
        cannot change while a pass runs, and the item can, since the first
        redemption an ADD records makes it.  So every write asks a new one, and
        a review keeps the one it was drawn under
        (:attr:`~._already_held.HeldRows.cash_back`), whose rows are of that
        moment too.

        Args:
            scope: The pass.

        Returns:
            The :class:`CashBackLines`.
        """
        return cls(filed=scope.filed, account_id=scope.account_id)

    @cached_property
    def under(self) -> RedeemedUnder:
        """Return the item this card's redemptions are entries under.

        Read when first asked, so a statement with no cash-back line to
        explain reads nothing (:func:`~app.services.card_cash_back
        .redeemed_under`).
        """
        return redeemed_under(self.account_id)

    def is_one(self, line: "BankLine | BankStatementLine") -> bool:
        """Return whether *line* is this card's cash back, in either direction.

        Args:
            line: The line, as the screen holds it or as the door loaded it.

        Returns:
            Whether it is one.
        """
        return self.filed.redeems_cash_back(line.merchant_id)

    def is_a_redemption(self, row: "CandidateRow") -> bool:
        """Return whether *row* is an entry under this card's Cash back item.

        By the item's id and never by a name.  Cash back the card took back is
        one too: an entry above zero there (task#5679).

        Args:
            row: One of the account's rows.

        Returns:
            Whether it is one; ``False`` for every row before the card has an
            item.
        """
        item_id = self.under.item_id
        return item_id is not None and row.envelope_definition_id == item_id

    @property
    def only_to(self) -> str:
        """Return what a cash-back line can be matched to, after *it can be matched*."""
        return (
            f"only to cash back recorded under this card's {self.under.item} "
            f"item"
        )

    def may_match(
        self, line: "BankLine | BankStatementLine", row: "CandidateRow",
    ) -> bool:
        """Return whether *line* may be matched to *row* at all.

        Args:
            line: The bank line.
            row: One of the account's rows.

        Returns:
            ``True`` for every line but a cash-back one, which may be matched
            to a redemption alone.
        """
        return not self.is_one(line) or self.is_a_redemption(row)


@dataclass(frozen=True)
class PageMatches:
    """What the page suggests, and the rows a cash-back line was turned away from.

    Attributes:
        cash_back: The rule they were found under.
        matches: The suggestions, and what the search declined or skipped.
        turned_away: The rows the search paired a cash-back line with and may
            not suggest for it, by the line's id.  **They could be the same
            money written down as something else**, so the card names them and
            an import files nothing over them
            (:func:`~._already_held.already_held`).
    """

    cash_back: CashBackLines
    matches: ProposedMatches
    turned_away: "dict[int, tuple[CandidateRow, ...]]"


def propose_for_the_page(
    payments: ProposedMatches, lines: "list[BankLine]",
    rows: "list[CandidateRow]", scope: "ReviewScope",
) -> PageMatches:
    """Return everything the page suggests, each class of line in its turn.

    The payment lines' suggestions are already made.  Then two searches
    (:func:`~._propose.propose`), the second over what the first left:

    * **the cash-back lines against the redemptions alone.**  First, so that a
      redemption the owner recorded goes to the line that is one and not to a
      refund of the same figure, as a payment line is first among the
      transfers (:func:`~._undisposed.inbox_partition`).  Skipped where no line
      is cash back;
    * **every line left against every row left**, the one search the page ran
      before the rule.  A suggestion it makes for a cash-back line that names
      any row but a redemption is taken back and handed on
      (:attr:`PageMatches.turned_away`).

    **The cash-back lines COMPETE in the second search for rows they may not
    be matched to**, because such a row is what kept an import from recording
    the money a second time.  Searched after the other lines instead, a refund
    of the same figure ten days later took the income row a cash-back line had
    been written down as, and the import recorded the cash back beside it.

    Args:
        payments: What the inbox has suggested for the lines that pay another
            account the owner holds (:func:`~._undisposed.inbox_partition`).
        lines: The other lines the inbox asks about.
        rows: The rows no match claims.
        scope: The pass.

    Returns:
        The :class:`PageMatches`, the payments' suggestions among them.
    """
    cash_back = CashBackLines.of(scope)
    matches = payments
    redeeming = [line for line in lines if cash_back.is_one(line)]
    if redeeming:
        matches = matches.joined(propose(redeeming, [
            row for row in matches.unnamed(rows)
            if cash_back.is_a_redemption(row)
        ]))
    explained = matches.named_lines()
    found = propose(
        [line for line in lines if line.line_id not in explained],
        matches.unnamed(rows),
    )
    offered = tuple(
        proposal for proposal in found.proposals
        if all(
            cash_back.may_match(proposal.lines[0], row)
            for row in proposal.rows
        )
    )
    kept = {proposal.lines[0].line_id for proposal in offered}
    return PageMatches(
        cash_back=cash_back,
        matches=matches.joined(replace(found, proposals=offered)),
        turned_away={
            proposal.lines[0].line_id: proposal.rows
            for proposal in found.proposals
            if proposal.lines[0].line_id not in kept
        },
    )


def _calls_it_cash_back(lines: "list[BankStatementLine]") -> str:
    """Return how a refusal about *lines* opens, for one line or for several."""
    which = "this line" if len(lines) == 1 else "one of these lines"
    return f"This card's statement calls {which} cash back"


def reject_not_a_redemption(
    lines: "list[BankStatementLine]", rows: "list[CandidateRow]",
    scope: "ReviewScope",
) -> None:
    """Refuse a match of a cash-back line to a row that is not a redemption.

    **One cash-back line holds every row of the match to the rule**: a match
    says its lines and its rows are one movement, so nothing in it says which
    row the cash back is.

    Args:
        lines: The match's bank lines.
        rows: Its app rows, as priced.
        scope: The pass.

    Raises:
        ValidationError: Naming the first row that is not under the card's
            Cash back item, and what to do instead.  A 400: a page drawn before
            the owner moved a row, or a crafted body, reaches it.
    """
    cash_back = CashBackLines.of(scope)
    if not any(cash_back.is_one(line) for line in lines):
        return
    for row in rows:
        if not cash_back.is_a_redemption(row):
            raise ValidationError(
                f"{_calls_it_cash_back(lines)}, so it can be matched "
                f'{cash_back.only_to}, and "{row.label}" is not.  If they are '
                f"the same money, delete that row, and then add the line here."
                f"  Nothing was changed."
            )


def leftover_refusal(
    lines: "list[BankStatementLine]", scope: "ReviewScope",
) -> "str | None":
    """Return why a match's difference may not become a new row, or ``None``.

    A match of several rows may record its difference as an ordinary row with
    no category (:func:`~._variance.mint`).  Of a cash-back line that row is a
    redemption recorded outside the item: two $10.00 redemptions matched to a
    $25.00 line left the last $5.00 in the card's cash back.  The difference
    goes on one of the redemptions instead.

    Args:
        lines: The match's bank lines.
        scope: The pass.

    Returns:
        The door's sentence, which the pane shows beside the choice it shuts,
        or ``None`` where no line is cash back.
    """
    cash_back = CashBackLines.of(scope)
    if not any(cash_back.is_one(line) for line in lines):
        return None
    return (
        f"{_calls_it_cash_back(lines)}, so the difference cannot become a "
        f"row outside this card's {cash_back.under.item} item.  Put it on one "
        f"of the rows you ticked.  Nothing was changed."
    )


def reject_a_new_row(
    lines: "list[BankStatementLine]", sides: "MatchSides",
    landing: "DifferenceLanding", scope: "ReviewScope",
) -> None:
    """Refuse a match whose difference would become a row :func:`leftover_refusal` bars.

    **Asked before the difference itself is** (:func:`~._variance
    .reject_unrecordable`): a press that said nothing about the difference is
    told there that it may be recorded as a new row, which this shuts.

    Args:
        lines: The match's bank lines.
        sides: Its two sides.
        landing: Where the owner put the difference.
        scope: The pass.

    Raises:
        ValidationError: In :func:`leftover_refusal`'s words.
    """
    if not landing.mints_a_row or sides.difference == 0:
        return
    refusal = leftover_refusal(lines, scope)
    if refusal is not None:
        raise ValidationError(refusal)
