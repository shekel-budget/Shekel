"""Shekel Budget App -- the pay stub entry door's YEAR-TO-DATE check.

A pay stub prints a year-to-date column beside its current one: the gross,
each tax and each deduction counted from the year's first paycheck through
this one.  Step#2637 records the gross's and the taxes' on the stub
(ruling#5247, "A stub's year-to-date figures live on the pay stub alone"),
because the employer counts the year's Social Security limit and Medicare
surtax threshold by them, and step#7663 each PRE-TAX deduction's (ruling#7701),
because the year's taxable wages are its gross less those.  This module is
what the entry door asks of them; :func:`year_to_date_refusals` is called from
:mod:`app.services.pay_stub_service`'s ``_refuse`` beside the printed-gross
and printed-net checks, and is held in its own module as the gross check is
(:mod:`app.services.pay_stub_gross`), so that one stays under pylint's
1000-line cap.

**What it refuses, each under the box it is about:**

* **a missing figure** -- the gross's and the taxes' are required on every
  save, a new stub's and an edited one's alike (ruling#5249, "The five
  year-to-date boxes are required on each stub saved"), and so is each
  pre-tax deduction's (ruling#7701), one this paycheck did not take included:
  a stub prints its year to date all the same.  Which paycheck lines those
  are is the caller's to say (:func:`app.services.pay_stub_service
  .year_to_date_lines`); a one-off of a pre-tax kind is always one.  A stub
  saved before a column existed holds none of it, and its next save asks;
* **a figure below this paycheck's** -- the year to date includes this
  paycheck, so the gross's is never below the gross the stub prints, a
  tax's never below the tax and a deduction's never below the deduction.
  The gross is compared only once the printed gross has passed its own
  check: a gross typed wrong would otherwise be blamed on the year to date
  beside it;
* **a tax or a deduction above the year-to-date gross** -- neither is taken
  from more pay than was paid.

The database holds the second as a backstop on each row
(``ck_pay_stubs_ytd_gross_covers_base_pay``,
``ck_pay_stub_withholdings_ytd_covers_amount`` and its twins on the line
amounts and the one-offs), the gross's against its base pay, which the
printed gross holds; the third spans two tables, so only this door states
it.  A tax the stub is missing altogether is the service's own
refusal (``Enter the stub's ... ($0.00 if none)``), so its year to date is not
asked here.

The other half is the saved stub's page: :func:`recorded_year_to_date` says
which of the column's figures a stub holds and whether its tax year waits for
them, which is what the page's note is worded from.

Flask-free: plain data in, words or a value out.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.pay_stub import PayStub
from app.models.paycheck_line import PaycheckLine
from app.models.salary_profile import SalaryProfile
from app.services import withholding_kinds
from app.services.pay_stub_figures import (
    LineFigure,
    OneOffFigure,
    PrintedTotals,
    StubFigures,
    TaxFigure,
)
from app.services.paycheck_calculator import records_gross_and_taxes, records_year_to_date
from app.services.paycheck_line_kinds import pre_tax_kind_ids
from app.services.tax_withholding_service import covers_year

if TYPE_CHECKING:
    from app.services.pay_calendar import PayCalendar

#: The year-to-date gross's form field, which its refusal is filed under.
GROSS_FIELD = "ytd_gross"

#: What each figure asked for is, as its refusal words it.
_TAX = "tax"
_DEDUCTION = "deduction"


@dataclass(frozen=True)
class RecordedYearToDate:
    """Which of a saved stub's year-to-date figures it holds, and whether its year waits for them.

    Only a stub saved before one of the columns existed lacks any, and its
    page says which are missing.

    Attributes:
        gross_and_taxes: Whether it records its gross's and every tax's
            (step#2637).
        everything: Whether it records those and each pre-tax deduction's
            (step#7663): the engine's own answer
            (:func:`~app.services.paycheck_calculator.records_year_to_date`),
            which decides whether the year's count starts from the stub.
        tax_year_waits: Whether its tax year cannot be worked out yet
            (:func:`~app.services.tax_withholding_service.covers_year`) and
            it could start the year, being used for pricing.  Only then does
            the page promise the Taxes tab's refund for its figures.
    """
    gross_and_taxes: bool
    everything: bool
    tax_year_waits: bool


def recorded_year_to_date(
    profile: SalaryProfile, stub: PayStub, calendar: "PayCalendar",
) -> RecordedYearToDate:
    """Return what *stub* records of its year-to-date column (:class:`RecordedYearToDate`).

    Args:
        profile: The stub's salary profile, whose other stubs may start the
            year without it.
        stub: The saved stub.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
    """
    return RecordedYearToDate(
        gross_and_taxes=records_gross_and_taxes(stub),
        everything=records_year_to_date(stub),
        tax_year_waits=(
            stub.use_for_pricing and not covers_year(profile, stub.payday.year, calendar)
        ),
    )


def tax_field(kind_id: int) -> str:
    """The form field of one tax's year-to-date figure, which its refusal is filed under."""
    return f"tax-ytd-{kind_id}"


def line_field(line_id: int) -> str:
    """The form field of one paycheck line's year-to-date figure, its refusal's too."""
    return f"line-ytd-{line_id}"


def year_to_date_refusals(
    figures: StubFigures, printed: PrintedTotals, asked: Iterable[PaycheckLine], *,
    gross_checked: bool,
) -> dict[str, str]:
    """Return why the stub's year-to-date figures cannot be saved: empty when they can.

    Args:
        figures: The stub's figures as the form states them.
        printed: The gross and net the stub prints.
        asked: The paycheck lines whose year to date the stub must state.
        gross_checked: Whether the printed gross passed its own check, so
            that the year-to-date gross may be compared with it.

    Returns:
        ``{field: message}`` -- :data:`GROSS_FIELD`, :func:`tax_field`'s and
        :func:`line_field`'s names, and ``one_off:<index>``, the key every
        refusal of a one-off's row is filed under -- for each refused figure.
    """
    errors = {}
    ytd_gross = figures.ytd_gross
    if ytd_gross is None:
        errors[GROSS_FIELD] = "Enter the stub's year-to-date gross."
    elif gross_checked and ytd_gross < printed.gross:
        errors[GROSS_FIELD] = _below(
            "gross", ytd_gross, "this paycheck's gross", printed.gross,
        )
    pre_tax = pre_tax_kind_ids()
    # A tax the stub is missing is the service's own refusal, so its year to
    # date is not asked; a line it is missing is not one, so its is.
    rows = [
        (tax_field(kind_id), label, figures.withholdings[kind_id], _TAX)
        for kind_id, label in withholding_kinds.kind_options()
        if kind_id in figures.withholdings
    ] + [
        (line_field(line.id), line.name, figures.line_amounts.get(line.id), _DEDUCTION)
        for line in asked
    ] + [
        (f"one_off:{index}", one_off.name, one_off, _DEDUCTION)
        for index, one_off in enumerate(figures.one_offs)
        if one_off.paycheck_line_kind_id in pre_tax
    ]
    for field, label, figure, noun in rows:
        message = _refusal(label, figure, ytd_gross, noun)
        if message is not None:
            errors[field] = message
    return errors


def _refusal(
    label: str, figure: TaxFigure | LineFigure | OneOffFigure | None,
    ytd_gross: Decimal | None, noun: str,
) -> str | None:
    """Why one tax's or deduction's year-to-date figure is refused, or ``None`` when it stands.

    Args:
        label: Its name: the tax's
            (:data:`~app.services.withholding_kinds.LABELS`), the paycheck
            line's or the one-off's.
        figure: Its two figures, or ``None`` for a line the stub states
            nothing for.
        ytd_gross: The stub's year-to-date gross, or ``None`` when it is
            missing (refused on its own box, so nothing is compared with it).
        noun: :data:`_TAX` or :data:`_DEDUCTION`.  A deduction's box is asked
            for one the stub may not print at all, so its refusal says what
            to type then.
    """
    if figure is None or figure.ytd is None:
        none = "" if noun == _TAX else " ($0.00 if none)"
        return f"Enter the stub's year-to-date {label}{none}."
    if figure.ytd < figure.amount:
        return _below(label, figure.ytd, f"this paycheck's {label}", figure.amount)
    if ytd_gross is not None and figure.ytd > ytd_gross:
        return (
            f"The year-to-date {label}, ${figure.ytd:,.2f}, is more than the "
            f"year-to-date gross, ${ytd_gross:,.2f}.  No {noun} is taken from more "
            f"pay than was paid, so check both against the stub."
        )
    return None


def _below(what: str, ytd: Decimal, against: str, figure: Decimal) -> str:
    """Word a year-to-date figure that is less than the figure for this paycheck it includes."""
    return (
        f"The year-to-date {what}, ${ytd:,.2f}, is less than {against}, "
        f"${figure:,.2f}.  The year to date includes this paycheck, so check "
        f"both against the stub."
    )


__all__ = [
    "GROSS_FIELD",
    "RecordedYearToDate",
    "line_field",
    "recorded_year_to_date",
    "tax_field",
    "year_to_date_refusals",
]
