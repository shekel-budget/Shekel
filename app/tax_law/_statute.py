"""A figure a statute fixes until it is amended, stated once with the years it holds.

Most of a tax year's figures are published for that year, and live in its
module.  Some are not: a statute sets them, and they hold for every year until
the statute is amended.  Until step#3408 each year's module typed those again,
value and citation, because the law had no other place to state one, and a
slip in one year's copy loaded and priced that year without a word.
:class:`StatutoryFigure` is that place.

**A value holds from its first year until the next value's.**  An
:class:`EnactedValue` states its first year alone, so a year between two
values, or under both, cannot be written.  A statute that writes its own end
is stated by what follows it: a credit that lapses after 2025 is its amount,
then ``Decimal("0.00")`` from 2026.

**An amendment rewrites a figure's values from the first year it affects** and
leaves the earlier ones alone, because the years before it were priced on them.
Often that is one new value.  It is none where an act only strikes the
statute's own end, as P.L. 119-21 sec. 70104 did for IRC sec. 24(h).

**Each figure says how far it has been read.**  Nobody retypes the figure for a
new year, so nothing about the new year would send its author back to the
statute.  ``read_for`` is the latest tax year someone read the statute for, and
the law refuses to assemble a year past it (:func:`app.tax_law._assembly.year_law`).
It stands on the figure, not on the law as a whole, because one statute can
have been read for a year another has not.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.utils.effective_dated import in_effect_on


@dataclass(frozen=True)
class EnactedValue:
    """One value of a statute's figure, for the run of tax years it holds.

    Attributes:
        since: The first tax year of the unbroken run in which the cited
            provision sets this value.  Not the first year the app carries,
            which a reader could not check against the statute.
        value: The figure, a rate as a fraction or an amount in dollars.  The
            rules it fills check it (:class:`~app.tax_law._types.FicaRules`,
            :class:`~app.tax_law._types.FederalCredits`), which know what it
            is; a value no carried year uses is checked by nothing yet.
        citation: The provision that sets it, ``"IRC sec. 3101(a)"``.  It
            never repeats the value, which would be a second spelling of it.
    """

    since: int
    value: Decimal
    citation: str

    @property
    def effective_date(self) -> date:
        """Return the first day of :attr:`since`, which the effective-dated walk reads."""
        return date(self.since, 1, 1)


@dataclass(frozen=True)
class StatutoryFigure:
    """One figure a statute fixes: what it is, its values, and how far it was read.

    Attributes:
        what: What the figure is, in the words the Settings page lists it by
            (``"Social Security rate"``; ruling#6776).
        read_for: The latest tax year the statute was read for and found to
            say what :attr:`enacted` states.  Moved by whoever reads it for a
            later year, and never by anyone who has not.
        enacted: Its values, oldest first.
    """

    what: str
    read_for: int
    enacted: tuple[EnactedValue, ...]

    def __post_init__(self):
        """Refuse a figure without a name, a value or a citation, or its values out of order."""
        if not self.what.strip():
            raise ValueError("a statute's figure says what it is")
        if not self.enacted:
            raise ValueError(f"{self.what}: a statute's figure states at least one value")
        first_years = [entry.since for entry in self.enacted]
        if first_years != sorted(set(first_years)):
            raise ValueError(
                f"{self.what}: each value's first year is after the one before it, "
                f"not {first_years}"
            )
        if not all(entry.citation.strip() for entry in self.enacted):
            raise ValueError(f"{self.what}: each value cites the provision that sets it")

    def in_force(self, tax_year: int) -> EnactedValue:
        """Return the value in force in *tax_year*, with its citation.

        The latest value whose first year is *tax_year* or earlier, by the
        app's one walk for that (:func:`app.utils.effective_dated.in_effect_on`).
        It answers a year past :attr:`read_for` too: whether an unread year may
        be priced is its caller's question.

        Args:
            tax_year: The tax year to answer for.

        Returns:
            The :class:`EnactedValue` in force.

        Raises:
            ValueError: If *tax_year* is before the first value's first year.
        """
        found = in_effect_on(self.enacted, date(tax_year, 1, 1))
        if found is None:
            raise ValueError(
                f"{self.what}: no value is stated for {tax_year}, only from "
                f"{self.enacted[0].since}"
            )
        return found

    def source_line(self, tax_year: int) -> str:
        """Return the line that names this figure's statute among *tax_year*'s sources.

        ``"IRC sec. 3101(a) (Social Security rate)"``, without the figure
        (ruling#6776): the Settings page prints that in its tables.

        Args:
            tax_year: The tax year whose sources are listed.

        Returns:
            The provision in force that year and what the figure is.

        Raises:
            ValueError: As :meth:`in_force`.
        """
        return f"{self.in_force(tax_year).citation} ({self.what})"
