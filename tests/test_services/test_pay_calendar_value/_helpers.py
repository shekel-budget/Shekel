"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_pay_calendar_value.py``, moved verbatim by ``tools/split``.
"""

from datetime import date

from app.services.pay_calendar import PayCalendar

from tests._test_helpers import eras_of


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


#: Every schedule shape the payday model can express, including the ones
#: production cannot supply.  Each is a ``(name, paydays, cadence)`` triple.
SHAPES = [
    ("contiguous biweekly", BIWEEKLY, 14),
    ("off-cadence paydays", OFF_CADENCE, 14),
    ("an unsaved candidate payday", WITH_UNSAVED, 14),
    ("one payday only", [(1, date(2026, 1, 2))], 14),
    (
        "paydays a day apart -- the one-day period "
        "ck_pay_periods_date_order forbade and C4-c legalised",
        [(1, date(2026, 1, 2)), (2, date(2026, 1, 3)), (3, date(2026, 1, 4))],
        14,
    ),
    (
        "a long stretch between paydays",
        [(1, date(2026, 1, 2)), (2, date(2026, 3, 20))],
        14,
    ),
    ("monthly cadence", [(1, date(2026, 1, 1)), (2, date(2026, 2, 1))], 30),
]


def calendar(paydays=None, cadence=14, user_id=1):
    """Build a calendar, defaulting to the contiguous biweekly shape.

    Args:
        paydays: ``(period_id, payday)`` pairs; ``BIWEEKLY`` when omitted.
        cadence: Days between paydays.
        user_id: The owner.

    Returns:
        The :class:`~app.services.pay_calendar.PayCalendar`.
    """
    paydays = BIWEEKLY if paydays is None else paydays
    return PayCalendar.from_paydays(
        paydays, eras_of(paydays, cadence), user_id, history_opens_on=None,
    )
