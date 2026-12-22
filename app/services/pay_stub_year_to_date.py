"""Shekel Budget App -- the pay stub entry door's YEAR-TO-DATE check.

A pay stub prints a year-to-date column beside its current one: the gross and
each tax counted from the year's first paycheck through this one.  Step#2637
records it on the stub (ruling#5247, "A stub's year-to-date figures live on
the pay stub alone"), because the employer counts the year's Social Security
limit and Medicare surtax threshold by it.  This module is what the entry door
asks of those five figures; :func:`year_to_date_refusals` is called from
:mod:`app.services.pay_stub_service`'s ``_refuse`` beside the printed-gross
and printed-net checks, and is held in its own module as the gross check is
(:mod:`app.services.pay_stub_gross`), so that one stays under pylint's
1000-line cap.

**What it refuses, each under the box it is about:**

* **a missing figure** -- all five are required on every save, a new stub's
  and an edited one's alike (ruling#5249, "The five year-to-date boxes are
  required on each stub saved").  A stub saved before the column existed
  holds none, and its next save asks for them;
* **a figure below this paycheck's** -- the year to date includes this
  paycheck, so the gross's is never below the gross the stub prints, and a
  tax's never below the tax.  The gross is compared only once the printed
  gross has passed its own check: a gross typed wrong would otherwise be
  blamed on the year to date beside it;
* **a tax above the year-to-date gross** -- no tax is withheld from more pay
  than was paid.

The database holds the first two as backstops on each row
(``ck_pay_stubs_ytd_gross_covers_base_pay``,
``ck_pay_stub_withholdings_ytd_covers_amount``), the gross's against its base
pay, which the printed gross holds; the third spans two tables, so only this
door states it.  A tax the stub is missing altogether is the service's own
refusal (``Enter the stub's ... ($0.00 if none)``), so its year to date is not
asked here.

Flask-free and query-free: it takes the stub's figures and its printed
totals, and returns words.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from app.services import withholding_kinds

if TYPE_CHECKING:
    from app.services.pay_stub_service import PrintedTotals, StubFigures, TaxFigure

#: The year-to-date gross's form field, which its refusal is filed under.
GROSS_FIELD = "ytd_gross"


def tax_field(kind_id: int) -> str:
    """The form field of one tax's year-to-date figure, which its refusal is filed under."""
    return f"tax-ytd-{kind_id}"


def year_to_date_refusals(
    figures: StubFigures, printed: PrintedTotals, *, gross_checked: bool,
) -> dict[str, str]:
    """Return why the stub's year-to-date figures cannot be saved: empty when they can.

    Args:
        figures: The stub's figures as the form states them.
        printed: The gross and net the stub prints.
        gross_checked: Whether the printed gross passed its own check, so
            that the year-to-date gross may be compared with it.

    Returns:
        ``{field: message}`` -- :data:`GROSS_FIELD` and :func:`tax_field`'s
        names -- for each refused figure.
    """
    errors = {}
    ytd_gross = figures.ytd_gross
    if ytd_gross is None:
        errors[GROSS_FIELD] = "Enter the stub's year-to-date gross."
    elif gross_checked and ytd_gross < printed.gross:
        errors[GROSS_FIELD] = _below(
            "gross", ytd_gross, "this paycheck's gross", printed.gross,
        )
    for kind_id, label in withholding_kinds.kind_options():
        tax = figures.withholdings.get(kind_id)
        if tax is None:
            continue
        message = _tax_refusal(label, tax, ytd_gross)
        if message is not None:
            errors[tax_field(kind_id)] = message
    return errors


def _tax_refusal(label: str, tax: TaxFigure, ytd_gross: Decimal | None) -> str | None:
    """Why one tax's year-to-date figure is refused, or ``None`` when it stands.

    Args:
        label: The tax's name (:data:`~app.services.withholding_kinds.LABELS`).
        tax: Its two figures.
        ytd_gross: The stub's year-to-date gross, or ``None`` when it is
            missing (refused on its own box, so nothing is compared with it).
    """
    if tax.ytd is None:
        return f"Enter the stub's year-to-date {label}."
    if tax.ytd < tax.amount:
        return _below(label, tax.ytd, f"this paycheck's {label}", tax.amount)
    if ytd_gross is not None and tax.ytd > ytd_gross:
        return (
            f"The year-to-date {label}, ${tax.ytd:,.2f}, is more than the "
            f"year-to-date gross, ${ytd_gross:,.2f}.  No tax is taken from more "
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


__all__ = ["GROSS_FIELD", "tax_field", "year_to_date_refusals"]
