"""
Shekel Budget App -- Transfer Service: WHAT IS SAID OF EACH SIDE'S DAY

A transfer leaves one account and arrives at another, and each side keeps its own
"money moved on" day with a basis saying how that day is known (ruling **R-BAL142**,
amending **R-BAL89**): the bank showed it (``observed``), a balance was asserted over it
(``asserted``), or the owner typed it (``entered``).

**A side nobody gave a day stores none** (step#7250).  It follows its other side's day, or
the day the transfer was paid, and on a card keeps the payment's own date (ruling
**R-BAL142**, **ruling#4906**); ``money_moved.WorkingOut`` is that rule, asked each time the
money is read, so a balance typed later is heard too (finding#6793).  Until then the answer
was stored on the side, known as ``borrowed``.

This leaf says what a door STATES (:class:`SideDay`: "the money moved on THIS account on
this day, known this way"), turns the doors' account view into the writer's side view once,
before any write (:func:`stated_by_side`), and says what a side holds once an act lands
(:func:`given_days`).  It is PURE: values in, values out, no session, no clock.  The writer
of every STATED day is
:func:`app.services.transfer_service._status.apply_status_to_all_three`, which reads each
side's current day off its payment's RECORD; a ``$0.00`` close holds none and so no day.
"""

from dataclasses import dataclass
from typing import NamedTuple

from app.services.settle_day import SettleDay


@dataclass(frozen=True)
class SideDay:
    """What a door STATES of one side of a transfer's day, named by its account.

    **Named by ACCOUNT rather than by side**, because that is what every door
    knows: the statement matcher and the reconcile panel read one account's
    statement, and each popover box belongs to one account.
    :func:`stated_by_side` maps it onto the transfer's side against the
    endpoints the act leaves the transfer with.

    Attributes:
        account_id: The account the money moved on -- one of the transfer's
            two endpoints.
        day: The day and how it is known.  ``None`` for money he says a balance
            typed the day its card was opened had already: no money can be dated
            by then (step#7251).
        in_a_balance: Whether the owner said, in the same act, that a balance
            typed for this account already had the payment.  A bank's day
            cannot say it of a balance typed for that very day (step#6682).
    """

    account_id: int
    day: SettleDay | None
    in_a_balance: bool = False

    def __post_init__(self) -> None:
        """Refuse a value that states nothing.

        Raises:
            ValueError: With no day and no balance: a door that means to
                state nothing passes no :class:`SideDay` at all.  A programming
                error at the call site: no form or statement produces it.
        """
        if self.day is None and not self.in_a_balance:
            raise ValueError(
                "A SideDay states a day for one side or that a balance has its money, "
                "so it cannot wrap None alone. A door that states neither passes no "
                "SideDay at all."
            )


class PairDays(NamedTuple):
    """The day given for each of a transfer's two sides, expense side then income side.

    The ``(expense, income)`` order every pair of sides in this package is
    written in (``transfer_legs.transfer_sides``).  ``None`` on a side means nobody
    gave it a day: in the act, for a stated pair; at all, for what the records hold.

    Attributes:
        expense: The paying side's day.
        income: The receiving side's day.
        in_a_balance: For a stated pair, whether the owner says in the same act that a
            balance typed for the card already had it (:attr:`SideDay.in_a_balance`).
        told_of: For a stated pair, the balances its accounts were opened with that he says
            in the same act had this money or had not (:mod:`._opening_question`), by id.
        told_in: Those of them he says had it.
    """

    expense: SettleDay | None
    income: SettleDay | None
    in_a_balance: bool = False
    told_of: frozenset[int] = frozenset()
    told_in: frozenset[int] = frozenset()

    @property
    def states_a_day(self) -> bool:
        """Return whether either side has one."""
        return self.expense is not None or self.income is not None

    @property
    def dating(self) -> "PairDays":
        """Return the days the transfer is dated by: a tick's only where nothing else does.

        Beside a bank line, or a day he gave, a tick says only which balance had the money
        (``money_moved``).
        """
        return self.without_ticks if self.says_one_outright else self

    @property
    def says_one_outright(self) -> bool:
        """Return whether either side's day is a bank line's, or one its owner gave."""
        return self.without_ticks.states_a_day

    @property
    def without_ticks(self) -> "PairDays":
        """Return the same with no day that is read from a balance the money was ticked in."""
        return self._replace(
            expense=None if _is_a_ticks(self.expense) else self.expense,
            income=None if _is_a_ticks(self.income) else self.income,
        )


def _is_a_ticks(day: SettleDay | None) -> bool:
    """Return whether *day* is read from a balance the money was ticked in."""
    return day is not None and day.balance_id is not None


#: A pair stating nothing for either side.
NO_DAYS = PairDays(expense=None, income=None)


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
    by_side: dict[str, SettleDay | None] = {}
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


def given_days(held: PairDays, stated: PairDays) -> PairDays:
    """Return the day each side has been given once this act lands (ruling **R-BAL142**).

    The one the act states, else the one its record holds.  A stated day always applies to
    its side; the VERB decides which stated days reach here.  So a figure correction or an
    untouched Save states nothing and moves no side (finding **N-304**), a statement on one
    side dates that side alone, and nothing orders the two sides' days against each other (a
    lender may pull a payment before the borrower's account shows it).

    **A day a tick gave is not held on to where the act says one outright**, on either side:
    a tick dates a transfer only where nothing else does.  The tick itself stands until the
    day denies it (``money_writer.state_bank_day``).

    Args:
        held: What each side's record holds before the act.
        stated: What the act states, already admitted by its verb.

    Returns:
        Each side's day; ``None`` for one nobody has given.
    """
    if stated.says_one_outright:
        held = held.without_ticks
    return PairDays(
        expense=held.expense if stated.expense is None else stated.expense,
        income=held.income if stated.income is None else stated.income,
    )
