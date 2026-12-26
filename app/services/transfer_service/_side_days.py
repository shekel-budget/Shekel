"""
Shekel Budget App -- Transfer Service: EACH SIDE'S OWN DAY

A transfer leaves one account and arrives at another, and since plan step
``balance:X-bi-6-4c-3`` each side keeps its own "money moved on" day with a
basis saying how that day is known (ruling **R-BAL142**, amending **R-BAL89**).
A side with evidence of its own -- the bank showed it (``observed``), a balance
was asserted over it (``asserted``), or the owner typed it (``entered``) --
keeps that day.  A side with none BORROWS its other side's day, so it follows
when that day is corrected (``borrowed``); when neither side has one, both
borrow the writer's fallback day (``_status._fallback_day``): the day Paid was
pressed, or for a transfer repeating on each statement's due date its due date
(ruling#2889).

**A credit card's side with none keeps the payment's own date**
(**ruling#4906**): the other side's day says when the money left that account, and
the card already counts the payment from its own date.  :class:`CardDate` is that
date, read by :mod:`._card_dates`, and :func:`borrowed_day` is the rule.

This leaf is the whole derivation, and it is PURE: values in, values out, no
session, no clock (the writer derives its fallback day once and passes it).
Three names carry the three rules, so each has ONE home:

* :func:`~app.services.settle_day.is_evidence` -- whether a day is the side's
  own (the REC-552 study's seam S1; it lives beside ``SettleDay`` because the
  status seam asks it too);
* :func:`borrowed_day` -- the day a side with no evidence takes (seam S6: every
  writer that derives a borrowed day reaches it through :func:`resolve_pair_days`,
  never an inline computation);
* :func:`resolve_pair_days` -- both sides at once, the rule itself.

:class:`SideDay` is what a door STATES ("the money moved on THIS account on
this day, known this way"), and :func:`stated_by_side` turns the doors' account
view into the writer's side view once, before any write.  The writer of every
STATED day is :func:`app.services.transfer_service._status.apply_status_to_all_three`,
which derives both sides' days through :func:`resolve_pair_days`.

Each side's current day is read off its payment RECORD by the writer (plan
step ``balance:X-bi-6-4d-2``; off its twin row until then); a ``$0.00`` close
holds no record and so no day.  Nothing here reads either.
"""

from dataclasses import dataclass
from datetime import date
from typing import Iterable, NamedTuple

from app.enums import SettledDayBasisEnum
from app.services.settle_day import SettleDay, is_evidence


@dataclass(frozen=True)
class SideDay:
    """A day a door STATES for one side of a transfer, named by its account.

    **Named by ACCOUNT rather than by side**, because that is what every door
    knows: the statement matcher and the reconcile panel read one account's
    statement, and each popover box belongs to one account.
    :func:`stated_by_side` maps it onto the transfer's side against the
    endpoints the act leaves the transfer with.

    Attributes:
        account_id: The account the money moved on -- one of the transfer's
            two endpoints.
        day: The day and how it is known.  Never ``borrowed``: a borrowed day
            is DERIVED (:func:`borrowed_day`), never stated, so no door can
            hand one in and the "is this evidence" question is asked only of
            what is stored.
        in_a_balance: Whether the owner said, in the same act, that a balance
            typed for this account already had the payment.  A bank's day
            cannot say it of a balance typed for that very day (step#6682).
    """

    account_id: int
    day: SettleDay
    in_a_balance: bool = False

    def __post_init__(self) -> None:
        """Refuse a value that states nothing or states a guess.

        Raises:
            ValueError: When :attr:`day` is ``None`` (a door that means to
                state nothing passes no :class:`SideDay` at all), or when its
                basis is ``borrowed``.  Both are programming errors at the
                call site: no form or statement produces either.
        """
        if self.day is None:
            raise ValueError(
                "A SideDay states a day for one side, so it cannot wrap None. "
                "A door that states no day passes no SideDay at all."
            )
        if not is_evidence(self.day):
            raise ValueError(
                "A borrowed day is derived from the other side, never stated: "
                "a door states what it KNOWS (observed, asserted or entered), "
                "and resolve_pair_days derives the rest."
            )


