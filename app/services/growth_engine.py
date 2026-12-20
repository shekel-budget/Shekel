"""
Shekel Budget App -- Compound Growth Engine Service

The pure arithmetic behind every modelled return and contribution: the one
compound-growth formula, the cap at a calendar year's contribution limit and
the employer's share of a paycheck.

**It projects nothing** (rulings plan#4198, plan#4842 and plan#4915): what an
account will hold is the balance seam's fold (``balance_at._asset_fold``),
which reads the formulas here, and the line of what an owner would need to hold
is drawn from that (``retirement_readiness._build_needed_path``).

All functions are pure (no DB access) -- data is passed in as arguments.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.utils.money import round_money

ZERO = Decimal("0")


def cap_contribution_at_limit(
    contribution: Decimal,
    annual_contribution_limit: Decimal | None,
    ytd_contributions: Decimal,
) -> Decimal:
    """Cap a per-period employee contribution at the remaining annual limit.

    Read by the balance seam's contribution walk
    (``balance_at._asset_contributions``), which every page showing a real
    account's contributions reads (HIGH-07 / F-043 / F-055).  The capped value
    is what must be fed to :func:`calculate_employer_contribution`, so a match
    is never sized off money the limit kept out.

    Args:
        contribution:               Decimal employee contribution proposed
                                    for the period.  Negatives are
                                    clamped to zero.
        annual_contribution_limit:  Decimal annual cap, or ``None`` for
                                    accounts with no IRS limit (e.g.
                                    Brokerage).  ``None`` means
                                    "uncapped"; a stored ``Decimal("0")``
                                    means "no contributions allowed this
                                    year" (E-12: zero is a value, not
                                    missing).
        ytd_contributions:          Decimal contributions already made in
                                    the current year.

    Returns:
        Decimal contribution capped at ``max(annual_limit - ytd, 0)``
        when a limit is set, else ``max(contribution, 0)``.
    """
    contribution = Decimal(str(contribution))
    if annual_contribution_limit is None:
        return max(contribution, ZERO)
    annual_contribution_limit = Decimal(str(annual_contribution_limit))
    ytd_contributions = Decimal(str(ytd_contributions))
    remaining_limit = max(annual_contribution_limit - ytd_contributions, ZERO)
    return max(min(contribution, remaining_limit), ZERO)


def calculate_employer_contribution(
    employer_params: dict | None,
    employee_contribution: Decimal,
    gross: Decimal | None,
) -> Decimal:
    """Calculate the employer contribution for a single pay period.

    Args:
        employer_params: The configured contribution, as
            ``investment_projection.employer_contribution_params`` builds it,
            or ``None`` for an account with none.  Keys:

            - type_id: ``ref.employer_contribution_types.id`` -- the
              flat_percentage or match row (#38)
            - flat_percentage: Decimal (for flat_percentage type)
            - match_percentage: Decimal (for match type)
            - match_cap_percentage: Decimal (for match type)
        employee_contribution: Decimal amount the employee contributed.
        gross: What the paycheck's percentages are taken OF: the funding job's
            pay on this payday (ruling **R-SAL2**: a fact about a payday, never
            a constant).  ``None`` only where there is no contribution to size.

    Returns:
        Decimal employer contribution amount; ``$0.00`` when none is
        configured.

    Raises:
        ValueError: A contribution is configured and *gross* is ``None``.  It
            was read as ``$0.00`` of pay until plan task plan#4847, so a caller
            that forgot it lost the employer's money in silence (finding
            plan#1787).  An account whose funding job is not recorded models no
            employer money (developer, 2026-09-04), and it is the caller, which
            knows that, that says so.
    """
    if not employer_params:
        return ZERO
    if gross is None:
        raise ValueError(
            "an employer contribution is a percentage of a paycheck's pay, and "
            "this one was given none: pass the funding job's gross for the "
            "payday, or no employer_params when no job funds the account."
        )

    emp_type_id = employer_params.get("type_id")

    flat_id = ref_cache.employer_contribution_type_id(
        EmployerContributionTypeEnum.FLAT_PERCENTAGE
    )
    match_id = ref_cache.employer_contribution_type_id(
        EmployerContributionTypeEnum.MATCH
    )

    if emp_type_id == flat_id:
        pct = Decimal(str(employer_params.get("flat_percentage", 0)))
        return round_money(gross * pct)

    if emp_type_id == match_id:
        match_pct = Decimal(str(employer_params.get("match_percentage", 0)))
        cap_pct = Decimal(str(employer_params.get("match_cap_percentage", 0)))
        matchable_salary = round_money(gross * cap_pct)
        matched_amount = min(employee_contribution, matchable_salary)
        return round_money(matched_amount * match_pct)

    return ZERO


def growth_rate_for_days(
    assumed_annual_return: Decimal, days: int,
) -> Decimal:
    """Scale an annual return down to a whole number of calendar days.

    **The one compound-growth formula in the app**, and the only place
    ``(1 + annual) ** (days / 365) - 1`` is written.  Everything that grows
    money over time reaches it: the balance seam's per-day compound accrual
    (``balance_at._asset_return``), which every real account's projection reads,
    the needed line on /retirement (:mod:`app.services.retirement_readiness`),
    the retirement contribution solver's annuity factor
    (:mod:`app.services.retirement_levers`) and the property equity chart.

    It takes a DAY COUNT rather than a period, and plan step **C2-e** is why.
    The parameter used to be a duck-typed "period object" read only for its two
    dates, and because anything with those two attributes satisfied it, three
    separate impostor types grew to be passed here -- ``SyntheticPeriod``
    (deleted at C2-e, ledger row **P17**), ``_asset_fold._ONE_DAY_SPAN`` and
    ``property_equity_chart._AppreciationSpan``, none of them a pay period and
    all of them existing only to reach this function.  A caller holding two
    real dates uses :func:`span_return_rate`; a caller that knows only the
    length of the span -- the seam's per-day rate is the same on every day of
    every year -- calls this directly and invents no date at all.

    Args:
        assumed_annual_return: Decimal annual return rate (e.g. 0.07 for 7%).
        days: The number of calendar days to scale to.  Must be at least 1.

    Returns:
        Decimal compound rate ``(1 + annual) ** (days / 365) - 1``.

    Raises:
        ValueError: *days* is below 1.  There is no such thing as growth over a
            zero-day or negative span, and the honest failure is louder than any
            number this could return: the branch this REPLACES silently
            substituted the 14-day biweekly rate, so a caller with its dates
            crossed was handed a plausible figure instead of an error.  Like
            :func:`span_return_rate`'s, it is a boundary guard rather than a
            live branch -- ``_asset_return`` passes the literal 1.
    """
    if days < 1:
        raise ValueError(
            f"growth cannot be scaled to {days} day(s): a compound rate is "
            f"defined over at least one calendar day.  This used to fall back "
            f"to the 14-day biweekly rate, which turned a caller's crossed "
            f"dates into a believable return rather than a failure."
        )
    return (
        (1 + assumed_annual_return)
        ** (Decimal(str(days)) / Decimal("365"))
        - 1
    )


def span_return_rate(
    assumed_annual_return: Decimal, first_day: date, last_day: date,
) -> Decimal:
    """Compound return rate over ``[first_day, last_day]``, counted INCLUSIVELY.

    The date door onto :func:`growth_rate_for_days`, and it exists so the
    ``+ 1`` is written once.  Pay periods carry an inclusive last day: a
    standard 14-calendar-day period runs ``start`` .. ``start + 13`` and the
    next one starts the following day -- every period ends the day before its
    NEXT payday, which for the last one is the PROJECTED payday rather than a
    recorded neighbour (one rule since plan step ``pay_calendar:C14-c``).  The
    span is therefore ``(last_day - first_day).days + 1`` --
    14 for a standard biweekly period, not 13.  Counting exclusively (the old
    ``end - start`` without the ``+ 1``) dropped one calendar day per period;
    because consecutive periods tile the calendar with no gaps, that lost 1 day
    in 14 (~26 days a year, ~7.1%) of compounding, so a configured 10.5%
    annual return behaved as only ~9.69% effective.  An inclusive count
    open-coded at each caller would be one chance each to reintroduce exactly
    that.

    A same-day span is one day of growth (``(0).days + 1 == 1``).

    Args:
        assumed_annual_return: Decimal annual return rate (e.g. 0.07 for 7%).
        first_day: Inclusive first day of the span.
        last_day: Inclusive last day of the span.

    Returns:
        Decimal compound rate over the inclusive span.

    Raises:
        ValueError: *last_day* precedes *first_day*.  **No call path in
        ``app/`` can produce one** since plan step C2-e -- every period reaching
        here is a
        :class:`~app.services.pay_calendar.DerivedPeriod`, whose end is the day
        before its next payday and so is never below its own start -- a
        cadence carrying a displacing convention is held to a floor no two
        paydays can be displaced onto one day under (ruling
        **pay_calendar:R-PC59**) -- and its one date-pair caller
        (``property_equity_chart``) selects strictly forward dates.  It is a
        boundary guard on a public function, not a live branch -- the same
        standing :meth:`~app.services.pay_calendar.PayCalendar.overlapping`'s
        crossed-range refusal has.
    """
    return growth_rate_for_days(
        assumed_annual_return, (last_day - first_day).days + 1,
    )
