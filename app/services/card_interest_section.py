"""
Shekel Budget App -- the Interest section of a card's own page, as one value

task#6726, ruling#6717 and ruling#6786: "Each charge gets a line with its day, its
amount, and whether the figure is the app's or your bank's", and with none, one line
saying so.  What each close charges is the seam's
(:func:`app.services.balance_at.interest_by_close`), the very figures the card's balance
takes in; this picks which of them the section lists and adds up the rest.

**A line for the last three charges and for the next one** (step#1247's Decision), the
older ones and the ones after the next each added up in a sentence, because a card paid
at its minimum has a charge at every close to the end of the plan.

**A charge this app cannot work out is listed while it does harm** (step#1247's
Decision): until a balance is typed for the card on or after its close, what the card
owes leaves the charge out and is too low.  From then on the figure typed holds it, and
the section says only that it does not know of one: "None charged since ...".  Two things
leave one unknown, and each says what to do:

* no APR is stated for a day a balance accrued: the card did charge, and the APR is
  what is missing;
* it rests on a statement from before the card's books opened, which this app cannot
  see was paid: the card may have charged nothing.

**The app's own figures are counted as one more thing to do** for as long as no record
shows them (:attr:`InterestSection.unrecorded`), however old: the bank's takes the place
of each.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no write.  All money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.services.balance_at import (
    BalanceContext,
    CardInterest,
    InterestAtClose,
    InterestRecorded,
    StatementNotKnown,
    interest_by_close,
    statements_to_fall_due,
)
from app.services.card_interest import AprNotStated
from app.utils.dates import day_in_words
from app.utils.money import ZERO

#: How many charges gone by have a line of their own.
_CHARGES_GONE_BY_LISTED = 3

#: The most closing dates a sentence names one by one; past it, their number and the
#: first and last of them.
_MOST_DAYS_NAMED = 3

_FROM_THE_BANK = "from your bank"
_WORKED_OUT = "worked out by this app"
_TO_COME = "to come, as planned"
_NO_APR = "no APR recorded"
_BEFORE_THE_BOOKS = "depends on an earlier statement"


@dataclass(frozen=True)
class InterestLine:
    """One close's interest, as the section lists it.

    Attributes:
        on: The close.
        amount: What it charges; ``None`` where this app cannot work it out.
        whose: Whose figure it is, or what keeps it from being known, in words.
        to_come: Whether the close is after the page's day.
    """

    on: date
    amount: "Decimal | None"
    whose: str
    to_come: bool


@dataclass(frozen=True)
class ChargesTogether:
    """Several closes' interest, as one sentence says them.

    Attributes:
        days: The closes, at least one, in date order.
        total: What they charge together; ``None`` where one of them is not known.
        said: Their days in words: each one's up to three, else their number and the
            first and last of them.
        gone_by: Whether the first of them is by the page's day.
    """

    days: "tuple[date, ...]"
    total: "Decimal | None"
    said: str
    gone_by: bool


@dataclass(frozen=True)
class InterestAhead:
    """What the plan has to come, after the lines the section lists.

    Attributes:
        through: The last day of the plan the closes are worked out to.
        after: The last line's close where that is to come; ``None`` with none to come.
        later: The charges after :attr:`after`; ``None`` with none.
        pays_in_full: Whether a statement falls due after :attr:`after` by
            :attr:`through` and the plan pays each one in full by its due date, which is
            then why none is to come.  ``False`` where none falls due, a payment being
            no part of the reason, and where one is short: a card at a rate of zero is
            charged nothing all the same.
    """

    through: date
    after: "date | None"
    later: "ChargesTogether | None"
    pays_in_full: bool


@dataclass(frozen=True)
class InterestSection:
    """What a card's page says of its interest.

    Attributes:
        lines: The charges listed, in date order: the last three gone by, the next one,
            and every close that depends on a statement from before the books.
        earlier: The known charges gone by before those listed; ``None`` with none.
        unrecorded: The charges gone by that are this app's own figure, no record
            showing them; ``None`` with none.
        no_apr: The closes whose charge an APR not stated keeps unknown: those gone by
            that no balance typed holds, or with none of those the next one; ``None``
            with none.
        before_the_books: The closes no balance typed holds that depend on a statement
            from before the books; ``None`` with none.
        ahead: What the plan has to come; ``None`` where no saved paycheck reaches past
            the page's day, so nothing after it is worked out.
        not_known_until: The last close gone by whose charge was never known and a
            balance typed since holds; ``None`` with none.  "None charged" is said from
            there on.
    """

    lines: "tuple[InterestLine, ...]"
    earlier: "ChargesTogether | None"
    unrecorded: "ChargesTogether | None"
    no_apr: "ChargesTogether | None"
    before_the_books: "ChargesTogether | None"
    ahead: "InterestAhead | None"
    not_known_until: "date | None"

    @property
    def none_charged(self) -> bool:
        """Whether no charge gone by is known or missing: nothing to list but one to come."""
        return self.earlier is None and all(line.to_come for line in self.lines)


def interest_section(card: Account, ctx: BalanceContext) -> InterestSection:
    """Return what *card*'s page says of its interest on the pass's day.

    Args:
        card: A card with terms, owner-checked by the caller.
        ctx: The page's read pass.

    Returns:
        The :class:`InterestSection`.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: A definition on the card states no price for an occurrence
            past the last saved paycheck that a figure here reads.
    """
    interest = interest_by_close(card, ctx)
    as_of = interest.as_of
    closes = [close for close in interest.closes if not _nothing_to_say(close)]
    unseen, charged = [], []
    for close in closes:
        (unseen if isinstance(close.answer, StatementNotKnown) else charged).append(close)
    gone_by = [close for close in charged if close.on <= as_of]
    to_come = [close for close in charged if close.on > as_of]

    listed = sorted(
        (*gone_by[-_CHARGES_GONE_BY_LISTED:], *unseen, *to_come[:1]),
        key=lambda close: close.on,
    )
    unpriced = [close for close in gone_by if isinstance(close.answer, AprNotStated)] or [
        close for close in to_come[:1] if isinstance(close.answer, AprNotStated)
    ]
    return InterestSection(
        lines=tuple(_line(close, as_of) for close in listed),
        earlier=_together(
            [
                close for close in gone_by[:-_CHARGES_GONE_BY_LISTED]
                if _amount(close) is not None
            ],
            as_of,
        ),
        unrecorded=_together(
            [close for close in gone_by if isinstance(close.answer, Decimal)], as_of,
        ),
        no_apr=_together(unpriced, as_of),
        before_the_books=_together(unseen, as_of),
        ahead=_ahead(card, ctx, interest, listed, to_come[1:]),
        not_known_until=max(
            (
                close.on for close in interest.closes
                if close.on <= as_of
                and close.in_a_typed_balance and not _is_known(close)
            ),
            default=None,
        ),
    )


def _is_known(close: InterestAtClose) -> bool:
    """Return whether what *close* charged is known, the bank's figure or this app's."""
    return not isinstance(close.answer, (AprNotStated, StatementNotKnown))


def _amount(close: InterestAtClose) -> "Decimal | None":
    """Return what *close* charges, whoever's figure it is; ``None`` where it is not known."""
    if isinstance(close.answer, InterestRecorded):
        return close.answer.amount
    return close.answer if isinstance(close.answer, Decimal) else None


