"""Which balance typed for a card holds money the card counts from its date, not yet marked.

:meth:`~app.services.cash_ledger.StatementCoverage.planned_anchor_holding` over three balances:
A typed for Jan 5, then B and C both typed for Jan 17.
"""

from datetime import date, datetime, time, timezone

import pytest

from app.services.cash_ledger import StatementCoverage
from app.services.money_moved import Side
from app.utils.kinds_of_day import MovedOn, ObservedOn
from tests._test_helpers import an_entered_day

_A, _B, _C = 11, 12, 13
_TYPED = StatementCoverage(
    anchor_ids=(_A, _B, _C),
    observed_days=tuple(
        ObservedOn(date(2026, 1, day)) for day in (5, 17, 17)
    ),
)


@pytest.mark.parametrize(("day", "after", "held_by"), [
    pytest.param(date(2026, 1, 5), None, _A, id="on a balance's day it is inside it"),
    pytest.param(date(2026, 1, 6), None, _B, id="after one, the next holds it"),
    pytest.param(date(2026, 1, 18), None, None, id="after them all, none does"),
    pytest.param(date(2026, 1, 17), _B, _C, id="known not to be in B, C holds it"),
    pytest.param(date(2026, 1, 17), _C, None, id="known not to be in C, none does"),
    pytest.param(date(2026, 1, 18), _B, None, id="not in B and after C, none does"),
])
def test_the_balance_that_holds_it(day, after, held_by):
    """Marking it paid on that day moves it into no balance and out of none (ruling#2926)."""
    assert _TYPED.planned_anchor_holding(day, after) == held_by
    assert _TYPED.anchor_holding(Side(
        id=1, account_id=1, bank_day=MovedOn(day, an_entered_day(day).basis),
        balance_id=None, after_balance_id=after, sent_on=None,
        recorded_at=datetime.combine(day, time(12), tzinfo=timezone.utc),
    )) == held_by
