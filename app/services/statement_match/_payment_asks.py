"""What matching a bank line to a transfer ASKS him (ruling#6760, step#7251).

Matching a line to an unpaid payment marks it Paid, and whether the balance typed for the
card already had it is a fact only the owner has.  So the card asks, the same Yes or No as
the payment's popup, and the match waits for the answer.  Which lines ask, and what an
answer must say, are :mod:`app.services.transfer_service._matched_line`'s; this module asks
them of a match's rows, for the three that need to know:

* the door, which hears every answer before it writes anything (:func:`heard_answers`);
* the MATCH pane, which draws the questions of the rows ticked (:func:`drawn_asks`);
* the page, whose one-click OK posts no answer, and so is not offered on a suggested match
  that needs one (:func:`proposals_that_ask`).

**And of the balance either account was opened with** (step#7251,
:mod:`app.services.transfer_service._opening_question`).  The line says when this account's
bank was done with the money, and dates the other side by it.  $200.00 into savings, opened on
Oct 20 with $1,000.00 that already had it, matched to checking's line of Oct 21 or to savings'
own, read $1,200.00 with nothing asked.  So it is asked of any transfer, paid or not, and
whatever is done with a difference.  **It goes by the day the match leaves the transfer planned
for**, since matching the paying account's line can move one the Transfer button made
(:func:`~._paying_day.days_moved_to`).

**All three ask the card's of the difference too.**  A payment at the amount the card works
out is not asked about while the card's records explain its balances, until the match writes
the bank's amount over it: the figure is then no longer the card's own, and the payment could
have been sent before the balance was read or after.

**Each asks in a read pass of its own** (:func:`_asking`), opened only where a row is an
unpaid payment into a card: the matches of one press are applied one after another, and one
that says a purchase posted can be what leaves the card's balance lower than its records
(step#7183).

**No import reaches this.**  An import records new purchases and never matches a line to a
payment (:func:`~._accept.accept_match` is always a person's tick).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, frozen dataclasses
out, no Flask import.  It READS and never writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.transfer_service import (
    BalanceAnswer,
    LineAsks,
    OpeningQuestion,
    SideDay,
    hear_what_was_left,
    line_asks,
    openings_left_to_ask,
)

from ._made_transfers import made_transfers
from ._paying_day import days_moved_to

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Iterable, Mapping

    from ._accept import MatchContent
    from ._landing import DifferenceLanding
    from ._offers import MatchDays, MatchProposal
    from ._preview import DifferenceOption
    from ._scope import ReviewScope
    from ._submission import MatchSubmission, ReviewedDifference
    from ._subjects import CandidateRow


#: How a refused line's sentence ends: the press's other lines are recorded.
NOTHING_CHANGED = "Nothing was changed."


@dataclass(frozen=True)
class HeardAnswer:
    """What the owner said of one payment, found to answer what its line asks.

    Attributes:
        asks: What the line left him to say.
        said: His answer.
    """

    asks: LineAsks
    said: BalanceAnswer


@dataclass(frozen=True)
class Heard:
    """Everything the owner said of the transfers one match names, each by transfer id.

    Attributes:
        of_cards: Of each unpaid payment into a card, whether the balance typed for the card
            had it.
        of_openings: Of each transfer, whether the balances its accounts were opened with
            had it, as the settle takes them.
    """

    of_cards: "dict[int, HeardAnswer]"
    of_openings: "dict[int, tuple[BalanceAnswer, ...]]"


@dataclass(frozen=True)
class OpeningAsk:
    """One ticked transfer's question about what one of its accounts was opened with.

    Attributes:
        row: The transfer, as the pane's list shows it.
        question: The question.
        said: What the request's form already says of the transfer's accounts.
    """

    row: "CandidateRow"
    question: OpeningQuestion
    said: "tuple[BalanceAnswer, ...]"

    @property
    def chosen(self) -> bool | None:
        """Return the answer given already, or ``None`` until one is.

        ``None`` too for one about a balance the account no longer starts from.
        """
        return next((
            answer.already_in for answer in self.said
            if answer.balance_id == self.question.balance_id
        ), None)


@dataclass(frozen=True)
class DrawnAsks:
    """The questions the MATCH pane draws for the rows ticked.

    Attributes:
        payments: Of the payments into a card.
        openings: Of what the transfers' accounts were opened with.
    """

    payments: "tuple[PaymentAsk, ...]" = ()
    openings: "tuple[OpeningAsk, ...]" = ()


@dataclass(frozen=True)
class PaymentAsk:
    """One ticked payment's question, as the MATCH pane draws it.

    Attributes:
        row: The payment, as the pane's list shows it.
        asks: What the line leaves him to say of it.
        said: What the request's form already says, drawn chosen where it is about the
            balance asked about now.
        option: The act that writes the bank's amount onto a payment the card works out,
            under which the question is drawn, open while that act is the one picked; or
            ``None`` for a payment asked about whatever is done with a difference.
    """

    row: "CandidateRow"
    asks: LineAsks
    said: BalanceAnswer | None
    option: "DifferenceOption | None"

    @property
    def chosen(self) -> bool | None:
        """Return the answer given already, or ``None`` until one is.

        ``None`` too for one about a balance that is no longer the last typed.
        """
        if (
            self.said is None
            or self.said.balance_id != self.asks.about.balance.anchor_id
        ):
            return None
        return self.said.already_in

    @property
    def paying_chosen(self) -> bool | None:
        """Return what was said already of the paying account, as :attr:`chosen` is."""
        if self.said is None or self.asks.paying is None:
            return None
        return self.asks.paying.heard(self.said.paying)

    def is_open(self, consent: "ReviewedDifference | None") -> bool:
        """Return whether the match waits for this answer under *consent*.

        Args:
            consent: What the form says is done with the difference, or ``None``.
        """
        return self.option is None or self.option.accepts == consent


def _transfers(
    scope: "ReviewScope", rows: "Iterable[CandidateRow]",
) -> "dict[int, Transfer]":
    """Return the transfers among *rows*, by id.

    Args:
        scope: The pass, whose owner they are read for.
        rows: The rows.

    Returns:
        ``{transfer id: Transfer}``, read in one statement, or in none where no row is one.
    """
    ids = {row.transfer_id for row in rows if row.transfer_id is not None}
    if not ids:
        return {}
    return {
        transfer.id: transfer
        for transfer in db.session.query(Transfer).options(
            joinedload(Transfer.from_account),
            joinedload(Transfer.to_account),
            joinedload(Transfer.pay_period),
        ).filter(Transfer.user_id == scope.owner_id, Transfer.id.in_(ids))
    }


def _could_be_the_cards(row: "CandidateRow") -> bool:
    """Return whether *row* is an unpaid payment into a card or a loan."""
    return (
        row.transfer_id is not None and row.into_a_liability and not row.is_settled
    )


@dataclass(frozen=True)
class _Asking:
    """The transfers some rows are, and the read pass a card's are asked about in.

    Attributes:
        transfers: What :func:`_transfers` read for them.
        made: Which of them the Transfer button made.
        ctx: The pass, or ``None`` with no unpaid payment into a card among them.
    """

    transfers: "Mapping[int, Transfer]"
    made: "tuple[StatementMatchCreation, ...]"
    ctx: BalanceContext | None


def _asking(
    scope: "ReviewScope", rows: "Iterable[CandidateRow]",
    made: "tuple[StatementMatchCreation, ...] | None" = None,
) -> _Asking:
    """Return what is needed to ask about *rows*, read as the records stand now.

    Args:
        scope: The pass, whose owner they are read for.
        rows: The rows.
        made: Which of them the Transfer button made, where the caller has read it.
    """
    rows = tuple(rows)
    transfers = _transfers(scope, rows)
    return _Asking(
        transfers,
        made_transfers(scope, rows) if made is None else made,
        BalanceContext.build(scope.owner_id)
        if transfers and any(_could_be_the_cards(row) for row in rows) else None,
    )


@dataclass(frozen=True)
class _LeftToSay:
    """What one line leaves him to say of one row.

    Attributes:
        row: The row, one side of a transfer.
        asks: Of the balance typed for the card it pays, or ``None``.
        openings: Of what its accounts were opened with, none, one or two.
    """

    row: "CandidateRow"
    asks: LineAsks | None
    openings: "tuple[OpeningQuestion, ...]"


def _left_to_say(
    scope: "ReviewScope", asking: _Asking,
    rows: "Iterable[CandidateRow]", days: "MatchDays",
) -> "list[_LeftToSay]":
    """Return what the line leaves him to say of each of *rows* it leaves anything about.

    Args:
        scope: The pass, on the account whose statement shows the line.
        asking: What :func:`_asking` read for them.
        rows: One match's rows.
        days: The days the match's lines state.

    Returns:
        One for each such row, in the rows' order.
    """
    line = SideDay(scope.account_id, days.settle_day)
    moved_to = days_moved_to(scope, asking.made, days)
    found = []
    for row in rows:
        transfer = asking.transfers.get(row.transfer_id)
        if transfer is None:
            continue
        openings = openings_left_to_ask(transfer, dated=moved_to.get(transfer.id))
        asks = (
            line_asks(transfer, asking.ctx, line) if _could_be_the_cards(row) else None
        )
        if asks is not None or openings:
            found.append(_LeftToSay(row, asks, openings))
    return found


def _waits(
    row: "CandidateRow", asks: LineAsks, landing: "DifferenceLanding",
) -> bool:
    """Return whether a match with this *landing* waits for *row*'s answer."""
    return asks.is_asked(
        writes_another_amount=landing.figure_for(row) is not None,
    )