class PairDays(NamedTuple):
    """One transfer's two sides' days, expense side then income side.

    The ``(expense, income)`` order every pair of sides in this package is
    written in (``transfer_legs.transfer_sides``).  ``None`` on a side means "no day" --
    for a stated pair, that nothing was stated for that side; for a current
    pair, that the side holds no day in the settled band.

    Attributes:
        expense: The paying side's day.
        income: The receiving side's day.
        in_a_balance: For a stated pair, whether a side came with the owner's word that a
            typed balance already had it (:attr:`SideDay.in_a_balance`).
    """

    expense: SettleDay | None
    income: SettleDay | None
    in_a_balance: bool = False



#: A pair stating nothing for either side.
NO_DAYS = PairDays(expense=None, income=None)


@dataclass(frozen=True)
class CardDate:
    """The date a credit card keeps a payment on (**ruling#4906**).

    Attributes:
        own: The payment's own date, one the card's books can hold, or ``None``
            where it has none.
        after: The day of the last balance typed for the card that the payment is
            known not to be in, or ``None`` (:mod:`._card_dates`).
        held_on: The day of the first balance typed since that one that holds the
            payment by its own date, or ``None`` where none does.
    """

    own: date | None
    after: date | None
    held_on: date | None = None

    def keeps(self, left_on: date) -> date:
        """Return the day the card counts the payment from.

        Its own date, and never after the day the money had left the other account
        by.  Its own date says nothing where the payment came after a balance that
        closed that date: it is then the day the money left.  Never before that
        balance's day, whichever day the other account shows.

        **Nor after a balance typed since that already holds it** (task#5129), said
        to on the paying account's list, or by its own date where nobody was asked:
        $300.00 not in the $800.00 typed Jan 17, $500.00 typed Jan 19, marked paid
        Jan 20, and the card still owes $500.00.  Counted from Jan 20 it came off the
        $500.00 a second time.

        Args:
            left_on: The day the money had left the other account by.

        Returns:
            The day.
        """
        day = left_on
        if self.own is not None and (
            self.after is None
            or self.own > self.after
            or (self.held_on is not None and left_on > self.held_on)
        ):
            day = min(self.own, left_on)
        return day if self.after is None else max(day, self.after)


class PairCardDates(NamedTuple):
    """Each side's :class:`CardDate`, ``None`` for a side that is on no card."""

    expense: CardDate | None
    income: CardDate | None


def borrowed_day(
    lender: SettleDay | None, fallback: date, card: CardDate | None,
) -> SettleDay:
    """Return the day a side with no evidence of its own takes.

    **The ONE derivation of a borrowed day** (the REC-552 study's seam S6).  Off
    a card it is the other side's day when that side has one of its own, else
    *fallback* -- the day the pair already shares, or the writer's fallback day
    (``_status._fallback_day``).  Every writer that (re)derives a borrowed day
    reaches it through :func:`resolve_pair_days`, so a rule over it has one
    place to go.

    **On a card it is the payment's own date** (**ruling#4906**), never
    after that day: the money had left the other account by then, whichever way
    that is known (a bank line, a balance stated over it, or the day Paid was
    pressed).  :meth:`CardDate.keeps` is that rule, and what a payment known to have
    come after a balance does instead.  A day the owner TYPED for the other side is
    taken itself, the real day of a payment sent late or early (ruling#2889, "a
    later real day goes under 'Money moved on'").

    Args:
        lender: The other side's own day, or ``None`` when it has none.
        fallback: The day to borrow when there is no lender
            (:func:`pair_fallback_day`).
        card: The date this side's card keeps the payment on, or ``None`` off a
            card (:mod:`._card_dates`).

    Returns:
        A ``borrowed`` :class:`SettleDay`.
    """
    day = lender.day if lender is not None else fallback
    typed = lender is not None and lender.basis is SettledDayBasisEnum.ENTERED
    if card is not None and not typed:
        day = card.keeps(day)
    return SettleDay(day=day, basis=SettledDayBasisEnum.BORROWED)


def pair_fallback_day(
    recorded_expense_first: Iterable[SettleDay | None], fallback: date,
) -> date:
    """Return the day a pair with no evidence on either side shares.

    The first day either side records, the expense side's before the income
    side's, and otherwise *fallback*.  So a mark-paid borrows the writer's
    fallback day, a re-derivation never invents a day when either side records
    one, and two borrowed sides share one day, save a card's, which keeps the
    payment's own date (:func:`borrowed_day`).  A card takes payments and sends
    none, so with one on the income side the day shared is the paying account's.
    (The order put a twin still in the settled band before one that had drifted
    out of it until plan step ``balance:X-bi-6-4d-2``: a transfer has one
    status, so there is no drift left to order.)

    Args:
        recorded_expense_first: Each side's recorded day, expense then
            income.
        fallback: The day when neither records one -- the writer's own
            (``_status._fallback_day``: the day Paid was pressed, or a due
            date).

    Returns:
        The day to share.
    """
    for recorded in recorded_expense_first:
        if recorded is not None:
            return recorded.day
    return fallback


