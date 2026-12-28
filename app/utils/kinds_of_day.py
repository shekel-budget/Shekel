"""The day money moved and the day a typed balance was true, never compared by accident.

Which typed balance holds which money is a rule: a balance closes its own day (ruling **R-DH**),
a ticked line is in the balance it names (ruling **R-FL**), and a payment can be known to have
come after one (task#5093).  :class:`app.services.cash_ledger.StatementCoverage` is that rule.
While both days were plain dates any code could write ``moved <= observed`` and answer it a second
way, which is how production once counted ``$4,001.42`` twice (finding#1338).

**So each is a type of its own.**  Ordering or matching one against the other, or against a plain
date, raises, and neither can be a dictionary key, where a mismatch would read as "not there".
Two of one kind still compare, so a list of either sorts.  Code that puts a day on the calendar,
a page or a line takes the plain date by name (:attr:`_KindOfDay.civil`).

**What this does not stop**: two dates each taken by name still compare, and a day read off the
table's own row was never wrapped.
"""

from dataclasses import dataclass
from datetime import date
from functools import total_ordering

from app.enums import SettledDayBasisEnum


@total_ordering
@dataclass(frozen=True, eq=False)
class _KindOfDay:
    """A civil day of one kind, comparable with its own kind alone.

    Attributes:
        civil: The plain date.
    """

    civil: date

    def _civil_of(self, other: object) -> date:
        """Return *other*'s plain date, refusing any other kind of day.

        Raises:
            TypeError: *other* is not of this kind.
        """
        if type(other) is not type(self):
            raise TypeError(
                f"{self!r} was compared with {other!r}, and each compares with its own kind "
                "alone. Ask StatementCoverage which balance holds the money, or take .civil "
                "for a day on the calendar."
            )
        return other.civil

    def __eq__(self, other: object) -> bool:
        """Return whether *other* is the same day; never for ``None``, which is no day."""
        return other is not None and self.civil == self._civil_of(other)

    def __lt__(self, other: object) -> bool:
        """Return whether this day is before *other*."""
        return self.civil < self._civil_of(other)


@dataclass(frozen=True, eq=False)
class MovedOn(_KindOfDay):
    """The day a bank took the money through one account.

    Attributes:
        basis: How the day is known, for one that the bank showed it or the owner typed it.
            ``None`` for the side of a transfer nobody gave a day: it is worked out as it is
            read (``money_moved._worked_out``), and a page calls it a guess.
    """

    basis: SettledDayBasisEnum | None


@dataclass(frozen=True, eq=False)
class ObservedOn(_KindOfDay):
    """The day a balance typed for an account was true, at that day's close."""
