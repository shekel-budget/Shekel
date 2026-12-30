"""Shekel Budget App -- what a real pay stub STATES, as plain values.

The figures the entry door reads off its form and off a saved stub
(:mod:`app.services.pay_stub_service`), and the two printed totals it checks
them against.  Held apart from the door since step#7663, so the modules that
each check a part of them (:mod:`app.services.pay_stub_gross`,
:mod:`app.services.pay_stub_year_to_date`) read the values without importing
the door that calls them.

Flask-free and query-free: values alone.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.utils.money import ZERO


@dataclass(frozen=True)
class LineFigure:
    """What a stub prints for one of the profile's paycheck lines (**R-SAL58**).

    Attributes:
        paycheck_line_kind_id: The kind the stub prints it under, which may
            differ from the paycheck line's own.
        amount: Its figure for this paycheck, ``>= 0``; ``$0.00`` for a
            pre-tax deduction this paycheck did not take, which a stub still
            prints a year to date for.
        ytd: The year-to-date figure printed beside it, this paycheck's
            included (step#7663, ruling#7701), or ``None``: under a kind that
            is not pre-tax, of which none is asked, and on a stub saved
            before the column existed.  The door refuses ``None`` under a
            pre-tax kind on every save.
    """
    paycheck_line_kind_id: int
    amount: Decimal
    ytd: Decimal | None = None

    @property
    def is_nothing(self) -> bool:
        """Whether the stub states ``$0.00`` for this paycheck AND for the year.

        A deduction the app takes and the employer never did: the door asks
        for it, since a blank is not a figure, and ``$0.00`` answers it.  It
        is on the stub no more than one never asked for, so no row is stored:
        a row would name the line on the stub, and a paycheck line a stub
        names cannot be deleted (fork 10), which is what the owner of a line
        entered by mistake has to do.
        """
        return self.amount == ZERO and self.ytd == ZERO


@dataclass(frozen=True)
class TaxFigure:
    """What a stub prints for one TAX: this paycheck's figure and the year's.

    Step#2637 (ruling#5247): the stub's year-to-date column is recorded
    beside each tax, as it is printed.

    Attributes:
        amount: This paycheck's figure, ``>= 0``.
        ytd: The year-to-date figure printed beside it, this paycheck's
            included, or ``None`` on a stub saved before the column existed
            (the door refuses ``None`` on every save, ruling#5249).
    """
    amount: Decimal
    ytd: Decimal | None


@dataclass(frozen=True)
class OneOffFigure:
    """One named one-off a stub prints (fork 8b, "Keep it as a one-off").

    Attributes:
        name: The name as printed, outer spaces trimmed.
        paycheck_line_kind_id: Which of the paycheck-line kinds it is.
        amount: Its figure for this paycheck, ``>= 0``.
        ytd: A pre-tax one-off's year to date, as :attr:`LineFigure.ytd` is
            a paycheck line's.
    """
    name: str
    paycheck_line_kind_id: int
    amount: Decimal
    ytd: Decimal | None = None


@dataclass(frozen=True)
class StubFigures:
    """Everything a stub RECORDS, as the entry form states it.

    The printed gross and net are not here: they are CHECKS the door runs
    (:class:`PrintedTotals`), not figures the stub keeps (rule 14 -- both are
    derived from these).

    Attributes:
        payday: The stub's date.
        base_pay: The base pay line, ``> 0``.
        ytd_gross: The year-to-date gross printed beside the gross (step#2637),
            or ``None`` on a stub saved before the column existed; the door
            refuses ``None`` on every save (ruling#5249).
        line_amounts: ``paycheck_line_id -> LineFigure`` for each of the
            profile's paycheck lines the stub prints; a line it does not print
            is absent.
        withholdings: ``withholding_kind_id -> TaxFigure``, one per tax.
        one_offs: The one-offs, in the order the form listed them.
        notes: Free text, or ``None``.
    """
    payday: date
    base_pay: Decimal
    ytd_gross: Decimal | None
    line_amounts: Mapping[int, LineFigure]
    withholdings: Mapping[int, TaxFigure]
    one_offs: tuple[OneOffFigure, ...]
    notes: str | None


@dataclass(frozen=True)
class PrintedTotals:
    """The two totals a stub PRINTS, typed once at the door as checks and never stored.

    What the stub's own figures must add up to
    (:class:`~app.services.paycheck_calculator.StubTotals`): the
    gross (ruling **R-SAL99**) and the net (ruling **R-SAL42**).  Both are
    derived from the figures, so keeping either would be a second home for
    it (rule 14); they exist only for the one submission that checks them.

    Attributes:
        gross: The gross pay the stub prints, which R-SAL99 reads as base pay
            plus every taxable earning, and R-SAL102 as that plus every
            after-tax earning on a job whose stub prints them in its gross;
            either holds every amount taxed but not paid to you too
            (step#2638).
        net: The net pay the stub prints.
    """
    gross: Decimal
    net: Decimal


__all__ = ["LineFigure", "OneOffFigure", "PrintedTotals", "StubFigures", "TaxFigure"]
