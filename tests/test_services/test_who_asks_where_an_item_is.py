"""Who asks where an item or its money IS, and who asks which paycheck it was planned for.

They are one paycheck on every row today (step#6533), so each case here moves what is unpaid, or
where recorded money counts, one paycheck on (:mod:`tests._another_paycheck`) and asks a reader
where it finds one: a list of what is in a paycheck follows it, and a report by day and a link
between two accounts do not.  That no balance, price or day follows it is graded on every figure
at once (``tests/test_figures/test_who_asks_where_an_item_is.py``).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.account_use import bills_using
from app.services.balance_at import (
    BalanceContext,
    cash_moved_by_item,
    expenses_paid_from,
)
from app.services.cash_flow_set import (
    AttributionSpan,
    CashFlowSet,
    DrawnSpan,
    Paychecks,
    PlanBand,
    PlanScope,
    load_plan_items,
)
from app.services.companion_service import get_visible_transactions
from app.services.recorded_contributions import transfer_linked_account_ids
from app.services.transfer_legs import cell_key
from tests._another_paycheck import (
    recorded_money_counts_one_paycheck_on,
    unpaid_items_wait_one_paycheck,
)
from tests._empty import EMPTY_LIST
from tests._events import paid
from tests._recurring_items import empty_savings
from tests._test_helpers import (
    create_transfer,
    generate_row_of,
    last_covered_day,
    make_expense_template,
)

#: The fifth of ``seed_periods``' ten paychecks, 2026-02-27 to 03-12: the first not ended.
_NOW = date(2026, 3, 1)


@pytest.fixture(name="waiting")
def _waiting(monkeypatch, seed_user, seed_periods):
    """The fourth paycheck's rent and a $100.00 transfer with no day of its own, both waiting.

    Every unpaid item waits one paycheck, so both are in the fifth.

    Returns:
        ``(the rent, the transfer's side on checking, the savings account it pays)``, the first
        two as the loader names them.
    """
    savings = empty_savings(seed_user, "Car fund")
    rent = generate_row_of(
        make_expense_template(db.session, seed_user, companion_visible=True), seed_periods[3],
    )
    transfer = create_transfer(seed_user, seed_user["account"], savings, seed_periods[3])
    db.session.commit()
    unpaid_items_wait_one_paycheck(monkeypatch, seed_user["user"].id)
    return rent.id, (transfer.id, seed_user["account"].id), savings


def _pass(seed_user):
    """Return a new read pass over the owner's data."""
    return BalanceContext.build(seed_user["user"].id, as_of=_NOW)


def _loaded(seed_user, window):
    """Return what the loader finds on checking in *window*, as it names each."""
    scope = PlanScope(
        cash_flow=CashFlowSet.single(seed_user["account"]), ctx=_pass(seed_user), window=window,
        band=PlanBand.BALANCE_CONTRIBUTING, expenses_only=False, money_on=(),
    )
    return [cell_key(item) for item in load_plan_items(scope, ())]


def test_a_screens_paychecks_hold_the_items_that_are_in_them(seed_user, seed_periods, waiting):
    """The grid and the dashboard ask by paycheck: the fifth holds both, and the fourth none."""
    rent, transfer, _savings = waiting

    assert _loaded(seed_user, Paychecks((seed_periods[4].id,))) == [rent, transfer]
    assert _loaded(seed_user, Paychecks((seed_periods[3].id,))) == EMPTY_LIST


def test_a_report_and_a_calendar_hold_the_items_by_their_day(seed_user, seed_periods, waiting):
    """The Spending report and the calendar place each on its day, in the fourth paycheck.

    The transfer has no day of its own, so its planned paycheck's payday is its day.
    """
    rent, transfer, _savings = waiting
    spans = [(each, each.start_date, last_covered_day(each)) for each in seed_periods[3:5]]

    planned, after = (
        (_loaded(seed_user, AttributionSpan(first, last)),
         _loaded(seed_user, DrawnSpan((period.id,), first, last)))
        for period, first, last in spans
    )

    assert planned == ([rent, transfer], [rent, transfer])
    assert after == (EMPTY_LIST, EMPTY_LIST)


def test_a_companions_page_holds_what_is_in_its_paycheck(seed_user, seed_periods, waiting):
    """The rent is on the fifth paycheck's page, and not on the fourth's."""
    rent, _transfer, _savings = waiting

    fourth, fifth = (
        [row.id for row in get_visible_transactions(_pass(seed_user), period.id).transactions]
        for period in seed_periods[3:5]
    )

    assert (fourth, fifth) == (EMPTY_LIST, [rent])


def test_an_account_is_in_use_while_a_bill_waits_on_it(seed_user, seed_periods, waiting):
    """Savings holds one of the rent's bills from an ended paycheck; waiting, it is not over.

    The rent itself is on checking, so only that one bill has it named for savings.
    """
    _rent, _transfer, savings = waiting
    electric = make_expense_template(db.session, seed_user, name="Electric")
    kept_there = generate_row_of(electric, seed_periods[3])
    kept_there.account = savings
    db.session.commit()

    assert bills_using(savings.id, _pass(seed_user), _NOW) == [electric]


def test_an_account_is_linked_in_the_paycheck_its_transfer_was_planned_for(
    seed_user, seed_periods, waiting,
):
    """Retirement asks whether a transfer pays an account: it does in the fourth paycheck."""
    _rent, _transfer, savings = waiting

    fourth, fifth = (
        transfer_linked_account_ids(_pass(seed_user), [savings.id], [period.id])
        for period in seed_periods[3:5]
    )

    assert (fourth, fifth) == (frozenset({savings.id}), frozenset())


@pytest.fixture(name="rent_paid")
def _rent_paid(monkeypatch, seed_user, seed_periods):
    """The fourth paycheck's $1,200.00 rent, paid in it and counted in the fifth."""
    rent = generate_row_of(
        make_expense_template(
            db.session, seed_user, companion_visible=True, amount=Decimal("1200.00"),
        ), seed_periods[3],
    )
    paid(rent, on=seed_periods[3].start_date)
    db.session.commit()
    recorded_money_counts_one_paycheck_on(monkeypatch, seed_user["user"].id)
    return rent


def test_a_paid_bill_is_found_in_the_paycheck_its_money_counts_in(
    seed_user, seed_periods, rent_paid,
):
    """The grid and a companion's page ask the database for the fifth paycheck's, and get it.

    The fourth's page leaves it out, though the database may find it there as well
    (``may_count_in``).
    """
    fourth, fifth = (period.id for period in seed_periods[3:5])
    scope = PlanScope(
        cash_flow=CashFlowSet.single(seed_user["account"]), ctx=_pass(seed_user),
        window=Paychecks((fifth,)), band=PlanBand.EVERY, expenses_only=False,
        money_on=(seed_user["account"].id,),
    )

    assert load_plan_items(scope, ()) == [rent_paid]
    assert get_visible_transactions(_pass(seed_user), fifth).transactions == [rent_paid]
    assert get_visible_transactions(_pass(seed_user), fourth).transactions == EMPTY_LIST


def test_a_days_figure_holds_the_money_wherever_it_counts(seed_user, rent_paid):
    """The calendar draws the rent on its day, with its whole $1,200.00."""
    assert cash_moved_by_item([rent_paid], seed_user["account"], _pass(seed_user)) == {
        rent_paid.id: Decimal("1200.00"),
    }


@pytest.mark.usefixtures("rent_paid")
def test_what_a_paycheck_paid_out_follows_the_money(seed_user, seed_periods):
    """The Savings page's average month adds what the fifth paycheck counts, not the fourth."""
    fourth, fifth = (
        expenses_paid_from(seed_user["account"], [period.id], _pass(seed_user))
        for period in seed_periods[3:5]
    )

    assert (fourth, fifth) == (Decimal("0.00"), Decimal("1200.00"))
