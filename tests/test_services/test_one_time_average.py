"""What an owner's one-time expenses really come to in a paycheck (step#6129, ruling#7565).

``seed_periods_today`` puts today in paycheck 4 of 10, so 0 to 3 have finished and the average
is over four paychecks: each case's figure is what it recorded, divided by four, unless it
says otherwise.  Checking's books open long before the first of them.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import OneTimeAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.one_time_answer import OneTimeTerms, state_terms
from app.services.one_time_average import one_time_average
from app.services.one_time_expenses import one_time_expenses_of
from app.utils.dates import add_months
from tests._cards import add_card, add_savings
from tests._carried_envelopes import envelope_item, press_carry_forward, spend_on_payday
from tests._dated_books import an_account_opened_on
from tests._empty import EMPTY_TUPLE
from tests._events import paid
from tests._test_helpers import (
    capture_sql_statements,
    generate_row_of,
    make_every_period_rule,
    one_off_row_of,
)


def _once(seed_user, period, name, *amounts, **said):
    """A one-time expense in *period*, each of *amounts* recorded on its first day, committed.

    *said* is what else it says: the ``account`` it is filed on, checking by default, and its
    ``answer``, "comes out of Unplanned" by default.
    """
    row = one_off_row_of(
        period, name=name, amount="50.00", is_envelope=True,
        user_id=seed_user["user"].id,
        account_id=said.get("account", seed_user["account"]).id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"]["Groceries"].id,
    )
    state_terms(row, OneTimeTerms(said.get("answer", OneTimeAnswerEnum.COMES_OUT)))
    db.session.commit()
    for amount in amounts:
        spend_on_payday(row, amount)
    return row


def _average(seed_user, *, account=None, as_of=None):
    """The average, read afresh."""
    db.session.expire_all()
    return one_time_average(
        seed_user["account"] if account is None else account,
        BalanceContext.build(seed_user["user"].id, as_of=as_of),
    )


def _listed(average):
    """``[(name, spent)]``, in the order the list shows."""
    return [(expense.row.name, expense.spent) for expense in average.expenses]


class TestTheFigure:
    """What was recorded, divided by the finished paychecks, the quiet ones counted."""

    def test_is_what_was_recorded_over_every_finished_paycheck(
        self, seed_user, seed_periods_today,
    ):
        """$200.00 in one, $90.00 less a $10.00 refund in another, nothing in two.

        (200.00 + 80.00) / 4 = 70.00.
        """
        _once(seed_user, seed_periods_today[1], "Tire", "90.00", "-10.00")
        _once(seed_user, seed_periods_today[0], "Dishwasher part", "200.00")

        average = _average(seed_user)

        assert average.figure == Decimal("70.00")
        assert [paycheck.period_id for paycheck in average.paychecks] == [
            period.id for period in seed_periods_today[:4]
        ]
        assert _listed(average) == [
            ("Dishwasher part", Decimal("200.00")), ("Tire", Decimal("80.00")),
        ]

    def test_is_to_the_cent_with_half_a_cent_rounded_up(self, seed_user, seed_periods_today):
        """10.10 / 4 = 2.525, which is $2.53."""
        _once(seed_user, seed_periods_today[2], "Fine", "10.10")

        assert _average(seed_user).figure == Decimal("2.53")

    def test_is_nothing_where_nothing_was_bought_once(self, seed_user, seed_periods_today):
        """Four finished paychecks with none: $0.00 a paycheck, which is an answer."""
        average = _average(seed_user)

        assert average.figure == Decimal("0.00")
        assert average.expenses == EMPTY_TUPLE
        assert len(average.paychecks) == len(seed_periods_today[:4])

    def test_there_is_none_before_a_paycheck_has_finished(self, seed_user, seed_periods_today):
        """On the first paycheck's last day there is no figure to show yet."""
        _once(seed_user, seed_periods_today[0], "Tire", "90.00")

        average = _average(
            seed_user, as_of=seed_periods_today[1].start_date - timedelta(days=1),
        )

        assert average.figure is None
        assert average.expenses == EMPTY_TUPLE


def test_a_longer_list_costs_no_more_reads(seed_user, seed_periods_today):
    """Eight expenses, and what the list shows of each, are read in as many statements as two."""
    account_id = seed_user["account"].id
    periods = [period.id for period in seed_periods_today[:4]]

    def reads():
        """``(expenses listed, statements run)``, from a session holding nothing."""
        db.session.expunge_all()
        account = db.session.get(Account, account_id)
        ctx = BalanceContext.build(account.user_id)
        shown, statements = capture_sql_statements(lambda: [
            (expense.row.name, expense.is_counted, expense.row.category.item_name)
            for expense in one_time_average(account, ctx).expenses
        ])
        return len(shown), len(statements)

    for at in range(8):
        _once(seed_user, seed_periods_today[at % 4], f"Item {at}", "10.00")
    listed, statements = reads()
    assert listed == 8
    db.session.query(Transaction).filter(
        Transaction.pay_period_id.in_(periods[1:]),
    ).update({"one_time_answer_id": None})
    db.session.commit()

    assert reads() == (2, statements)


