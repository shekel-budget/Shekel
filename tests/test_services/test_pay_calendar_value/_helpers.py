"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_pay_calendar_value.py``, moved verbatim by ``tools/split``.
"""

from datetime import date

from app.enums import BusinessDayShiftEnum
from app.services.pay_calendar import PayCalendar
from app.services.pay_rhythm import Era, Monthly, Rhythm, SemiMonthly

from tests._test_helpers import era_of, eras_of


#: A contiguous biweekly schedule -- production's shape, four paydays of it.
#: Ids are deliberately not 0-based so a test cannot pass by confusing an id
#: with an ordinal, which is the confusion ledger row P13 is about.
BIWEEKLY = [
    (10, date(2026, 1, 2)),
    (11, date(2026, 1, 16)),
    (12, date(2026, 1, 30)),
    (13, date(2026, 2, 13)),
]


#: Paydays that are NOT one cadence apart, so ``lead(start) - 1`` and
#: ``start + cadence - 1`` give different answers.  Every test about a derived
#: end needs this shape: on ``BIWEEKLY`` the two rules coincide, so an
#: assertion written there passes against the defect it is meant to catch.
OFF_CADENCE = [
    (10, date(2026, 1, 2)),
    (11, date(2026, 1, 16)),
    (12, date(2026, 1, 20)),
]


#: A calendar holding an UNSAVED candidate payday, which
#: :func:`~app.services.pay_calendar.derive_periods` accepts by design and plan
#: step C3's writer will build.  ``filing_period`` must not hand one of these
#: to a ``NOT NULL`` foreign key.
WITH_UNSAVED = [
    (None, date(2026, 1, 2)),
    (11, date(2026, 1, 16)),
]


#: The same shape with the candidate INSIDE the saved set rather than at its
#: head, which is the axis ``WITH_UNSAVED`` does not vary and the only one on
#: which :meth:`PayCalendar.saved` behaves differently: filtering the candidate
#: out leaves a hole where slicing never can.  ``pay_period_write`` cannot
#: build it today (its floor keeps candidates after the last saved payday) and
#: plan step **C6** builds it by design.
WITH_INTERIOR_UNSAVED = [
    (10, date(2026, 1, 2)),
    (None, date(2026, 1, 16)),
    (12, date(2026, 1, 30)),
]


def _day_of_month_era(effective_from, cadence):
    """Return an era paid on stated days of the month, moving no payday.

    Args:
        effective_from: The era's first nominal payday, on *cadence*'s grid.
        cadence: A :class:`~app.services.pay_rhythm.Monthly` or
            :class:`~app.services.pay_rhythm.SemiMonthly`.

    Returns:
        The :class:`~app.services.pay_rhythm.Era`.
    """
    return Era(effective_from, Rhythm(cadence, BusinessDayShiftEnum.NONE))


def _on_one_era(name, paydays, cadence):
    """Return a :data:`SHAPES` row for an owner who has held ONE fixed-days rhythm.

    Args:
        name: What the row varies, for a failure message and a test id.
        paydays: Its ``(period_id, payday)`` pairs.
        cadence: Days between paydays, the rhythm phased on the earliest.

    Returns:
        The ``(name, paydays, eras)`` row.
    """
    return name, paydays, eras_of(paydays, cadence)


#: The schedules this package's sweeps run over, each a
#: ``(name, paydays, eras)`` row for :func:`calendar_over`.
#:
#: A calendar is derived from two inputs.  The rows vary the PAYDAYS by their
#: spacing and by where an unsaved candidate stands among them, and the ERAS by
#: their cadence, their number, their kind (:mod:`app.services.pay_rhythm`) and
#: their business-day convention.  A row varies one of these, so a sweep that
#: fails on it alone names the cause, and what no row varies no sweep over them
#: grades.  **A new way to vary is a row here**, never one appended at the sweep
#: that thought of it.
#:
#: The rows that vary the eras' number, kind or convention hold a record OFF its
#: own plan, the bank having moved a payday (ruling **R-PC47**).  On the plan, a
#: saved period's end read from the next RECORDED payday and one read from the
#: era grid are the same day, so a defect that swaps them could not show.
SHAPES = [
    _on_one_era("contiguous biweekly", BIWEEKLY, 14),
    _on_one_era("off-cadence paydays", OFF_CADENCE, 14),
    _on_one_era("an unsaved candidate below the saved paydays", WITH_UNSAVED, 14),
    _on_one_era(
        "an unsaved candidate between saved paydays", WITH_INTERIOR_UNSAVED, 14,
    ),
    _on_one_era("one payday only", [(1, date(2026, 1, 2))], 14),
    _on_one_era(
        "paydays a day apart -- the one-day period "
        "ck_pay_periods_date_order forbade and C4-c legalised",
        [(1, date(2026, 1, 2)), (2, date(2026, 1, 3)), (3, date(2026, 1, 4))],
        14,
    ),
    _on_one_era(
        "a long stretch between paydays",
        [(1, date(2026, 1, 2)), (2, date(2026, 3, 20))],
        14,
    ),
    _on_one_era(
        "a thirty-day cadence", [(1, date(2026, 1, 1)), (2, date(2026, 2, 1))], 30,
    ),
    (
        # Every fortnight from 01-02, then every week from 01-30, whose first
        # payday the bank paid a day late.
        "a record crossing into a second rhythm",
        [
            (1, date(2026, 1, 2)), (2, date(2026, 1, 16)),
            (3, date(2026, 1, 31)), (4, date(2026, 2, 6)),
        ],
        (era_of(date(2026, 1, 2), 14), era_of(date(2026, 1, 30), 7)),
    ),
    (
        # The 15th of February and of March 2026 are Sundays, each paid on the
        # Friday before.
        "paid monthly, on the 15th",
        [
            (1, date(2026, 1, 15)), (2, date(2026, 2, 13)), (3, date(2026, 3, 13)),
        ],
        (_day_of_month_era(date(2026, 1, 15), Monthly(15)),),
    ),
    (
        # February's 1st and 15th are Sundays too.
        "paid twice a month, on the 1st and 15th",
        [
            (1, date(2026, 1, 1)), (2, date(2026, 1, 15)),
            (3, date(2026, 1, 30)), (4, date(2026, 2, 13)),
        ],
        (_day_of_month_era(date(2026, 1, 1), SemiMonthly((1, 15))),),
    ),
    (
        # 2026-11-26 is Thanksgiving, so the plan pays 11-25; the bank paid 11-24.
        "a rhythm that pays before a closed day",
        [
            (1, date(2026, 11, 12)), (2, date(2026, 11, 24)), (3, date(2026, 12, 10)),
        ],
        (era_of(date(2026, 11, 12), 14, BusinessDayShiftEnum.PRIOR),),
    ),
]


def calendar_over(paydays, eras, user_id=1):
    """Build a calendar over *paydays* and *eras*, with no history stated.

    Args:
        paydays: ``(period_id, payday)`` pairs.
        eras: The owner's eras, ``effective_from`` ascending.
        user_id: The owner.

    Returns:
        The :class:`~app.services.pay_calendar.PayCalendar`.
    """
    return PayCalendar.from_paydays(
        paydays, eras, user_id, history_opens_on=None,
    )


def calendar(paydays=None, cadence=14, user_id=1):
    """Build a one-era calendar, defaulting to the contiguous biweekly shape.

    Args:
        paydays: ``(period_id, payday)`` pairs; ``BIWEEKLY`` when omitted.
        cadence: Days between paydays.
        user_id: The owner.

    Returns:
        The :class:`~app.services.pay_calendar.PayCalendar`.
    """
    paydays = BIWEEKLY if paydays is None else paydays
    return calendar_over(paydays, eras_of(paydays, cadence), user_id)