def _nothing_to_say(close: InterestAtClose) -> bool:
    """Return whether the section says nothing of *close*.

    It charged nothing, or what it charged is not known and a balance typed since holds
    it, so what the card owes is right all the same.
    """
    if not _is_known(close):
        return close.in_a_typed_balance
    return _amount(close) == ZERO


def _line(close: InterestAtClose, as_of: date) -> InterestLine:
    """Return *close* as the line it has in the section.

    Args:
        close: A close with something to say.
        as_of: The page's day.

    Returns:
        The line.
    """
    to_come = close.on > as_of
    if isinstance(close.answer, InterestRecorded):
        whose = _FROM_THE_BANK
    elif isinstance(close.answer, AprNotStated):
        whose = _NO_APR
    elif isinstance(close.answer, StatementNotKnown):
        whose = _BEFORE_THE_BOOKS
    else:
        whose = _TO_COME if to_come else _WORKED_OUT
    return InterestLine(on=close.on, amount=_amount(close), whose=whose, to_come=to_come)


def _together(
    closes: "Sequence[InterestAtClose]", as_of: date,
) -> "ChargesTogether | None":
    """Return *closes* as one sentence says them; ``None`` for none.

    Args:
        closes: The closes, in date order.
        as_of: The page's day, whose year goes unsaid.

    Returns:
        The :class:`ChargesTogether`.
    """
    if not closes:
        return None
    amounts = [_amount(close) for close in closes]
    days = tuple(close.on for close in closes)
    return ChargesTogether(
        days=days,
        total=None if None in amounts else sum(amounts, ZERO),
        said=_days_in_words(days, as_of),
        gone_by=days[0] <= as_of,
    )


def _days_in_words(days: "Sequence[date]", as_of: date) -> str:
    """Return closing dates as a sentence says them after "on".

    Args:
        days: The dates, at least one, in order.
        as_of: The page's day, whose year goes unsaid.

    Returns:
        "Feb 5", "Feb 5 and Mar 5", or, past three, "5 closing dates from Nov 5, 2025
        to Mar 5".
    """
    words = [day_in_words(day, as_of) for day in days]
    if len(words) > _MOST_DAYS_NAMED:
        return f"{len(words)} closing dates from {words[0]} to {words[-1]}"
    *others, last = words
    return f"{', '.join(others)} and {last}" if others else last


def _ahead(
    card: Account,
    ctx: BalanceContext,
    interest: CardInterest,
    listed: "Sequence[InterestAtClose]",
    later: "Sequence[InterestAtClose]",
) -> "InterestAhead | None":
    """Return what the plan has to come after the lines listed.

    Args:
        card: The card.
        ctx: The page's read pass.
        interest: What its closes charge.
        listed: The closes the section lists.
        later: The charges to come it does not.

    Returns:
        The :class:`InterestAhead`, or ``None`` where no close to come is worked out.
    """
    if interest.through <= interest.as_of:
        return None
    after = max(
        (close.on for close in listed if close.on > interest.as_of), default=None,
    )
    falling_due = [
        statement for statement in statements_to_fall_due(card, ctx)
        if after is None or statement.due_on > after
    ]
    return InterestAhead(
        through=interest.through,
        after=after,
        later=_together(later, interest.as_of),
        pays_in_full=bool(falling_due) and all(
            statement.shortfall is None for statement in falling_due
        ),
    )


__all__ = [
    "ChargesTogether",
    "InterestAhead",
    "InterestLine",
    "InterestSection",
    "interest_section",
]