def heard_answers(
    scope: "ReviewScope", content: "MatchContent", days: "MatchDays",
    landing: "DifferenceLanding", made: "tuple[StatementMatchCreation, ...]",
) -> Heard:
    """Return what the owner said of each transfer this match asks about.

    Asked before the match's first write, so a refusal leaves everything as it was.

    Args:
        scope: The pass, on the account whose statement shows the line.
        content: The match: its rows, already priced, and what the form says of them.
        days: The days the match's lines state, which settle them.
        landing: Where the match's difference goes.
        made: Which of its transfers the Transfer button made.

    Returns:
        The answers, none for a match that asks nothing.

    Raises:
        ValidationError: An answer is missing, lacks what a Yes must say, or is about a
            balance that is no longer the one asked about.
    """
    heard = Heard({}, {})
    for left in _left_to_say(
        scope, _asking(scope, content.rows, made), content.rows, days,
    ):
        transfer_id = left.row.transfer_id
        if left.asks is not None and _waits(left.row, left.asks, landing):
            said = content.answers.get(transfer_id)
            refusal = left.asks.refusal(said, content.openings.get(transfer_id, ()))
            if refusal is not None:
                raise refusal
            heard.of_cards[transfer_id] = HeardAnswer(asks=left.asks, said=said)
        heard.of_openings[transfer_id] = hear_what_was_left(
            left.openings, content.openings.get(transfer_id, ()), ends=NOTHING_CHANGED,
        )
    return heard


