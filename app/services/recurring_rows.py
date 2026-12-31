"""
Shekel Budget App -- What the Recurring page shows, as plain values

The records :mod:`app.services.recurring_view` answers with and the page draws: a row for each
active definition, one for each archived, the section and the band they add up to.  Each holds
what was worked out for it; none reads the database for a figure.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.services.account_projection import pays_a_card
from app.services.cash_ledger import is_card_payment_definition
from app.services.definition_price import RecurringTemplate, TodaysPrice
from app.services.recurrence import RecurrenceDescription


def goes_into_a_card(between: tuple[Account, Account] | None) -> bool:
    """Whether *between*, a transfer's two accounts or ``None``, ends in a card."""
    return between is not None and pays_a_card(between[1])


@dataclass(frozen=True)
class UnitPair:
    """A monetary figure in both display units.

    ``monthly`` and ``per_paycheck`` are the same underlying commitment
    expressed two ways, each rounded to cents.  Both are ``None`` together
    for a definition that is not a recurring commitment (rule-less, expired,
    or missing/zero amount) -- the page renders a blank equivalent for such a
    row rather than a misleading zero.

    Attributes:
        monthly: The figure for a month, or ``None``.
        per_paycheck: The same for a paycheck, or ``None``.
        is_a_years_average: True where they are a year of a job's paychecks
            averaged rather than the row's Amount converted
            (:func:`~app.services.job_pay.years_pay`), so the page says so
            beside them (ruling#7125): the two are different figures wherever a
            paycheck of the year is not like today's.  Not compared: a row and the
            section it is alone in come to one figure.
    """

    monthly: Decimal | None
    per_paycheck: Decimal | None
    is_a_years_average: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class RecurringRow:
    """One recurring-definition row in a section.

    Attributes:
        template: The ORM template (``TransactionTemplate`` or
            ``TransferTemplate``) this row renders.  Carried whole so the
            template layer can read its name, badges, category / accounts, and
            the edit / archive / delete action links -- none of which the
            producer recomputes.
        equivalent: The monthly + per-paycheck commitment (:class:`UnitPair`),
            both ``None`` for a non-recurring definition.
        recurrence: How the definition repeats, in display terms
            (:class:`~app.services.recurrence.RecurrenceDescription`), or
            ``None`` when it does not repeat -- which is the absence of a
            rule naming the definition, since plan step R2e-3.  Produced
            here rather than in the template (plan step R7a): the phrase is a
            function of what the recurrence MEANS against the owner's
            schedule, and a template holds neither.
        next_date: The engine-assigned due date of the next occurrence on
            or after ``as_of``, or ``None`` when the definition has no
            future recurring occurrence (no rule, or expired).  For a card's
            worked-out payment or a tax return's item, the day of the one
            *price* is, ``None`` with none to come (:func:`_next_date`,
            task#3894).
        share_pct: This row's monthly equivalent as a percentage (0-100) of
            its section's committed monthly total, for the share bar; ``None``
            when the row does not contribute (non-recurring, or
            ``pays_a_card``) or the section total is zero.
        price: What one occurrence commits on the read pass's day, for the
            Amount column and its sort key
            (:func:`~app.services.definition_price.todays_price`,
            ruling#2693): a salary profile's definition shows TODAY's priced
            paycheck -- before the first saved payday, that first paycheck
            (**R-SAL79**) -- a loan payment amount rule 4's figure, its
            standing extra included, and every other definition its price
            series as of the day (rulings **R-SAL71** and **R-SAL73**), so a
            scheduled rise shows once it takes effect.
        between: The two accounts a transfer moves money between on the read pass's day,
            source first, as *price* is that day's price (step#5218); ``None`` for every
            other row.
    """

    template: RecurringTemplate
    equivalent: UnitPair
    recurrence: RecurrenceDescription | None
    next_date: date | None
    share_pct: Decimal | None
    price: TodaysPrice
    between: tuple[Account, Account] | None

    @property
    def amount(self) -> Decimal:
        """The Amount column's figure (:attr:`price`)."""
        return self.price.amount

    @property
    def pays_a_card(self) -> bool:
        """Whether it is a transfer whose money goes into a card.

        Its Amount and monthly figure stand (a payment the card works out has none,
        task#3700), and it is in no subtotal, share or band figure, because the card's bills
        it pays are (ruling#3527).
        """
        return goes_into_a_card(self.between)

    @property
    def is_a_years_average(self) -> bool:
        """Whether *equivalent* is a year of a job's paychecks averaged (:class:`UnitPair`)."""
        return self.equivalent.is_a_years_average

    @property
    def goes_with_its_card(self) -> bool:
        """Whether this row is a card's worked-out payment, archived only with its card.

        :func:`~app.services.cash_ledger.is_card_payment_definition` asked of
        the row's own definition: such a payment is archived and deleted only
        with its card (task#3757), so the page offers it no Archive.  A
        fixed payment into a card is a plain transfer, and ``False``.
        """
        return is_card_payment_definition(self.template)


