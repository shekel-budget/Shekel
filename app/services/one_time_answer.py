"""
Shekel Budget App -- what a one-time expense says of its paycheck's Unplanned money

An owner may set money aside in every paycheck for spending nobody has planned
(``TransactionTemplate.takes_one_time_expenses``, ruling#7565 and ruling#7566).  His
one-time expenses come out of that money, and each row says whether it does and, where it
moved on from an ended paycheck, which paycheck's (step#6129).  This module is what a row
says when it is added (:func:`terms_when_added`) and once it has moved
(:func:`terms_after_a_move`), been ticked or not in his average (:func:`terms_when_counted`),
or been given an answer by hand (:func:`terms_as_picked`).

**Added to a paycheck that has not begun, an expense is on top of its Unplanned money**; to
the running one or an earlier one, or by a bank line, it comes out.  The money stands for
what nobody has typed yet, and a $1,000 purchase known three weeks ahead stops none of that.
The owner can say otherwise on the expense, or that it is no part of his average, for one
that was paid back.

**An expense still unpaid when its paycheck ends stays out of that paycheck's money and
leaves the next one's alone.**  $350 set aside and a $200 repair unpaid at the end: $150 goes
back to checking.  Moved on with the repair's paycheck alone to go by, all $350 would, and
the next paycheck's $350 would pay for the repair again.

Boundary discipline (``CLAUDE.md`` Architecture): plain data in and out, no Flask import, no
query and no clock read, so each door says what day it is.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from app import ref_cache
from app.enums import OneTimeAnswerEnum
from app.models.transaction import Transaction
from app.services.pay_calendar import PayCalendar


@dataclass(frozen=True)
class OneTimeTerms:
    """What a row says of Unplanned money.

    Attributes:
        answer: Whether it comes out of it, or ``None`` for a row that is not asked: one a
            schedule wrote, income, or a card's own item.
        from_period_id: The ended paycheck it still comes out of, where it moved on from
            one; ``None`` where it comes out of the paycheck it is in.
    """

    answer: OneTimeAnswerEnum | None
    from_period_id: int | None = None


#: What a row that is not asked says.
NOT_ASKED = OneTimeTerms(None)

#: What money already spent says when it is written down: a bank line's own expense.
COMES_OUT = OneTimeTerms(OneTimeAnswerEnum.COMES_OUT)


def terms_when_added(*, is_income: bool, payday: date, today: date) -> OneTimeTerms:
    """Return what a one-time row its owner adds by hand says, before he changes it.

    Args:
        is_income: Whether it is income, which comes out of nothing.
        payday: The first day of the paycheck it is added to.
        today: The owner's day.

    Returns:
        The terms.
    """
    if is_income:
        return NOT_ASKED
    return OneTimeTerms(
        OneTimeAnswerEnum.ON_TOP if payday > today else OneTimeAnswerEnum.COMES_OUT
    )


def terms_when_counted(
    terms: OneTimeTerms, counted: bool, *, payday: date, added_on: date,
) -> OneTimeTerms:
    """Return what an expense saying *terms* says once its owner's average counts it, or not.

    Left out, it is on top of the money set aside and out of the average.  Counted again, it
    says what one typed that day into the paycheck whose it is now would
    (:func:`terms_when_added`).  The answer it gave up is kept nowhere, so one he had picked
    himself does not come back.  Neither changes which paycheck's it is.

    Args:
        terms: What the row says now.
        counted: Whether the average is to count it.
        payday: The first day of the paycheck whose it is (:func:`paycheck_of`).
        added_on: The owner's day it was added.

    Returns:
        The terms, unchanged where the average already does as asked.
    """
    if counted == (terms.answer is not OneTimeAnswerEnum.LEFT_OUT):
        return terms
    if not counted:
        return replace(terms, answer=OneTimeAnswerEnum.LEFT_OUT)
    added = terms_when_added(is_income=False, payday=payday, today=added_on)
    return replace(terms, answer=added.answer)


def terms_as_picked(
    terms: OneTimeTerms, picked: OneTimeAnswerEnum | None,
) -> OneTimeTerms:
    """Return what an expense saying *terms* says once its owner picks an answer.

    It stays the paycheck's it is.  A row that is not asked goes on saying nothing,
    whatever a form sends.

    Args:
        terms: What the row says now, or would by itself.
        picked: The answer, or ``None`` where he picked none.
    """
    if picked is None or terms.answer is None:
        return terms
    return replace(terms, answer=picked)


def terms_of(row: Transaction) -> OneTimeTerms:
    """Return what *row* says as it is stored."""
    return OneTimeTerms(
        ref_cache.one_time_answer_member(row.one_time_answer_id),
        row.comes_out_of_period_id,
    )


def paycheck_of(row: Transaction) -> int:
    """Return the saved paycheck whose money *row* is spent from: its own, or an ended one's.

    Args:
        row: A one-time expense.

    Returns:
        The id of the ended paycheck it moved on from (:attr:`OneTimeTerms.from_period_id`)
        where it says one, else of the paycheck it is in.
    """
    if row.comes_out_of_period_id is None:
        return row.pay_period_id
    return row.comes_out_of_period_id


def state_terms(row: Transaction, terms: OneTimeTerms) -> None:
    """Write *terms* onto *row*.  Mutates; does not flush."""
    for column, value in columns_of(terms).items():
        setattr(row, column, value)


def columns_of(terms: OneTimeTerms) -> dict[str, int | None]:
    """Return *terms* as the two columns that hold them, for a row's writer or a bulk one."""
    return {
        "one_time_answer_id": (
            None if terms.answer is None
            else ref_cache.one_time_answer_id(terms.answer)
        ),
        "comes_out_of_period_id": terms.from_period_id,
    }


