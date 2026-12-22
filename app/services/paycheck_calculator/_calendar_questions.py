"""
Shekel Budget App -- Paycheck engine: the questions asked of the CALENDAR.

The two reads behind the first of the "four calendar questions" the package
docstring names -- a payday's position among its month's paydays
(:func:`_month_ordinal`, the third-paycheck badge's read; the two deduction
cadences read it too until plan step salary:R15-b moved each line's cadence
onto its own recurrence rule), and whether that position is the month's third
or later (:func:`_is_third_paycheck`).  The other two questions walk the
year's earlier paydays and so live beside what they price: the year's Social
Security and Medicare is :class:`~._stubs.YearToDate`, beside the pay stubs
that price each payday, and a capped deduction's own year-to-date is
:func:`~._lines._cumulative_line_before`, beside the lines it caps.

Both answer from :class:`~app.services.pay_calendar.PayCalendar` through
:func:`~app.services.pay_calendar.paydays_in_month_through`; the package
docstring carries what answering them from a caller-supplied SEQUENCE cost
(plan step **balance:X-bh-1**, ledger row **D25**).

Split out of the one-module engine at plan step **salary:C12** (ledger row
**P64**).  This leaf imports the calendar module below the engine and nothing
of the package.  *It held the year-to-date wage replay,*
``_get_cumulative_wages``, *until step#2637, which counted the year
in what each paycheck was charged rather than in its wages and moved the
count beside the pay stubs whose differences it now includes.*
"""

from app.services.pay_calendar import PayCalendarError, paydays_in_month_through


def _month_ordinal(calendar, payday):
    """Return this payday's 1-based position among the paydays of its month.

    The ONE calendar read behind both month-position judgements.  With biweekly
    pay most months hold two paydays and twice a year one holds three, so the
    ordinal is 1, 2 or 3 -- but it is derived rather than assumed, because
    the owner's cadence (a ``budget.pay_eras`` row's since plan step
    ``pay_calendar:C17-a``) is user-stated, a day count 1..365 or a day of
    the month, and a daily-paid owner's month holds about thirty.

    It reads the CALENDAR, so the answer is a property of the owner's whole
    schedule rather than of whichever periods a caller was holding: see the
    package docstring's "The four calendar questions" for what the second
    shape cost.

    **It takes a payday rather than a period**, which is what lets the
    annual-cap cumulative call it too: that walk holds bare ``date`` values
    off :func:`~app.services.pay_calendar.paydays_in_year_before`, so a
    period-keyed signature left it spelling the count itself -- two spellings
    of one rule in one file, under a docstring claiming to be the only one.
    An adversarial review of this step measured that; the signature is the
    fix.

    **It REFUSES a period this calendar cannot place**, and an adversarial
    review of this step is why: the count is over the CALENDAR's paydays, not
    over the argument, so a period paired with the wrong owner's calendar was
    answered silently -- measured at 0, 1 and 2 for three foreign paydays in
    one month, each a different wrong answer to the deduction cadence, and 0
    is the reading that skips a 12-per-year deduction and takes a 24-per-year
    one on a third paycheck.  :class:`~app.services.payroll_basis.PayrollBasis`
    makes a narrow payday SET unrepresentable; it cannot make a
    period/calendar MISMATCH unrepresentable,
    because the period arrives separately.  So the mismatch is refused where it
    is detectable rather than described in a docstring, which is the standing
    :func:`~app.services.pay_calendar._views.axis_window`'s own refusal has --
    no caller in ``app/`` reaches it, and it guards the value against one
    assembled by hand.

    Args:
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
        payday: The day the paycheck arrives.  Must be one this owner is paid
            on -- saved, or projected forward at their cadence.

    Returns:
        The 1-based ordinal, never 0.

    Raises:
        PayCalendarError: This owner is not paid on *payday*, so there is no
            position in the month to answer with.  Plan step **balance:X-bh-2**
            NARROWED what reaches here and did not remove it: the rhythm runs
            below the opening payday for an owner who has STATED one, so a
            day on their own phase and at or above their stated opening is
            placed -- the day 2026-03-12 that used to raise for the developer
            prices as March's first paycheck once he states it.  What is left
            is a day OFF that phase, a day below the stated opening, and every
            day below the record for an owner who has stated nothing.
            **For a stated owner this is a WEAKER cross-owner guard and the
            cost is countable**: at a shared cadence one payday in
            ``cadence_days`` lands on their phase, so a mispairing that was
            refused unconditionally is refused about thirteen times in
            fourteen.  For an unstated owner -- which is every owner until
            they answer -- the old strictness is unchanged.
    """
    paydays = paydays_in_month_through(calendar, payday)
    if not paydays or paydays[-1] != payday:
        raise PayCalendarError(
            f"user {calendar.user_id} is not paid on {payday.isoformat()}, "
            f"so that paycheck has no position among the paydays of its "
            f"month and the deduction cadence cannot be answered.  Their "
            f"calendar holds {len(calendar.periods)} payday(s) and "
            f"{len(paydays)} in that month at or before it.  A paycheck is "
            f"priced against the calendar it belongs to; pairing one owner's "
            f"period with another's schedule, or naming a day off their "
            f"cadence or below the day their paychecks began, reaches here."
        )
    return len(paydays)


def _is_third_paycheck(month_ordinal):
    """Whether a payday at this month position is its month's THIRD or later.

    **The rule written once**, for the two consumers that ask it: the deduction
    cadence below (a 24-per-year deduction is not taken on it) and
    :attr:`~._breakdown.PeriodInfo.is_third_paycheck`, which the salary cockpit, the
    projection ledger and the paycheck-anatomy fragment all render.  Two
    spellings of ``>= 3`` would be two places for the boundary to move.

    ``>=`` rather than ``==`` because a cadence shorter than fourteen days puts
    a fourth, fifth or thirtieth payday in a month, and a 24-per-year deduction
    is taken on the first two of them and no more.

    Args:
        month_ordinal: The payday's 1-based position in its calendar month, as
            :func:`_month_ordinal` returns it.

    Returns:
        ``True`` when the payday is the month's third or later.
    """
    return month_ordinal >= 3
