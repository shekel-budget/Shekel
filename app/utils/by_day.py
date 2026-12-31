"""
Shekel Budget App -- What holds now, and what held up to an earlier day

:class:`ByDay` is an answer that changed on known days: which account a bill is on, where
that account's books open, when a card began to count it (step#5218, **ruling#5374**).  Each
earlier answer has the LAST day it held, and the newest has none, so "nothing has changed" is
the newest alone and every day has exactly one answer.

**It is counted by last days where** :mod:`app.utils.effective_dated` **is counted by first
ones**, because the newest answer is stored apart from the others, on the item itself, with no
date beside it (:mod:`app.models.ended_accounts`).

A leaf: the standard library only.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Generic, TypeVar

#: What is answered: accounts, a day, anything that compares with ``==``.
Answer = TypeVar("Answer")
#: What :meth:`ByDay.map` makes of one.
Made = TypeVar("Made")

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class ByDay(Generic[Answer]):
    """An answer for every day: the newest, and each earlier one with the last day it held.

    Hashable where its answers are, since the read pass keys its memo by some.

    Attributes:
        newest: The answer for each day past the last earlier one.
        ended: ``(the last day it held, the answer)``, the earliest first, no two on one
            day.  Empty where nothing has changed.
    """

    newest: Answer
    ended: tuple[tuple[date, Answer], ...] = ()

    @classmethod
    def of(
        cls, newest: Answer, ended: Iterable[tuple[date, Answer]],
    ) -> ByDay[Answer]:
        """Return the answer of *ended* and *newest*, an earlier one equal to the next left out.

        Two answers that agree are one, whatever day divided them: kept apart, two items
        that mean the same would compare as different.

        Args:
            newest: See :attr:`newest`.
            ended: See :attr:`ended`, the earliest first.

        Returns:
            The :class:`ByDay`.
        """
        kept: list[tuple[date, Answer]] = []
        following = newest
        for until_day, answer in reversed(tuple(ended)):
            if answer != following:
                kept.append((until_day, answer))
                following = answer
        return cls(newest, tuple(reversed(kept)))

    @property
    def answers(self) -> tuple[Answer, ...]:
        """Every answer, the earliest first and the newest last."""
        return (*(answer for _until, answer in self.ended), self.newest)

    def on(self, day: date) -> Answer:
        """Return the answer that holds on *day*, one's last day being its own.

        Args:
            day: The day asked about.

        Returns:
            The first earlier answer that had not ended by *day*, else :attr:`newest`.
        """
        return next(
            (answer for until_day, answer in self.ended if day <= until_day), self.newest,
        )

    def since(self, day: date) -> date:
        """Return the first day of those the answer for *day* holds.

        Args:
            day: The day asked about.

        Returns:
            The day after the earlier answer before it ended; :data:`datetime.date.min` for
            the first answer.  Two days have it in common where nothing changed between them.
        """
        return max(
            (until_day + _ONE_DAY for until_day, _answer in self.ended if until_day < day),
            default=date.min,
        )

    def during(self, first: date, last: date | None) -> tuple[Answer, ...]:
        """Return each answer that holds on some day from *first* through *last*.

        Args:
            first: The first day asked about.
            last: The last, or ``None`` for every day from *first* on.

        Returns:
            The answers, the earliest first.
        """
        return tuple(
            answer for begins, answer in self._from(first)
            if last is None or begins <= last
        )

    def first_day(
        self, first: date, wanted: Callable[[Answer], bool],
    ) -> date:
        """Return the first day from *first* on whose answer is *wanted*.

        Args:
            first: The first day asked about.
            wanted: Whether an answer is one looked for.  :attr:`newest` is one, so there
                is such a day.

        Returns:
            The day.
        """
        return next(begins for begins, answer in self._from(first) if wanted(answer))

    def _from(self, first: date) -> Iterator[tuple[date, Answer]]:
        """Yield each answer that holds on *first* or later, with its first such day."""
        begins = first
        for until_day, answer in self.ended:
            if until_day >= begins:
                yield begins, answer
                begins = until_day + _ONE_DAY
        yield begins, self.newest

    def starting(self, day_taking: Callable[[date], date]) -> ByDay[Answer]:
        """Return the same with each answer but the first starting on the day it is given.

        **The latest first, and one that would start on or after the next one does goes**: the
        next is what holds from there on, and the days before it are the answer's before both.

        Args:
            day_taking: Called with the first day each answer but the first holds; returns
                the first day it holds afterwards.

        Returns:
            The :class:`ByDay`, answers that agree joined (:meth:`of`).
        """
        latest_first: list[tuple[date, Answer]] = []
        for until_day, answer in reversed(self.ended):
            last = day_taking(until_day + _ONE_DAY) - _ONE_DAY
            if latest_first and last >= latest_first[-1][0]:
                last = latest_first.pop()[0]
            latest_first.append((last, answer))
        return ByDay.of(self.newest, reversed(latest_first))

    def map(self, make: Callable[[Answer], Made]) -> ByDay[Made]:
        """Return what *make* says of each answer, for the days that answer holds.

        Args:
            make: Called once with each answer, the newest first.

        Returns:
            The :class:`ByDay` of what it made, those that agree joined (:meth:`of`).
        """
        newest = make(self.newest)
        return ByDay.of(
            newest, [(until_day, make(answer)) for until_day, answer in self.ended],
        )


__all__ = ["ByDay"]
