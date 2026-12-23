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

**Three readers, one rule each asks**: what the page suggests
(:func:`propose_for_the_page`), what the MATCH pane lists and the card says of
the other rows (:mod:`._already_held`), and what may be written
(:func:`reject_not_a_redemption`, :func:`leftover_refusal`).  The last two are
asked by :func:`~._accept.record_match`, the one function that writes a match,
so no door can write one that breaks the rule, and by the pane's preview of it.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
plain data out, no Flask import, no writes.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
from typing import TYPE_CHECKING, ClassVar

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

        **Built where it is asked and never kept on the pass**: which lines
        are cash back cannot change while a pass runs, and the item can, since
        the first redemption an ADD records makes it.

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
class RedemptionHome:
    """The card's Cash back item, which a cash-back line is recorded under.

    One of the homes :func:`~._already_held.already_held` asks about, and the
    only one whose line may be matched to nothing outside it.

    Attributes:
        cash_back: The rule, for which rows the line may be matched to.
    """

    cash_back: CashBackLines

    #: See :attr:`~._already_held.EnvelopeHome.glyph_where`.
    glyph_where: ClassVar[str] = ""

    #: See :attr:`~._already_held.EnvelopeHome.where`.
    where: ClassVar[str] = "dated near it"

    #: See :attr:`~._already_held.EnvelopeHome.exact_amount_counts_elsewhere`.
    exact_amount_counts_elsewhere: ClassVar[bool] = True

    def holds(self, _row: "CandidateRow", _line: "BankLine") -> bool:
        """Return whether a candidate could be this cash back already written down.

        Every one could be, as for a deposit no rule answers
        (:meth:`~._already_held.IncomeHome.holds`): the money could be written
        down as a redemption, as income or as a refund.

        Returns:
            ``True``.
        """
        return True


@dataclass(frozen=True)
class PageMatches:
    """What the page suggests, and the rows a cash-back line was turned away from.

    Attributes:
        cash_back: The rule they were found under.
        matches: The suggestions, and what the search declined or skipped.
        turned_away: For a cash-back line no redemption explains, the rows it
            would have been suggested but for the rule, by the line's id.
            **They could be the same money written down as something else**, so
            the card names them and an import files nothing over them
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

    The payment lines' suggestions are already made.  Then three passes of
    :func:`~._propose.propose`, each over what the one before it left:

    * **the cash-back lines against the redemptions alone.**  First, so that a
      redemption the owner recorded goes to the line that is one and not to a
      refund of the same figure, as a payment line is first among the
      transfers (:func:`~._undisposed.inbox_partition`);
    * **every other line against every row left**, a redemption included;
    * **the cash-back lines still unexplained against the rows that are not
      redemptions**, for what it finds and never to suggest it.  Such a row
      was the line's suggestion before the rule, which is what kept an import
      from recording the money a second time, so what would have been suggested
      is handed on (:attr:`PageMatches.turned_away`) and what the search
      declined or skipped is reported as it is for any line.  A line declined
      twice keeps what was said of a redemption.

    A statement with no cash-back line to explain runs the middle pass alone.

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
    redeeming = [line for line in lines if cash_back.is_one(line)]
    if not redeeming:
        return PageMatches(
            cash_back=cash_back,
            matches=payments.joined(propose(lines, payments.unnamed(rows))),
            turned_away={},
        )
    matches = payments.joined(propose(redeeming, [
        row for row in payments.unnamed(rows) if cash_back.is_a_redemption(row)
    ]))
    explained = matches.named_lines()
    matches = matches.joined(propose(
        [line for line in lines if not cash_back.is_one(line)],
        matches.unnamed(rows),
    ))
    left = [line for line in redeeming if line.line_id not in explained]
    if not left:
        return PageMatches(
            cash_back=cash_back, matches=matches, turned_away={},
        )
    others = propose(left, [
        row for row in matches.unnamed(rows)
        if not cash_back.is_a_redemption(row)
    ])
    return PageMatches(
        cash_back=cash_back,
        matches=matches.joined(replace(others, proposals=())),
        turned_away={
            proposal.lines[0].line_id: proposal.rows
            for proposal in others.proposals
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
    """Return why what a match leaves over may not become a new row, or ``None``.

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
        f"{_calls_it_cash_back(lines)}, so what is left over cannot become a "
        f"row outside this card's {cash_back.under.item} item.  Put the "
        f"difference on one of the rows you ticked.  Nothing was changed."
    )


def reject_a_new_row(
    lines: "list[BankStatementLine]", sides: "MatchSides",
    landing: "DifferenceLanding", scope: "ReviewScope",
) -> None:
    """Refuse a match whose difference would become a row :func:`leftover_refusal` bars.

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
