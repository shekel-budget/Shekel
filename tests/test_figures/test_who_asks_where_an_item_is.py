"""Which figures follow the paycheck an item is in, and which the one it was planned for.

A plan is asked three things (step#6533): which paycheck it was planned for, which one it is in
while unpaid (:class:`app.services.unpaid_item.ItemPaychecks`), and which one the money recorded
for it counts in (:meth:`app.services.money_moved.Share.counted_in`).  They are one paycheck on
every row today.  So each case reads figures, moves the second and the third one paycheck on
(:mod:`tests._another_paycheck`), and reads them again: what moved asked where the item or its
money is, and what did not asked what its owner planned.
"""

from collections import Counter, defaultdict
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.services.balance_at import BalanceContext, unpaid
from app.services.installment_calendar import monthly_due_date
from app.services.ledger_lines import worked_out_lines
from app.utils.dates import add_months, display_today
from tests._another_paycheck import everything_is_one_paycheck_on
from tests._cadences import EVERY_PERIOD
from tests._card_charges import groceries_envelope
from tests._cards import add_card_with_its_payoff
from tests._events import bought
from tests._salary_profiles import job_and_its_paycheck, one_time_raise
from tests._test_helpers import (
    create_transfer,
    generate_row_of,
    generate_transfer_of,
    installment_day,
    make_expense_template,
    make_loan_payment_template,
    make_transfer_template,
    one_off_row_of,
)
from tests.figures.families import FAMILIES, read_figures

#: What an item's price, its forecast day and its loan installment are read into: each account's
#: balance on every day, each plan's figures, the loans' payments, the cards' own figures, the
#: bank's lines and what the reconcile list offers.
_PLANNED = ("balance", "plan", "loan", "card", "bank", "outstanding")

#: The loan's own day of the month (:class:`~tests._test_helpers.LoanSpec`).
_LOAN_DAY = 1


def _read(app, words):
    """Return every figure of the families *words*, by name."""
    return read_figures(app, {word: FAMILIES[word] for word in words})


def _paycheck_with_its_own_installment(periods):
    """Return the first of *periods* whose undated loan payment is another month's.

    A payment with no day of its own is due the loan's day on or after its paycheck's start, so
    in this one a wait of one paycheck would make it the next month's.
    """
    return next(
        period for period, after in zip(periods, periods[1:])
        if monthly_due_date(period.start_date, _LOAN_DAY)
        != monthly_due_date(after.start_date, _LOAN_DAY)
    )


def _add_a_card_paid_from_two_places(seed_user, periods):
    """Add a card whose worked-out payment decides what its planned paycheck lets it count.

    From today's paycheck on, every paycheck holds a $30.00 bill on it and $10.00 paid into it,
    both on the payday, beside the payment of what is left.  That payment counts on the $10.00
    of its own paycheck and never on the next one's, in a saved paycheck and in a forecast's.
    And $12.00 was bought on it today from an envelope in checking, which the card has yet to
    show, so the card counts it on that day.
    """
    card = add_card_with_its_payoff(
        seed_user, "Store card", added_on=periods[0].start_date,
    )
    bill = make_expense_template(
        db.session, seed_user, amount="30.00", name="Water", account=card,
    )
    paid_in = make_transfer_template(db.session, seed_user, card, amount="10.00")
    for period in periods:
        generate_row_of(bill, period)
        generate_transfer_of(paid_in, period)
    bought(
        groceries_envelope(seed_user, periods[0], "100.00"), Decimal("12.00"), display_today(),
        account=card,
    )


def _add_payments_into_the_loan(seed_user, periods, loan):
    """Pay *loan* every paycheck but the last, which has no row yet, and $50.00 with no day."""
    payment = make_loan_payment_template(db.session, seed_user, loan, cadence=EVERY_PERIOD)
    for period in periods[:-1]:
        generate_transfer_of(payment, period)
    create_transfer(
        seed_user, seed_user["account"], loan, _paycheck_with_its_own_installment(periods),
        Decimal("50.00"),
        due_date=installment_day(loan, _paycheck_with_its_own_installment(periods)),
    )