class TestWhatItHolds:
    """Which expenses are among them, each beside a $40.00 one that always is."""

    @pytest.fixture(autouse=True)
    def _a_fine(self, seed_user, seed_periods_today):
        """$40.00 in paycheck 0: alone, 40.00 / 4 = 10.00."""
        _once(seed_user, seed_periods_today[0], "Fine", "40.00")

    def test_one_on_top_of_the_money_set_aside(self, seed_user, seed_periods_today):
        """It was spent as well: (40.00 + 100.00) / 4 = 35.00."""
        _once(
            seed_user, seed_periods_today[3], "Trip", "100.00",
            answer=OneTimeAnswerEnum.ON_TOP,
        )

        assert _average(seed_user).figure == Decimal("35.00")

    def test_one_left_out_is_listed_and_not_counted(self, seed_user, seed_periods_today):
        """A $4,000.00 roof insurance paid back is first in the list, and the figure is 10.00."""
        _once(
            seed_user, seed_periods_today[3], "Roof", "4000.00",
            answer=OneTimeAnswerEnum.LEFT_OUT,
        )

        average = _average(seed_user)

        assert average.figure == Decimal("10.00")
        assert [
            (expense.row.name, expense.is_counted) for expense in average.expenses
        ] == [("Roof", False), ("Fine", True)]

    def test_one_filed_on_a_card(self, seed_user, seed_periods_today):
        """Checking pays the card for it later: (40.00 + 60.00) / 4 = 25.00."""
        _once(
            seed_user, seed_periods_today[2], "Book", "60.00", account=add_card(seed_user),
        )

        assert _average(seed_user).figure == Decimal("25.00")

    def test_not_one_filed_on_savings(self, seed_user, seed_periods_today):
        """What Savings bought was never checking's to hold."""
        _once(
            seed_user, seed_periods_today[2], "Mower", "60.00", account=add_savings(seed_user),
        )

        assert _average(seed_user).figure == Decimal("10.00")

    def test_not_one_in_a_paycheck_still_running(self, seed_user, seed_periods_today):
        """More may be bought before it ends."""
        _once(seed_user, seed_periods_today[4], "Lamp", "60.00")

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_not_one_nothing_was_recorded_on(self, seed_user, seed_periods_today):
        """An envelope of $50.00 nobody bought anything under came to nothing."""
        _once(seed_user, seed_periods_today[2], "Paint")

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_not_what_repeats(self, seed_user, seed_periods_today):
        """Groceries has money set aside for it already."""
        spend_on_payday(
            generate_row_of(envelope_item(seed_user), seed_periods_today[2]), "60.00",
        )

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_not_one_made_to_repeat_since(self, seed_user, seed_periods_today):
        """A gym visit given a schedule is in the plan from then on."""
        gym = _once(seed_user, seed_periods_today[2], "Gym", "60.00")
        make_every_period_rule(gym.template)
        db.session.commit()

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_not_money_that_came_in(self, seed_user, seed_periods_today):
        """A $60.00 deposit is no expense, and says nothing of the money set aside."""
        deposit = one_off_row_of(
            seed_periods_today[2], name="Sold the bike", amount="60.00",
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        )
        db.session.commit()
        paid(deposit)
        db.session.commit()

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_one_carried_out_of_the_paycheck_it_comes_out_of(
        self, seed_user, seed_periods_today,
    ):
        """A repair unpaid when paycheck 3 ended, paid today at $60.00, is paycheck 3's.

        (40.00 + 60.00) / 4 = 25.00.
        """
        repair = one_off_row_of(
            seed_periods_today[3], name="Repair", amount="60.00",
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        )
        state_terms(repair, OneTimeTerms(OneTimeAnswerEnum.COMES_OUT))
        db.session.commit()
        press_carry_forward(seed_user, *seed_periods_today[3:5])
        assert repair.pay_period_id == seed_periods_today[4].id
        paid(repair)
        db.session.commit()

        average = _average(seed_user)

        assert average.figure == Decimal("25.00")
        assert _listed(average) == [
            ("Repair", Decimal("60.00")), ("Fine", Decimal("40.00")),
        ]


def test_a_hidden_expense_is_not_among_them(seed_user, seed_periods_today):
    """Of two unpaid ones in a paycheck, the read answers the one still shown."""
    shown = _once(seed_user, seed_periods_today[4], "Paint")
    hidden = _once(seed_user, seed_periods_today[4], "Brush")
    hidden.is_deleted = True
    db.session.commit()

    assert one_time_expenses_of(
        [seed_periods_today[4].id], seed_user["account"], seed_user["scenario"].id,
    ) == [shown]


class TestWhichPaychecks:
    """Finished ones, all of each in the last year and in the account's books."""

    def test_none_that_began_before_the_last_year(self, seed_user, seed_periods_today):
        """Read a year after paycheck 3 began, it and the six after it count: 70.00 / 7 = 10.00."""
        _once(seed_user, seed_periods_today[2], "Last year's", "500.00")
        _once(seed_user, seed_periods_today[3], "This year's", "70.00")

        average = _average(
            seed_user, as_of=add_months(seed_periods_today[3].start_date, 12),
        )

        assert average.figure == Decimal("10.00")
        assert [paycheck.period_id for paycheck in average.paychecks] == [
            period.id for period in seed_periods_today[3:]
        ]

    def test_none_the_books_do_not_hold_whole(self, seed_user, seed_periods_today):
        """Books opened on paycheck 2's first day hold only paycheck 3: 60.00 / 1 = 60.00."""
        opened = an_account_opened_on(seed_user, seed_periods_today[2].start_date)
        _once(seed_user, seed_periods_today[3], "Tire", "60.00", account=opened)

        average = _average(seed_user, account=opened)

        assert average.figure == Decimal("60.00")
        assert [paycheck.period_id for paycheck in average.paychecks] == [
            seed_periods_today[3].id,
        ]