@dataclass(frozen=True)
class ArchivedRow:
    """One archived recurring definition, for the collapsed Archived drawer.

    Archived definitions carry no monthly equivalent, no next date and no
    share -- they are inactive and excluded from every total -- so they are a
    different value from :class:`RecurringRow` rather than one with four fields
    permanently ``None``.  What they DO carry is how they repeated, which the
    drawer shows so an archived definition can be recognised before it is
    unarchived or permanently deleted.

    Attributes:
        template: The ORM template, carried whole for its name, kind and
            action links.
        recurrence: How it repeats, or ``None`` for a non-repeating
            definition.
        price: What one occurrence would commit on the read pass's day, by
            the rule that prices its rows
            (:func:`~app.services.definition_price.todays_price`,
            ruling#2693) -- the same figure the active list's Amount
            column shows, so a definition reads one price on either side of
            an archive.  The drawer read the stored ``default_amount`` until
            plan step X-bp.
    """

    template: RecurringTemplate
    recurrence: RecurrenceDescription | None
    price: TodaysPrice

    @property
    def amount(self) -> Decimal:
        """The Amount column's figure (:attr:`price`)."""
        return self.price.amount

    @property
    def goes_with_its_card(self) -> bool:
        """Whether this row is a card's worked-out payment, deleted only with its card.

        :attr:`RecurringRow.goes_with_its_card`'s question, asked of an
        archived definition, so the drawer offers it no Delete
        (task#3757).
        """
        return is_card_payment_definition(self.template)


@dataclass(frozen=True)
class RecurringSection:
    """One kind-grouped section (income, expenses, or transfers).

    ``rows`` are ordered by monthly-equivalent cost descending (the locked
    default landing order), non-recurring rows last.  ``subtotal`` is the
    section's committed total in both units: the same full-precision
    filter+sum ``obligations_aggregator.committed_monthly`` makes, rounded
    once, over the rows that do not pay a card.  So it equals that aggregator
    for the income and expense sections by construction, and for the
    transfers section over the rows that do not pay a card, which this leaves
    out (ruling#3527), as the emergency-fund floor on ``/savings`` does
    before it calls the aggregator, counting the card's bills instead (
    task#3700).
    """

    rows: tuple[RecurringRow, ...]
    subtotal: UnitPair


@dataclass(frozen=True)
class SummaryBand:
    """The obligations kernel: committed income vs outflow, no projection.

    Measured from the recurring definitions themselves (never a balance
    projection), so it stands in for the retired /obligations monthly lens.

    Attributes:
        income: Committed recurring income, both units.
        expenses: Committed recurring expenses, both units.
        transfers_out: Committed recurring transfers, both units, less any
            into a card (ruling#3527; :attr:`RecurringRow.pays_a_card`).
        net: ``income - expenses - transfers_out`` per unit, computed from
            the rounded section subtotals so the tile equals what the shown
            figures subtract to.
        expenses_pct_of_income: Expenses as a percentage (0-100) of income,
            or ``None`` when income is zero (no ratio to show).
    """

    income: UnitPair
    expenses: UnitPair
    transfers_out: UnitPair
    net: UnitPair
    expenses_pct_of_income: Decimal | None


@dataclass(frozen=True)
class RecurringView:
    """The full display model for the unified Recurring surface."""

    income: RecurringSection
    expenses: RecurringSection
    transfers: RecurringSection
    band: SummaryBand


__all__ = [
    "ArchivedRow", "RecurringRow", "RecurringSection", "RecurringView", "SummaryBand",
    "UnitPair", "goes_into_a_card",
]