def _add_a_salary_raised_past_the_saved_paychecks(seed_user, periods):
    """Add a job paid every paycheck, with a raise two months past the last saved one."""
    raised_in = add_months(periods[-1].start_date, 2)
    profile, paycheck = job_and_its_paycheck(seed_user)
    one_time_raise(
        profile, effective_month=raised_in.month, effective_year=raised_in.year,
    )
    for period in periods:
        generate_row_of(paycheck, period)


@pytest.fixture(name="owner")
def _owner(seed_user, seed_periods_today, world, records):
    """The small owner with an unpaid item wherever its planned paycheck decides a figure; its id.

    Beside the rent, the transfer and the open envelope of ``world`` and ``records``, from today's
    paycheck on: a card, payments into the loan and a salary, each of the three above.  And a
    $15.00 bill due the day a balance was typed for its account, the third payday, which its
    reconcile list offers.
    """
    typed_on = seed_periods_today[2]
    one_off_row_of(
        typed_on, name="Phone", amount="15.00", due_date=typed_on.start_date,
        user_id=world.user_id, scenario_id=seed_user["scenario"].id, account_id=records.bills,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"]["Groceries"].id,
    )
    to_come = seed_periods_today[4:]
    _add_a_card_paid_from_two_places(seed_user, to_come)
    _add_payments_into_the_loan(
        seed_user, to_come, db.session.get(Account, world.loan),
    )
    _add_a_salary_raised_past_the_saved_paychecks(seed_user, to_come)
    db.session.commit()
    return world.user_id


def test_no_balance_price_or_day_follows(app, monkeypatch, owner):
    """What waits, or whose money counts elsewhere, keeps its price, day and installment."""
    before = _read(app, _PLANNED)

    everything_is_one_paycheck_on(monkeypatch, owner)

    assert all(
        item.paychecks.planned_for.start_date < item.paychecks.now_in.start_date
        for item in unpaid(BalanceContext.build(owner)).items
    )
    assert _read(app, _PLANNED) == before


def _totals(app, total):
    """Return each account's grid column of *total*, paycheck by paycheck, oldest first."""
    columns = defaultdict(list)
    for name, amount in sorted(_read(app, ("paycheck",)).items()):
        word, *rest = name.split("/")
        if word == "paycheck" and rest[-1] == total:
            columns[rest[0]].append(amount)
    return columns


@pytest.mark.parametrize("total", ["income", "expense"])
def test_each_paychecks_total_follows(app, monkeypatch, owner, total):
    """Everything counts one paycheck on, so every column reads what the one before it did."""
    before = _totals(app, total)

    everything_is_one_paycheck_on(monkeypatch, owner)

    assert _totals(app, total) == {
        account: ["0.00", *amounts[:-1]] for account, amounts in before.items()
    }
    assert sum(amount != "0.00" for amounts in before.values() for amount in amounts) > 5


def _lines(owner):
    """Return how many ledger lines there are of each account, day, amount and paycheck."""
    return Counter(
        (line.key, line.entry_date, line.amount, line.budgeted_period_id)
        for line in worked_out_lines(BalanceContext.build(owner))
    )


def test_each_ledger_line_follows(monkeypatch, owner, seed_periods_today):
    """Each line of money recorded, a loan payment's split among them, and of a card's unpaid bill.

    One in the last saved paycheck moves past it, where there is no paycheck to name, and an
    opening or a correction names none before or after.
    """
    ids = [period.id for period in seed_periods_today]
    after = dict(zip([None, *ids], [None, *ids[1:], None]))
    before = _lines(owner)

    everything_is_one_paycheck_on(monkeypatch, owner)

    assert _lines(owner) == Counter({
        (key, day, amount, after[period_id]): held
        for (key, day, amount, period_id), held in before.items()
    })
