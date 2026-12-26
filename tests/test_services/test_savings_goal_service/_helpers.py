"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_savings_goal_service.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.services.pay_calendar import PayCadence
from app.services.pay_rhythm import FixedDays
from app.services.paycheck_calculator import PayLevel


#: 14 days between paydays, 26 a year -- the cadence every figure in this file
#: was hand-computed at, and the value the retired constant assumed for all.
_BIWEEKLY = PayCadence(FixedDays(14))


#: 7 days between paydays, 52 a year.  Chosen for the counterexamples because
#: every figure it produces is exactly double the biweekly one.
_WEEKLY = PayCadence(FixedDays(7))


def _paying(net, cadence):
    """A year of paychecks that each take home *net* at *cadence*.

    What an income-relative target is a share of since step#3129
    (ruling#7125).  Every case here stated one paycheck's net until then, and
    a job whose paychecks are all alike pays the same either way, so each
    expected target is the one it was.  The gross is not read here.
    """
    annual = Decimal(net) * cadence.periods_per_year
    return PayLevel(annual_net=annual, annual_gross=annual, cadence=cadence)
