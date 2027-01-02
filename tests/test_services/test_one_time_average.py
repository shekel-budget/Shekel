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
from tests._statement_rows import an_import
from tests._test_helpers import (
    capture_sql_statements,
    generate_row_of,
    made_to_repeat,
    one_off_row_of,
)
from tests._unplanned import bought_once, set_aside
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY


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
        bought_once(seed_user, seed_periods_today[1], "Tire", "90.00", "-10.00")
        bought_once(seed_user, seed_periods_today[0], "Dishwasher part", "200.00")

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
        bought_once(seed_user, seed_periods_today[2], "Fine", "10.10")

        assert _average(seed_user).figure == Decimal("2.53")

    def test_is_nothing_where_nothing_was_bought_once(self, seed_user, seed_periods_today):
        """Four finished paychecks with none: $0.00 a paycheck, which is an answer."""
        average = _average(seed_user)

        assert average.figure == Decimal("0.00")
        assert average.expenses == EMPTY_TUPLE
        assert len(average.paychecks) == len(seed_periods_today[:4])

    def test_there_is_none_before_a_paycheck_has_finished(self, seed_user, seed_periods_today):
        """On the first paycheck's last day there is no figure to show yet."""
        bought_once(seed_user, seed_periods_today[0], "Tire", "90.00")

        average = _average(
            seed_user, as_of=seed_periods_today[1].start_date - timedelta(days=1),
        )

        assert average.figure is None
        assert average.expenses == EMPTY_TUPLE


def test_a_longer_list_costs_no_more_reads(seed_user, seed_periods_today):
    """Twelve lines, and what the list shows of each, are read in as many statements as three.

    Eight expenses and what was bought straight from the money set aside in four paychecks.
    """
    account_id = seed_user["account"].id
    periods = [period.id for period in seed_periods_today[:5]]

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

    _item, rows = set_aside(seed_user, *seed_periods_today[:4])
    for row in rows:
        spend_on_payday(row, "10.00")
    unplanned_ids = [row.id for row in rows]
    for at in range(8):
        bought_once(seed_user, seed_periods_today[at % 4], f"Item {at}", "10.00")
    listed, statements = reads()
    assert listed == 12
    db.session.query(Transaction).filter(
        Transaction.pay_period_id.in_(periods[1:]),
        Transaction.one_time_answer_id.isnot(None),
    ).update({"one_time_answer_id": None})
    db.session.query(Transaction).filter(Transaction.id.in_(unplanned_ids[1:])).update(
        {"pay_period_id": periods[-1]},
    )
    db.session.commit()

    assert reads() == (3, statements)


