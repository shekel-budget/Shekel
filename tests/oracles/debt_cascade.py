"""The debt payoff strategies worked out DAY BY DAY, as an ORACLE.

Plan step **recurrence:R16-f** (ruling plan#4930) put the debt-strategy page
on the one loan replay: each loan is replayed WHOLE, once, over its own bills
plus the money the other loans free, and the money is known before the replay
because it reaches one loan at a time.  That argument is what could be wrong,
so this oracle does not use it.  It keeps one pot of money and walks the
calendar a day at a time, every loan side by side, the way an owner would pay
them: no loan is ever walked ahead of another, and nothing is worked out
before its day.

**Independent in its composition, not in its primitive.**  The due dates, the
bill that closes a loan, which terms a bill is charged on, what a payment
leaves over and where it goes are all spelled here and read nothing from the
app.  The one month's interest is :func:`~app.utils.money.installment_interest`
itself, for the reason ``loan_monthly_composition`` gives: a second spelling of
the rounding would grade the app on a formula it does not use.

The rulings it states, in the order a day applies them:

* a bill already due on the read is paid the day after, with no money but its
  own (plan#3983);
* the owner's extra falls on the first-priority loan's own due days after the
  read;
* a loan that is paid off goes on setting aside its level payment on each of
  its due days after the read;
* the pot waits for the next bill of the loan being paid off (plan#4931);
* a loan's last bill pays exactly what is owed, whatever was ready for it.

Test infrastructure, never imported by ``app/``.
"""

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.enums import InterestAccrualConventionEnum
from app.utils.money import installment_interest

_ZERO = Decimal("0.00")
_ONE_DAY = timedelta(days=1)
#: Any one month: the convention charges a twelfth of the year for each.
_ONE_MONTH = (date(2000, 1, 1), date(2000, 2, 1))


@dataclass(frozen=True)
class StatedDebt:
    """One loan as its note states it, nothing of it paid yet.

    Attributes:
        lent: What it lent, all of it still owed.
        originated: The day it was made; its first bill falls the month after.
        payment_day: The day of the month it bills on, or the month's last.
        term: How many bills it has.
        terms: ``(from day, annual rate, level payment)``, ascending.
    """

    lent: Decimal
    originated: date
    payment_day: int
    term: int
    terms: tuple[tuple[date, Decimal, Decimal], ...]

    def due(self, number: int) -> date:
        """The day bill *number* is due, counted from 1 and on past the term."""
        months = self.originated.year * 12 + self.originated.month - 1 + number
        year, month = divmod(months, 12)
        last = calendar.monthrange(year, month + 1)[1]
        return date(year, month + 1, min(self.payment_day, last))

    def terms_for(self, due: date) -> tuple[Decimal, Decimal]:
        """The rate and level payment in effect the day before *due*."""
        in_effect = [
            (rate, level) for start, rate, level in self.terms
            if start <= due - _ONE_DAY
        ]
        return in_effect[-1] if in_effect else self.terms[0][1:]


@dataclass
class OraclePayoff:
    """One loan's state as the days go by, and what it came to.

    Attributes:
        debt: The loan.
        owed: What is owed now.
        billed: How many bills it has had.
        interest: Interest paid so far.
        paid: Principal and interest paid so far.
        paid_off_on: The day it was paid off, once it is.
        month_ends: ``{(year, month): owed}`` at the last payment of each month.
    """

    debt: StatedDebt
    owed: Decimal
    billed: int = 0
    interest: Decimal = _ZERO
    paid: Decimal = _ZERO
    paid_off_on: date | None = None
    month_ends: dict[tuple[int, int], Decimal] = field(default_factory=dict)

    @property
    def next_due(self) -> date:
        """The day of its next bill."""
        return self.debt.due(self.billed + 1)

    def _next_bill(self) -> tuple[Decimal, Decimal, bool]:
        """Its next bill: the month's interest, its level payment, whether it is the last."""
        rate, level = self.debt.terms_for(self.next_due)
        charge = installment_interest(
            self.owed, rate, *_ONE_MONTH,
            InterestAccrualConventionEnum.MONTHLY_1_12,
        )
        return charge, level, self.billed + 1 == self.debt.term

    def clears_alone(self) -> bool:
        """Whether its next bill pays it off with no money but its own."""
        charge, level, is_last = self._next_bill()
        return is_last or level >= self.owed + charge

    def pay(self, on_day: date, pot: Decimal) -> Decimal:
        """Pay its next bill on *on_day* with *pot* added; return what is left over."""
        charge, level, is_last = self._next_bill()
        ready = level + pot
        to_clear = self.owed + charge
        payment = to_clear if is_last else min(ready, to_clear)
        self.billed += 1
        self.owed = to_clear - payment
        self.interest += charge
        self.paid += payment
        self.month_ends[(on_day.year, on_day.month)] = self.owed
        if self.owed == _ZERO:
            self.paid_off_on = on_day
            return max(ready - to_clear, _ZERO)
        return _ZERO


def _set_aside(
    walks: list[OraclePayoff], extra: Decimal, day: date,
) -> Decimal:
    """What *day* itself adds to the pot: the extra, and each paid-off loan's payment."""
    first = walks[0].debt
    added = extra if _is_due(first, day) else _ZERO
    for walk in walks:
        if walk.paid_off_on is not None and _is_due(walk.debt, day):
            added += walk.debt.terms_for(day)[1]
    return added


def _is_due(debt: StatedDebt, day: date) -> bool:
    """Whether *day* is one of *debt*'s due days, past its term too."""
    number = (
        (day.year - debt.originated.year) * 12
        + day.month - debt.originated.month
    )
    return number >= 1 and debt.due(number) == day


def _pay_a_day(walks: list[OraclePayoff], day: date, pot: Decimal) -> Decimal:
    """Pay every bill due on *day* and return what is left in the pot."""
    due = [
        walk for walk in walks
        if walk.paid_off_on is None and walk.next_due == day
    ]
    while True:
        target = next(
            (walk for walk in walks if walk.paid_off_on is None), None,
        )
        for walk in [w for w in due if w is not target and w.clears_alone()]:
            pot += walk.pay(day, _ZERO)
            due.remove(walk)
        if target not in due:
            break
        pot = target.pay(day, pot)
        due.remove(target)
        if target.paid_off_on is None:
            break
    for walk in due:
        walk.pay(day, _ZERO)
    return pot


def pay_day_by_day(
    debts: list[StatedDebt], extra: Decimal, as_of: date,
) -> list[OraclePayoff]:
    """Pay *debts*, in priority order, a day at a time until none is owed.

    Args:
        debts: The loans, the one to pay off first at the front.
        extra: The owner's extra a month.
        as_of: The day of the read.

    Returns:
        Each loan's :class:`OraclePayoff`, in the same order.
    """
    walks = [OraclePayoff(debt=debt, owed=debt.lent) for debt in debts]
    day = as_of + _ONE_DAY
    pot = _ZERO
    for walk in walks:
        while walk.paid_off_on is None and walk.next_due <= as_of:
            pot += walk.pay(day, _ZERO)
    while any(walk.paid_off_on is None for walk in walks):
        pot += _set_aside(walks, extra, day)
        pot = _pay_a_day(walks, day, pot)
        day += _ONE_DAY
    return walks
