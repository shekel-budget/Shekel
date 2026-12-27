"""What matching a bank line to a payment into a card ASKS him (ruling#6760).

Matching a line to an unpaid payment marks it Paid, and whether the balance typed for the
card already had it is a fact only the owner has.  So the card asks, the same Yes or No as
the payment's popup, and the match waits for the answer.  Which lines ask, and what an
answer must say, are :mod:`app.services.transfer_service._matched_line`'s; this module asks
them of a match's rows, for the three that need to know:

* the door, which hears every answer before it writes anything (:func:`heard_answers`);
* the MATCH pane, which draws the questions of the rows ticked (:func:`drawn_asks`);
* the page, whose one-click OK posts no answer, and so is not offered on a suggested match
  that needs one (:func:`proposals_that_ask`).

**All three ask it of the difference too.**  A payment at the amount the card works out is
not asked about while the card's records explain its balances, until the match writes the
bank's amount over it: the figure is then no longer the card's own, and the payment could
have been sent before the balance was read or after.

**Each asks in a read pass of its own** (:func:`_asking`), opened only where a row is such a
payment: the matches of one press are applied one after another, and one that says a purchase
posted can be what leaves the card's balance lower than its records (step#7183).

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
    SideDay,
    line_asks,
)

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Iterable, Mapping

    from ._landing import DifferenceLanding
    from ._offers import MatchDays, MatchProposal
    from ._preview import DifferenceOption
    from ._scope import ReviewScope
    from ._submission import ReviewedDifference
    from ._subjects import CandidateRow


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


def _payments(
    scope: "ReviewScope", rows: "Iterable[CandidateRow]",
) -> "dict[int, Transfer]":
    """Return the unpaid payments into a card or a loan among *rows*, by transfer id.

    Args:
        scope: The pass, whose owner they are read for.
        rows: The rows.

    Returns:
        ``{transfer id: Transfer}``, read in one statement, or in none where no row is one.
    """
    ids = {
        row.transfer_id for row in rows
        if row.transfer_id is not None and row.into_a_liability
        and not row.is_settled
    }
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


@dataclass(frozen=True)
class _Asking:
    """The payments some rows are, and the read pass they are asked about in.

    Attributes:
        payments: What :func:`_payments` read for them.
        ctx: The pass, or ``None`` with no payment among them.
    """

    payments: "Mapping[int, Transfer]"
    ctx: BalanceContext | None


def _asking(scope: "ReviewScope", rows: "Iterable[CandidateRow]") -> _Asking:
    """Return what is needed to ask about *rows*, read as the records stand now.

    Args:
        scope: The pass, whose owner they are read for.
        rows: The rows.
    """
    payments = _payments(scope, rows)
    return _Asking(
        payments, BalanceContext.build(scope.owner_id) if payments else None,
    )


def _line_asks_of(
    scope: "ReviewScope", asking: _Asking,
    rows: "Iterable[CandidateRow]", days: "MatchDays",
) -> "list[tuple[CandidateRow, LineAsks]]":
    """Return each of *rows* whose payment the line leaves a question about, with it.

    Args:
        scope: The pass, on the account whose statement shows the line.
        asking: What :func:`_asking` read for them.
        rows: One match's rows.
        days: The days the match's lines state.

    Returns:
        The pairs, in the rows' order.
    """
    line = SideDay(scope.account_id, days.settle_day)
    found = []
    for row in rows:
        payment = asking.payments.get(row.transfer_id)
        asks = None if payment is None else line_asks(payment, asking.ctx, line)
        if asks is not None:
            found.append((row, asks))
    return found


def _waits(
    row: "CandidateRow", asks: LineAsks, landing: "DifferenceLanding",
) -> bool:
    """Return whether a match with this *landing* waits for *row*'s answer."""
    return asks.is_asked(
        writes_another_amount=landing.figure_for(row) is not None,
    )


def heard_answers(
    scope: "ReviewScope", rows: "list[CandidateRow]", days: "MatchDays",
    landing: "DifferenceLanding", answers: "Mapping[int, BalanceAnswer]",
) -> "dict[int, HeardAnswer]":
    """Return what the owner said of each payment this match asks about.

    Asked before the match's first write, so a refusal leaves everything as it was.

    Args:
        scope: The pass, on the account whose statement shows the line.
        rows: The match's rows, already priced.
        days: The days the match's lines state, which settle them.
        landing: Where the match's difference goes.
        answers: What the form says, by transfer id.

    Returns:
        ``{transfer id: HeardAnswer}``, empty for a match that asks nothing.

    Raises:
        ValidationError: An answer is missing, lacks what a Yes must say, or is about a
            balance that is no longer the last typed.
    """
    heard = {}
    for row, asks in _line_asks_of(
        scope, _asking(scope, rows), rows, days,
    ):
        if not _waits(row, asks, landing):
            continue
        said = answers.get(row.transfer_id)
        refusal = asks.refusal(said)
        if refusal is not None:
            raise refusal
        heard[row.transfer_id] = HeardAnswer(asks=asks, said=said)
    return heard


def drawn_asks(
    scope: "ReviewScope", rows: "list[CandidateRow]", days: "MatchDays",
    options: "tuple[DifferenceOption, ...]",
    answers: "Mapping[int, BalanceAnswer]",
) -> "tuple[PaymentAsk, ...]":
    """Return the questions the MATCH pane draws for the rows ticked.

    Args:
        scope: The pass, on the account whose statement shows the line.
        rows: The rows ticked, already priced.
        days: The days the lines ticked state.
        options: What the difference can become, each act with where it lands; empty where
            the two sides agree.
        answers: What the form already says, by transfer id.

    Returns:
        One :class:`PaymentAsk` for each payment asked about whatever is done with a
        difference, and for each that one of *options* would write the bank's amount onto.
    """
    drawn = []
    for row, asks in _line_asks_of(
        scope, _asking(scope, rows), rows, days,
    ):
        option = None
        if not asks.is_asked(writes_another_amount=False):
            option = next(
                (one for one in options if _waits(row, asks, one.landing)),
                None,
            )
            if option is None:
                continue
        drawn.append(PaymentAsk(
            row=row, asks=asks, said=answers.get(row.transfer_id),
            option=option,
        ))
    return tuple(drawn)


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
    for proposal in proposals if asking.payments else ():
        # A suggested match states a difference only where it names one row, which then
        # takes the bank's amount.
        if any(
            asks.is_asked(writes_another_amount=proposal.reprices)
            for _, asks in _line_asks_of(
                scope, asking, proposal.rows, proposal.days,
            )
        ):
            needs_him.add(proposal.lines[0].line_id)
    return frozenset(needs_him)
