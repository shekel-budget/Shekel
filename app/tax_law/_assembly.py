"""How a tax year's law is put together: what its own documents print, and the statutes in force.

**A year's module hands over a** :class:`PublishedYear`, which has no field for
the figures :class:`FederalStatutes` holds.  :func:`year_law` adds those, each
with the line that cites it, so a year's module has nowhere to type one and no
way to leave its citation out (step#3408).  Until then every year's module
typed the five itself, and a slip in one year's copy loaded.  Two kinds a
statute fixes are still the year's module's to type: the bracket rates in its
ladders (step#6777) and North Carolina's flat rate (step#3409).

``app/tax_law/__init__.py`` assembles every year the app carries, when the app
starts, and the finished years check themselves (:mod:`app.tax_law._types`).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from app.enums import FilingStatusEnum
from app.tax_law._statute import StatutoryFigure
from app.tax_law._types import (
    FederalCredits,
    FederalRules,
    FicaRules,
    StateYearLaw,
    TaxYearLaw,
)


@dataclass(frozen=True)
class ChildCredit:
    """The child tax credit as a year's documents print it, per qualifying child.

    Attributes:
        amount: The credit on the tax return.
        refundable_cap: The part of it that is refundable.
        withholding_amount: What Form W-4's Step 3 claims a child, only where
            it differs from the return's (ruling#3342;
            :class:`~app.tax_law._types.FederalCredits` says why).
    """

    amount: Decimal
    refundable_cap: Decimal
    withholding_amount: Decimal | None = None


@dataclass(frozen=True)
class PublishedYear:
    """One tax year as its own documents print it, before the statutes' figures join it.

    It checks nothing: :func:`year_law` builds the year from it, and every
    figure is checked there by the rules it lands in.

    Attributes:
        tax_year: The year.
        sources: The year's own documents, one line each.  The statutes'
            lines are not among them; :func:`year_law` adds those.
        federal: The federal rules of each filing status.
        child_credit: The year's child tax credit.
        ss_wage_base: The wages Social Security is taken on, at most.
        states: Each listed state's law for the year.
    """

    tax_year: int
    sources: tuple[str, ...]
    federal: Mapping[FilingStatusEnum, FederalRules]
    child_credit: ChildCredit
    ss_wage_base: Decimal
    states: Mapping[str, StateYearLaw]


@dataclass(frozen=True)
class FederalStatutes:
    """The federal figures a statute fixes, each under the field of the rules it fills.

    The field name is the key, so a figure reaches its rules and its source
    line by one entry: a figure no rules have a field for, and a field no
    figure fills, both stop the app from starting.

    Attributes:
        federal_credits: By :class:`~app.tax_law._types.FederalCredits` field.
        fica: By :class:`~app.tax_law._types.FicaRules` field.
    """

    federal_credits: Mapping[str, StatutoryFigure]
    fica: Mapping[str, StatutoryFigure]

    @property
    def figures(self) -> tuple[StatutoryFigure, ...]:
        """Every figure, in the order a year's sources list them."""
        return (*self.federal_credits.values(), *self.fica.values())


def year_law(published: PublishedYear, statutes: FederalStatutes) -> TaxYearLaw:
    """Return the law of one tax year: *published*, and the statutes' figures in force.

    Args:
        published: What the year's own documents print.
        statutes: The federal figures statutes fix.

    Returns:
        The finished :class:`~app.tax_law._types.TaxYearLaw`, checked.

    Raises:
        ValueError: If a statute has not been read for the year, naming each
            such one; or as the rules' and the year's own checks refuse it,
            naming the year.
        TypeError: If *statutes* leaves a field of the rules unfilled, or
            names one they do not have.
    """
    tax_year = published.tax_year
    _require_read(tax_year, statutes)
    # The rules check their own figures but not whose they are, and they are
    # built here rather than in the year's module, so nothing else in a refusal
    # would say which year's file holds the slip.
    try:
        federal_credits = FederalCredits(
            child_credit_amount=published.child_credit.amount,
            child_credit_refundable_cap=published.child_credit.refundable_cap,
            withholding_child_credit_amount=published.child_credit.withholding_amount,
            **_values(statutes.federal_credits, tax_year),
        )
        fica = FicaRules(
            ss_wage_base=published.ss_wage_base, **_values(statutes.fica, tax_year),
        )
    except ValueError as refused:
        raise ValueError(f"the {tax_year} tax law: {refused}") from refused
    return TaxYearLaw(
        tax_year=tax_year,
        sources=published.sources,
        statute_sources=tuple(
            figure.source_line(tax_year) for figure in statutes.figures
        ),
        federal=published.federal,
        federal_credits=federal_credits,
        fica=fica,
        states=published.states,
    )


def _values(figures: Mapping[str, StatutoryFigure], tax_year: int) -> dict[str, Decimal]:
    """Return each figure's value in force in *tax_year*, under the field it fills.

    Args:
        figures: Statutes' figures by the field of the rules each fills.
        tax_year: The tax year being assembled.

    Returns:
        The values, as the rules' keyword arguments.
    """
    return {field: figure.in_force(tax_year).value for field, figure in figures.items()}


def _require_read(tax_year: int, statutes: FederalStatutes) -> None:
    """Raise unless every statute was read for *tax_year*, naming each that was not.

    A statute's figure carries into a new year by itself, so this refusal is
    what sends whoever adds the year back to the statutes (step#3408).  It
    lists the value each one states, to hold against the text, and shrinks by
    one with each statute read.

    Args:
        tax_year: The tax year being assembled.
        statutes: The federal figures statutes fix.

    Raises:
        ValueError: If a figure's ``read_for`` is before *tax_year*.
    """
    unread = [figure for figure in statutes.figures if figure.read_for < tax_year]
    if not unread:
        return
    named = "; ".join(
        f"{figure.source_line(tax_year)}, {figure.in_force(tax_year).value}, "
        f"last read for {figure.read_for}"
        for figure in unread
    )
    raise ValueError(
        f"the {tax_year} tax law needs these statutes read for {tax_year}: {named}.  "
        f"Read each one, then set its read_for to {tax_year} in "
        "app/tax_law/_federal_statutes.py.  Where one was amended, first add the new "
        "value after the ones already there, from the first tax year it applies to, and "
        "leave those as they are: earlier years are priced on them"
    )