def drawn_asks(
    scope: "ReviewScope", rows: "list[CandidateRow]", days: "MatchDays",
    options: "tuple[DifferenceOption, ...]", said: "MatchSubmission",
) -> DrawnAsks:
    """Return the questions the MATCH pane draws for the rows ticked.

    Args:
        scope: The pass, on the account whose statement shows the line.
        rows: The rows ticked, already priced.
        days: The days the lines ticked state.
        options: What the difference can become, each act with where it lands; empty where
            the two sides agree.
        said: What the form already says.

    Returns:
        One :class:`PaymentAsk` for each payment asked about whatever is done with a
        difference, and for each that one of *options* would write the bank's amount onto;
        and one :class:`OpeningAsk` for each opening asked about of each transfer.
    """
    payments, openings = [], []
    for left in _left_to_say(scope, _asking(scope, rows), rows, days):
        transfer_id = left.row.transfer_id
        openings.extend(
            OpeningAsk(
                row=left.row, question=question,
                said=said.openings.get(transfer_id, ()),
            ) for question in left.openings
        )
        if left.asks is None:
            continue
        option = None
        if not left.asks.is_asked(writes_another_amount=False):
            option = next(
                (one for one in options if _waits(left.row, left.asks, one.landing)),
                None,
            )
            if option is None:
                continue
        payments.append(PaymentAsk(
            row=left.row, asks=left.asks, said=said.answers.get(transfer_id),
            option=option,
        ))
    return DrawnAsks(tuple(payments), tuple(openings))


def proposals_that_ask(
    scope: "ReviewScope", proposals: "Iterable[MatchProposal]",
) -> "frozenset[int]":
    """Return the bank lines whose suggested match needs an answer.

    Args:
        scope: The pass.
        proposals: The matches its tiers suggest, each naming one line.

    Returns:
        The line ids.
    """
    proposals = tuple(proposals)
    asking = _asking(
        scope, (row for proposal in proposals for row in proposal.rows),
    )
    needs_him = set()
    for proposal in proposals if asking.transfers else ():
        # A suggested match states a difference only where it names one row, which then
        # takes the bank's amount.
        if any(
            left.openings
            or left.asks.is_asked(writes_another_amount=proposal.reprices)
            for left in _left_to_say(
                scope, asking, proposal.rows, proposal.days,
            )
        ):
            needs_him.add(proposal.lines[0].line_id)
    return frozenset(needs_him)