def terms_after_a_move(
    terms: OneTimeTerms, calendar: PayCalendar, *,
    left_id: int, entered_id: int, today: date,
) -> OneTimeTerms:
    """Return what a row saying *terms* says once it moves between two paychecks.

    **One that comes out of an ended paycheck goes on coming out of it**, wherever it moves
    next, until it is back in that paycheck or an earlier one: a paycheck that carried its
    money over handed on what was left with this expense already taken off, so letting go of
    it later would hand the same money on twice.

    Otherwise a move across the first day of a paycheck asks again, as if the expense were
    typed where it lands: brought forward into the running paycheck it comes out of that
    one's money, and put off to one not begun it is on top.  One its owner left out of his
    average stays so: that says what the expense was, and no date changes it.

    Args:
        terms: What the row says before the move.
        calendar: The owner's pay calendar.
        left_id: The saved paycheck it leaves.
        entered_id: The saved one it moves to.
        today: The owner's day.

    Returns:
        The terms, unchanged where the move changes nothing.

    Raises:
        KeyError: Where the calendar does not hold one of the paychecks, which a key of
            the row's own table refuses for each (``fk_transactions_owner_period``,
            ``fk_transactions_comes_out_of_period``).
    """
    if terms.answer is None:
        return terms
    paychecks = calendar.saved_by_id()
    left, entered = paychecks[left_id], paychecks[entered_id]
    if terms.from_period_id is not None:
        is_back = entered.start_date <= paychecks[terms.from_period_id].start_date
        return OneTimeTerms(terms.answer) if is_back else terms
    if terms.answer is OneTimeAnswerEnum.LEFT_OUT:
        return terms
    if (
        terms.answer is OneTimeAnswerEnum.COMES_OUT
        and left.end_date < today and entered.start_date > left.start_date
    ):
        return OneTimeTerms(terms.answer, left_id)
    if (left.start_date > today) != (entered.start_date > today):
        return terms_when_added(is_income=False, payday=entered.start_date, today=today)
    return terms


__all__ = [
    "COMES_OUT",
    "NOT_ASKED",
    "OneTimeTerms",
    "columns_of",
    "paycheck_of",
    "state_terms",
    "terms_after_a_move",
    "terms_as_picked",
    "terms_of",
    "terms_when_added",
    "terms_when_counted",
]