class TestWhatItHolds:
    """Which expenses are among them, each beside a $40.00 one that always is."""

    @pytest.fixture(autouse=True)
    def _a_fine(self, seed_user, seed_periods_today):
        """$40.00 in paycheck 0: alone, 40.00 / 4 = 10.00."""
        bought_once(seed_user, seed_periods_today[0], "Fine", "40.00")

    def test_one_on_top_of_the_money_set_aside(self, seed_user, seed_periods_today):
        """It was spent as well: (40.00 + 100.00) / 4 = 35.00."""
        bought_once(
            seed_user, seed_periods_today[3], "Trip", "100.00",
            answer=OneTimeAnswerEnum.ON_TOP,
        )

        assert _average(seed_user).figure == Decimal("35.00")

    def test_one_left_out_is_listed_and_not_counted(self, seed_user, seed_periods_today):
        """A $4,000.00 roof insurance paid back is first in the list, and the figure is 10.00."""
        bought_once(
            seed_user, seed_periods_today[3], "Roof", "4000.00",
            answer=OneTimeAnswerEnum.LEFT_OUT,
        )

        average = _average(seed_user)

        assert average.figure == Decimal("10.00")
        assert [
            (expense.row.name, expense.is_counted) for expense in average.expenses
        ] == [("Roof", False), ("Fine", True)]
        assert average.left_out == 1
        assert [total for _, total in average.by_paycheck] == [
            Decimal("40.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"),
        ]

    def test_one_filed_on_a_card(self, seed_user, seed_periods_today):
        """Checking pays the card for it later: (40.00 + 60.00) / 4 = 25.00."""
        bought_once(
            seed_user, seed_periods_today[2], "Book", "60.00", account=add_card(seed_user),
        )

        assert _average(seed_user).figure == Decimal("25.00")

    def test_not_one_filed_on_savings(self, seed_user, seed_periods_today):
        """What Savings bought was never checking's to hold."""
        bought_once(
            seed_user, seed_periods_today[2], "Mower", "60.00", account=add_savings(seed_user),
        )

        assert _average(seed_user).figure == Decimal("10.00")

    def test_not_one_in_a_paycheck_still_running(self, seed_user, seed_periods_today):
        """More may be bought before it ends."""
        bought_once(seed_user, seed_periods_today[4], "Lamp", "60.00")

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_not_one_nothing_was_recorded_on(self, seed_user, seed_periods_today):
        """An envelope of $50.00 nobody bought anything under came to nothing."""
        bought_once(seed_user, seed_periods_today[2], "Paint")

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_not_what_repeats(self, seed_user, seed_periods_today):
        """Groceries has money set aside for it already."""
        spend_on_payday(
            generate_row_of(envelope_item(seed_user), seed_periods_today[2]), "60.00",
        )

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_not_one_made_to_repeat_since(self, seed_user, seed_periods_today):
        """A gym visit that is now the schedule's own is in the plan from then on."""
        gym = bought_once(seed_user, seed_periods_today[2], "Gym", "60.00")
        made_to_repeat(gym.template, EVERY_PERIOD)

        assert _listed(_average(seed_user)) == [("Fine", Decimal("40.00"))]

    def test_one_its_items_schedule_does_not_name(self, seed_user, seed_periods_today):
        """A gym visit the day before the schedule begins was bought once, and still is."""
        gym = bought_once(seed_user, seed_periods_today[2], "Gym", "60.00")
        made_to_repeat(
            gym.template, MONTHLY, starts_on=gym.due_date + timedelta(days=1),
        )

        assert _listed(_average(seed_user)) == [
            ("Gym", Decimal("60.00")), ("Fine", Decimal("40.00")),
        ]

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
        assert [
            (paycheck.period_id, total) for paycheck, total in average.by_paycheck
        ] == [
            (seed_periods_today[0].id, Decimal("40.00")),
            (seed_periods_today[1].id, Decimal("0.00")),
            (seed_periods_today[2].id, Decimal("0.00")),
            (seed_periods_today[3].id, Decimal("60.00")),
        ]


