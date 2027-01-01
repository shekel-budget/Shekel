"""The day somebody gave for money moving on an account: its bank, its owner, or a tick.

**Three things give one, in this order** (step#7254):

* the bank line matched to it: the day it posted, the bank's own word;
* the day its owner says the bank took it;
* the typed balance he ticked it in, where that is all that is said.  A tick stores no day of
  its own, so this reads one:

  - **a purchase on a card**, from the day it was made, or the card's first day where it was
    made by its opening (**ruling#5060**, task#2958);
  - **any other purchase, and a bill's or a paycheck's payment**, from the balance's day;
  - **a transfer**, from the balance's day too, and on the card's own list from the payment's
    own date where that is by then (**ruling#3046**), never before a balance he said it was
    not in.  Only where nothing else says when it moved: no day he sent it on, and no line or
    day of either account.  Where something does, a tick says only which balance had it, and
    the day is worked out, never after that balance's (:mod:`._worked_out`).  Ticked on both
    accounts' lists, it had moved by the earlier of the two, though on neither before its own
    books opened.  **The balance an account opened with gives none**: it had the money before
    that day, when nothing could be recorded.

So a corrected date needs no second write: a purchase ticked Jan 6 and put right to Jan 4 is
read from Jan 4.

``budget.side_stated_day`` is this in SQL, for the rules the database holds
(:mod:`app.opening_infrastructure`), but for a payment read on its own date, which it dates by
the balance.  Such a day is never later, so the doors that move an account's opening ask
:func:`~._read.first_day_worked_out_on` as well.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from datetime import date
from typing import NamedTuple

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.financial_event import EventSide, FinancialEvent
from app.services.account_projection import is_revolving
from app.services.settle_day import SettleDay
from app.services.typed_balances import CashOpeningFact, governing_openings
from app.utils.books_boundary import books_hold, first_movement_day


def days_given(sides: Iterable[EventSide]) -> list[SettleDay | None]:
    """Return the day given for each of *sides*, and how it is known.

    The balances and the openings a tick is read by are asked for once for them all, and not
    at all where no tick stands alone.

    Args:
        sides: The sides, each with its event reachable.

    Returns:
        One answer for each, in the order given.  ``None`` for a purchase the bank has not been
        seen to take, and for a transfer's side whose day is worked out.
    """
    sides = list(sides)
    said = [_line_or_owner(side) for side in sides]
    ticks = _Ticks.among([side for side, day in zip(sides, said, strict=True) if day is None])
    return [
        ticks.day_of(side) if day is None else day
        for side, day in zip(sides, said, strict=True)
    ]


def day_given(side: EventSide) -> SettleDay | None:
    """Return the day given for one side: :func:`days_given` of one.

    Args:
        side: The side.
    """
    (day,) = days_given((side,))
    return day


def days_typed(side_ids: Collection[int]) -> dict[int, date]:
    """Return the day its owner gave for each of these sides itself, in one statement.

    What a page asks before it says a day is his own word: :func:`day_given` answers with a
    day he gave a whole balance as well, and says both are his.

    Args:
        side_ids: The sides (:attr:`~._share.Side.id`).

    Returns:
        ``{side id: the day}``, holding only the sides he gave one; empty, with no query,
        when none is named.
    """
    if not side_ids:
        return {}
    return dict(
        db.session.query(EventSide.id, EventSide.stated_bank_day).filter(
            EventSide.id.in_(side_ids), EventSide.stated_bank_day.isnot(None),
        ).all(),
    )


class TypedFor(NamedTuple):
    """What a balance was typed for.

    Attributes:
        account_id: Its account.
        day: The day it was the balance of.
    """

    account_id: int
    day: date


def what_typed_for(balance_ids: Collection[int]) -> dict[int, TypedFor]:
    """Return the account and the day each of these balances was typed for, in one statement.

    Args:
        balance_ids: The balances, ``budget.account_anchor_history`` ids.  None costs none.
    """
    if not balance_ids:
        return {}
    return {
        balance_id: TypedFor(account_id, day)
        for balance_id, account_id, day in db.session.query(
            AccountAnchorHistory.id, AccountAnchorHistory.account_id,
            AccountAnchorHistory.observed_on,
        ).filter(AccountAnchorHistory.id.in_(balance_ids))
    }


def _line_or_owner(side: EventSide) -> SettleDay | None:
    """Return the day *side*'s bank line posted, else the one its owner typed, else ``None``."""
    if side.line_day is not None:
        return SettleDay(side.line_day, SettledDayBasisEnum.OBSERVED)
    if side.stated_bank_day is not None:
        return SettleDay(side.stated_bank_day, SettledDayBasisEnum.ENTERED)
    return None


