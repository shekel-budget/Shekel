"""Rules that answer ANOTHER paycheck, so a test can see who asks them (step#6533).

The paycheck an item was planned for, the one it is in and the one its recorded money counts in
are the same paycheck on most rows, so an ordinary test cannot tell a reader that asks for the
right one from a reader that does not.  Here each rule answers the paycheck AFTER the one it
answers, and a test says what follows it and what does not.
"""

from collections.abc import Callable
from datetime import timedelta

from app.services import adding_to_a_row, cash_flow_set, companion_service, unpaid_item
from app.services.money_moved import Share, may_count_in
from app.services.pay_calendar import DerivedPeriod, PayCalendar, calendar_for


def _paycheck_after(user_id: int) -> Callable[[DerivedPeriod], DerivedPeriod]:
    """Return what gives the paycheck after one: a saved one, or past those a forecast's."""
    calendar = calendar_for(user_id)

    def after(period: DerivedPeriod) -> DerivedPeriod:
        return calendar.span_containing(period.end_date + timedelta(days=1))

    return after


def unpaid_items_wait_one_paycheck(monkeypatch, user_id: int) -> None:
    """From here on, every unpaid item of the owner's is in the paycheck after its planned one."""
    monkeypatch.setattr(unpaid_item, "waits_in", _paycheck_after(user_id))


def recorded_money_counts_one_paycheck_on(monkeypatch, user_id: int) -> None:
    """From here on, all the owner's recorded money counts in the paycheck after its own.

    The clause that finds it in the database moves with the rule, as it is to: it asks for the
    money of a paycheck and of the one before, more than counts there.
    """
    after, counted_in = _paycheck_after(user_id), Share.counted_in

    def one_on(share: Share, calendar: PayCalendar) -> DerivedPeriod:
        return after(counted_in(share, calendar))

    def or_the_one_before(plan, period_ids, calendar):
        return may_count_in(plan, {
            *period_ids,
            *(
                period.period_id for period in calendar_for(user_id).saved()
                if after(period).period_id in period_ids
            ),
        }, calendar)

    monkeypatch.setattr(Share, "counted_in", one_on)
    for reader in (adding_to_a_row, cash_flow_set, companion_service):
        monkeypatch.setattr(reader, "may_count_in", or_the_one_before)


def everything_is_one_paycheck_on(monkeypatch, user_id: int) -> None:
    """Both of the above: what is unpaid waits a paycheck, and what is recorded counts there."""
    unpaid_items_wait_one_paycheck(monkeypatch, user_id)
    recorded_money_counts_one_paycheck_on(monkeypatch, user_id)