class TestWhatWasBoughtStraightFromIt:
    """A purchase put in the money set aside itself was nobody's plan either."""

    def test_each_paychecks_is_a_line_of_its_own(self, seed_user, seed_periods_today):
        """$60.00 less $10.00 back in one paycheck and $90.00 in another, a $20.00 fine beside.

        (50.00 + 90.00 + 20.00) / 4 = 40.00.  Only the fine says it may be left out.
        """
        _item, (first, _quiet, third) = set_aside(seed_user, *seed_periods_today[1:4])
        spend_on_payday(first, "60.00")
        spend_on_payday(first, "-10.00")
        spend_on_payday(third, "90.00")
        fine = bought_once(seed_user, seed_periods_today[0], "Fine", "20.00")

        average = _average(seed_user)

        assert average.figure == Decimal("40.00")
        assert [
            (line.row, line.spent, line.last_on, line.can_be_left_out)
            for line in average.expenses
        ] == [
            (third, Decimal("90.00"), seed_periods_today[3].start_date, False),
            (first, Decimal("50.00"), seed_periods_today[1].start_date, False),
            (fine, Decimal("20.00"), seed_periods_today[0].start_date, True),
        ]

    def test_not_what_came_out_of_it_a_second_time(self, seed_user, seed_periods_today):
        """An $80.00 order comes out of it and is counted once: 80.00 / 4 = 20.00."""
        set_aside(seed_user, seed_periods_today[1])
        bought_once(seed_user, seed_periods_today[1], "Order", "80.00")

        average = _average(seed_user)

        assert average.figure == Decimal("20.00")
        assert _listed(average) == [("Order", Decimal("80.00"))]

    def test_not_in_the_paycheck_still_running(self, seed_user, seed_periods_today):
        """More may be bought in it before it ends."""
        _item, (running,) = set_aside(seed_user, seed_periods_today[4])
        spend_on_payday(running, "60.00")

        average = _average(seed_user)

        assert (average.figure, average.expenses) == (Decimal("0.00"), EMPTY_TUPLE)

    def test_not_what_is_set_aside_on_another_account(self, seed_user, seed_periods_today):
        """Asked of another account's money, checking's is none of it."""
        _item, (row,) = set_aside(seed_user, seed_periods_today[3])
        spend_on_payday(row, "60.00")
        other = an_account_opened_on(seed_user, seed_periods_today[0].start_date)

        average = _average(seed_user, account=other)

        assert (average.figure, average.expenses) == (Decimal("0.00"), EMPTY_TUPLE)

    def test_from_one_archived_since_and_the_one_set_up_after(
        self, seed_user, seed_periods_today,
    ):
        """$60.00 in the old one and $20.00 in the new: 80.00 / 4 = 20.00."""
        old, (first,) = set_aside(seed_user, seed_periods_today[1], name="Surprises")
        spend_on_payday(first, "60.00")
        old.archive(seed_periods_today[2].start_date)
        db.session.commit()
        _item, (second,) = set_aside(seed_user, seed_periods_today[2])
        spend_on_payday(second, "20.00")

        average = _average(seed_user)

        assert average.figure == Decimal("20.00")
        assert _listed(average) == [
            ("Surprises", Decimal("60.00")), ("Unplanned", Decimal("20.00")),
        ]


def test_a_hidden_expense_is_not_among_them(seed_user, seed_periods_today):
    """Of two unpaid ones in a paycheck, the read answers the one still shown."""
    shown = bought_once(seed_user, seed_periods_today[4], "Paint")
    hidden = bought_once(seed_user, seed_periods_today[4], "Brush")
    hidden.is_deleted = True
    db.session.commit()

    assert one_time_expenses_of(
        [seed_periods_today[4].id], seed_user["account"], seed_user["scenario"].id,
    ) == [shown]


class TestWhichPaychecks:
    """Finished ones, all of each in the last year and in the account's books."""

    def test_none_that_began_before_the_last_year(self, seed_user, seed_periods_today):
        """Read a year after paycheck 3 began, it and the six after it count: 70.00 / 7 = 10.00."""
        bought_once(seed_user, seed_periods_today[2], "Last year's", "500.00")
        bought_once(seed_user, seed_periods_today[3], "This year's", "70.00")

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
        bought_once(seed_user, seed_periods_today[3], "Tire", "60.00", account=opened)

        average = _average(seed_user, account=opened)

        assert average.figure == Decimal("60.00")
        assert [paycheck.period_id for paycheck in average.paychecks] == [
            seed_periods_today[3].id,
        ]

    def test_none_the_banks_files_have_yet_to_show(self, seed_user, seed_periods_today):
        """Files reach 4 days past paycheck 3, so it waits: 60.00 / 3 = 20.00, then 90.00 / 4.

        A purchase can post 5 days after it was made (ruling#7922).
        """
        bought_once(seed_user, seed_periods_today[0], "Tire", "60.00")
        bought_once(seed_user, seed_periods_today[3], "Fine", "30.00")
        ended_on = seed_periods_today[4].start_date - timedelta(days=1)
        file = an_import(seed_user, declared=(
            seed_periods_today[0].start_date, ended_on + timedelta(days=4),
        ))
        db.session.commit()

        waiting = _average(seed_user)
        assert (waiting.figure, len(waiting.paychecks)) == (Decimal("20.00"), 3)
        assert _listed(waiting) == [("Tire", Decimal("60.00"))]

        file.declared_end = ended_on + timedelta(days=5)
        db.session.commit()

        assert _average(seed_user).figure == Decimal("22.50")