def stated_by_side(
    side_days: "tuple[SideDay, ...]",
    from_account_id: int,
    to_account_id: int,
) -> PairDays:
    """Map what the doors stated by ACCOUNT onto the transfer's two SIDES.

    Asked before the first write of the act, against the endpoints the act
    LEAVES the transfer with -- ``_update`` reads them off
    ``_resolve_endpoints``, because an endpoint move assigns relationships and
    the transfer's own account columns name the old accounts until the flush
    after the move.

    Args:
        side_days: What the door stated; empty when it stated nothing.
        from_account_id: The account the money leaves (the expense side).
        to_account_id: The account it arrives at (the income side).

    Returns:
        The stated days by side.

    Raises:
        ValueError: When a :class:`SideDay` names an account on neither side,
            or two name the same side.  Both are a door pairing a transfer
            with the wrong account -- a programming error, not user input.
    """
    by_side: dict[str, SettleDay] = {}
    for side_day in side_days:
        if side_day.account_id == from_account_id:
            side = "expense"
        elif side_day.account_id == to_account_id:
            side = "income"
        else:
            raise ValueError(
                f"A day was stated for account {side_day.account_id}, which is "
                f"neither side of this transfer ({from_account_id} -> "
                f"{to_account_id})."
            )
        if side in by_side:
            raise ValueError(
                f"Two days were stated for account {side_day.account_id}; a "
                "side has one day."
            )
        by_side[side] = side_day.day
    return PairDays(
        expense=by_side.get("expense"), income=by_side.get("income"),
        in_a_balance=any(side_day.in_a_balance for side_day in side_days),
    )


def resolve_pair_days(
    current: PairDays, stated: PairDays, fallback: date, cards: PairCardDates,
) -> PairDays:
    """Return each side's day once this act lands (ruling **R-BAL142**).

    1. A side's OWN day is the day stated for it now, else its current day
       when that day is evidence
       (:func:`~app.services.settle_day.is_evidence`).  A stated day always
       applies to its side; the VERB decides which stated days reach here.
    2. Both own: each keeps its own.  One own: the other borrows it.  Neither:
       both borrow *fallback*.  A card's side borrows no later than the
       payment's own date (:func:`borrowed_day`, **ruling#4906**).

    So a figure correction or an untouched Save states nothing and moves no
    side that has evidence (finding **N-304**), a statement on one side
    re-dates only that side while a borrowing sibling follows (a card's follows
    only a typed day, or one before the payment's date), and nothing
    orders the two sides' days against each other (the study's seam S4: a
    lender may pull a payment before the borrower's account shows it).

    Args:
        current: Each side's day as it stands, ``None`` for a side holding no
            dated record.
        stated: What the act states, already admitted by its verb.
        fallback: The day to share when neither side has evidence
            (:func:`pair_fallback_day`).
        cards: The date each side's card keeps the payment on
            (``_card_dates.pair_card_dates``).  Required, so no writer can
            leave a card's side on the other account's day by omission.

    Returns:
        Both sides' days.
    """
    expense = _own(current.expense, stated.expense)
    income = _own(current.income, stated.income)
    if expense is not None and income is not None:
        return PairDays(expense=expense, income=income)
    if expense is not None:
        return PairDays(
            expense=expense, income=borrowed_day(expense, fallback, cards.income),
        )
    if income is not None:
        return PairDays(
            expense=borrowed_day(income, fallback, cards.expense), income=income,
        )
    # Once PER SIDE: a card's side keeps the payment's own date beside an
    # account that takes *fallback*.
    return PairDays(
        expense=borrowed_day(None, fallback, cards.expense),
        income=borrowed_day(None, fallback, cards.income),
    )


def _own(current: SettleDay | None, stated: SettleDay | None) -> SettleDay | None:
    """Return a side's own day: stated now, else its current day if evidence."""
    if stated is not None:
        return stated
    if current is not None and is_evidence(current):
        return current
    return None