def own_date_on_a_card(due: date | None, opened_on: date) -> date | None:
    """Return the date a card keeps a payment due on *due* on, or ``None`` for none.

    ``None`` for a payment with no date, and for one dated by the card's books' opening,
    on which no money can be recorded: its side then takes the other side's day, as on every
    other account.  That moves the day and no figure: until it is marked paid a payment is
    inside no balance of the card's, its opening among them (step#6528), so it comes off
    the card once either way.  The card's own list offers a payment by this date too
    (``balance_at.tick_day_on_a_card``).

    Args:
        due: The day the payment is due, or ``None``.
        opened_on: The day the card's books opened.
    """
    return due if due is not None and books_hold(opened_on, due) else None


@dataclass(frozen=True)
class _Ticks:
    """What some ticks are read by: the balances typed, and what each account opened with.

    Attributes:
        _typed_for: ``{balance id: the account and the day it was typed for}``.
        _openings: ``{account id: what its books opened with}``, of each card a purchase is
            ticked on and each account a transfer is.
    """

    _typed_for: dict[int, TypedFor]
    _openings: dict[int, CashOpeningFact]

    @classmethod
    def among(cls, silent: Collection[EventSide]) -> _Ticks:
        """Read what the ticks among *silent* need, in one statement each.

        Saves nothing by asking: a door reads a day part way through writing one.

        Args:
            silent: Sides with no line and no day their owner typed.
        """
        ticked = {
            one for side in silent
            if side.in_balance_id is not None and _dates_it(side.event)
            for one in side.event.sides if one.in_balance_id is not None
        }
        named = {
            balance_id for side in ticked
            for balance_id in (side.in_balance_id, side.after_balance_id)
            if balance_id is not None
        }
        if not named:
            return cls({}, {})
        with db.session.no_autoflush:
            return cls(
                what_typed_for(named),
                governing_openings({
                    side.account_id for side in ticked
                    if side.event.transfer_id is not None or _is_on_a_card(side)
                }),
            )

    def day_of(self, side: EventSide) -> SettleDay | None:
        """Return the day *side*'s tick alone gives it, or ``None``.

        Args:
            side: One of the sides these were read for.
        """
        event = side.event
        if side.in_balance_id is None or not _dates_it(event):
            return None
        if event.transfer_id is not None:
            return self._of_a_transfer(side)
        day = self._typed_for[side.in_balance_id].day
        if event.occurred_on is not None and _is_on_a_card(side):
            opened_on = self._openings[side.account_id].opened_on
            day = max(event.occurred_on, first_movement_day(opened_on))
        return _by_the_tick(side, day, SettledDayBasisEnum.ASSERTED)

    def _of_a_transfer(self, side: EventSide) -> SettleDay | None:
        """Return the day *side*'s tick gives it, the other account's tick beside it."""
        own = self._read_alone(side)
        if own is None:
            return None
        read = [self._read_alone(one) for one in side.event.sides]
        day = min(day.day for day in read if day is not None)
        opening = self._openings.get(side.account_id)
        if opening is not None:
            # The other account's balance can be older than anything this one recorded.
            day = max(day, first_movement_day(opening.opened_on))
        return replace(own, day=day)

    def _read_alone(self, side: EventSide) -> SettleDay | None:
        """Return the day one account's tick on a transfer says, whatever the other's does."""
        opening = self._openings.get(side.account_id)
        if side.in_balance_id is None or (
            opening is not None and side.in_balance_id == opening.balance_id
        ):
            return None
        had_by = self._typed_for[side.in_balance_id].day
        if side.to_transfer_id is not None and _is_on_a_card(side):
            own = own_date_on_a_card(side.event.transfer.due_date, opening.opened_on)
            if own is not None and own <= had_by:
                if side.after_balance_id is not None:
                    own = max(own, self._typed_for[side.after_balance_id].day)
                return _by_the_tick(side, own, SettledDayBasisEnum.ENTERED)
        return _by_the_tick(side, had_by, SettledDayBasisEnum.ASSERTED)


def _by_the_tick(side: EventSide, day: date, basis: SettledDayBasisEnum) -> SettleDay:
    """Return *day* as one *side*'s tick gives, naming the balance."""
    return SettleDay(day, basis, balance_id=side.in_balance_id)


def _dates_it(event: FinancialEvent) -> bool:
    """Return whether a tick on *event* gives it a day, and not only a balance.

    Always, but for a transfer something else dates (the module docstring).
    """
    return event.transfer_id is None or (
        event.occurred_on is None
        and all(_line_or_owner(side) is None for side in event.sides)
    )


def _is_on_a_card(side: EventSide) -> bool:
    """Return whether *side* is on a credit card."""
    # By its id: a side made in this save has no loaded account until it is flushed.
    with db.session.no_autoflush:
        return is_revolving(db.session.get_one(Account, side.account_id))
