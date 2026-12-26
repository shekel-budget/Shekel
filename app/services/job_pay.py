"""
Shekel Budget App -- What the job behind a salary definition pays, today and in a year

The Recurring page's Amount for a salary row is today's paycheck and its monthly figure a share
of the year's (step#3129), so both are read off one job at one paycheck's terms, here.  What
every other definition asks, and what a month of any of them commits, is
:mod:`app.services.obligations_aggregator`'s.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition and a read pass in, plain
values out; no Flask symbol, no query of its own and no write.
"""

from typing import TYPE_CHECKING

from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext
from app.services.salary_paydays import current_paycheck

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import DerivedPeriod
    from app.services.paycheck_calculator import PayLevel
    from app.services.salary_row_pricing import SalaryPricing


def years_pay(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> "PayLevel | None":
    """What the job behind a salary definition pays in a YEAR, else ``None``.

    **What the definition's monthly figure is a share of** (step#3129, ruling#7125): a
    year of paychecks at the terms of today's, which every payday between two changes of
    pay, deductions or taxes answers alike.
    :func:`~app.services.obligations_aggregator.monthly_or_none` turned
    :func:`~app.services.obligations_aggregator._todays_paycheck` itself into a month
    until then, so the salary row, the income total and the net all jumped at a payday a
    deduction skips and jumped back at the next. The Recurring page asks this too, to
    say that a row's figure is an average. The pricer remembers the year
    (:meth:`~app.services.income_service.ProfilePaychecks.level`), and it is priced
    only when a monthly figure is asked for: a reader of
    :func:`~app.services.obligations_aggregator.todays_price` alone prices one paycheck.

    Args:
        template: The recurring definition.
        ctx: The read pass.

    Returns:
        The :class:`~app.services.paycheck_calculator.PayLevel`, or ``None``
        for a definition no job pays (:func:`job_today`).
    """
    job = job_today(template, ctx)
    if job is None:
        return None
    salary, today = job
    return salary.level_on(template.id, today)


def job_today(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> "tuple[SalaryPricing, DerivedPeriod] | None":
    """The pass's salary pricer and the paycheck it reads today, or ``None`` with neither.

    What :func:`~app.services.obligations_aggregator._todays_paycheck` and
    :func:`years_pay` both ask, so a row's Amount and its monthly figure are read off
    one job at one paycheck's terms. Which paycheck is today's is
    :func:`~app.services.salary_paydays.current_paycheck`'s to say, the savings page's
    too since step#3129: past the horizon the projected paycheck, and **before the first
    SAVED payday that first saved paycheck** (ruling **R-SAL79**): there is no paycheck
    today to price, and the copy was exactly the figure the ruling retired -- one a
    salary EDIT made in that window left at GROSS pay when the ruling was made, because
    the edit door wrote the gross and ``salary_regeneration`` re-stated the net only
    once a saved period contained the day (the gross write went at plan step
    salary:X-av-3a, the re-statement at X-bp).

    **``None`` from either reader** -- the definition is priced by its own rule instead
    (:data:`~app.services.obligations_aggregator._TODAYS_PRICE_BY_RULE`) -- for every
    definition no active profile drives in the pass's scenario, which is every
    definition but a salary one (the pricer's answer), and for a transfer. Two further
    branches answer ``None`` for a salary definition, and neither is a state the
    application produces: a pass with NO baseline scenario (``BaselineMissingError``'s
    docstring: every owner is registered with one and nothing deletes it), where no
    profile is in scope; and a calendar holding NO saved payday. **Both REFUSE one tier
    down since plan step X-bp**, where they showed the stored copy until then: rule 3
    refuses a definition whose amount is derived (``cash_ledger.stated_prices``), which
    is the refusal its rows would raise, and there is no copy left to show. For every
    OTHER transaction template the guards carry weight, because they are asked before
    the pricer says the template is no salary one: they are what lets
    :func:`~app.services.obligations_aggregator.committed_monthly` answer the
    ``/savings`` floor for such an owner, as ``recurrence.has_ended`` intends, and lets
    a page of rule-less rows render. **The Archived drawer reads this too since plan
    step X-bp** (:func:`~app.services.obligations_aggregator.todays_price`), so a salary
    template archived while its profile stays active shows today's paycheck there rather
    than the stored copy, which was the one place the page still showed it. The state
    itself is still a defect: two doors allow it -- the archive door, and the
    hard-delete door's archive fallback for a template with settled history or a
    standing merchant rule -- and ruling **R-SAL81** makes the door the defect to fix
    rather than the drawer: finding **SAL-579**, owned by plan step salary:S13, which
    refuses the archive or archives the profile with it so the state cannot arise.

    Args:
        template: The recurring definition.
        ctx: The read pass: its pricer, its scenario, its calendar and its day.

    Returns:
        ``(pricer, paycheck)``, or ``None`` where no job can be asked about.
    """
    if not isinstance(template, TransactionTemplate):
        return None
    basis = ctx.amounts_or_none()
    if basis is None:
        return None
    today = current_paycheck(ctx.calendar(), ctx.as_of)
    if today is None:
        return None
    return basis.salary, today


__all__ = ["job_today", "years_pay"]
