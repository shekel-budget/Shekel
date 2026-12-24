"""A loan's payments that have happened: the money that arrived, and the months closed at nothing.

:func:`app.services.loan_loaders.settled_payments` asks the one reader of money that moved for
the first (step#6231) and the plan for the second, and puts both in one order before the walk
reads either.  Every case is read on the ``$100,000.00`` loan at 6% from 2026-02-01, due on the
1st (``_helpers``), a month of whose interest is half a percent of what is owed.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.services import loan_loaders
from app.services.loan_ledger import walk_loan_ledger
from app.services.money_moved import moved_on
from app.utils.money import ZERO
from tests._events import paid, transferred
from tests._test_helpers import create_savings_account, create_transfer, one_off_row_of

from ._helpers import _CLOSED_ON, _DUE, _PERIOD, _loan

#: The three installments the closes below are laid over, and the ``seed_periods`` index each
#: falls in (paydays are every 14 days from 2026-01-02).  The suite's clock stands on
#: 2026-03-20, so March's is past and the other two are ahead.
_MONTHS = ((date(2026, 3, 1), 4), (date(2026, 4, 1), 6), (date(2026, 5, 1), 8))


def _planned(seed_user, loan, period, amount, due_date=_DUE):
    """A transfer of *amount* from checking into *loan*, still open."""
    return create_transfer(
        seed_user, seed_user["account"], loan, period,
        amount=Decimal(amount), due_date=due_date,
    )


def _splits(loan, seed_user):
    """``(cash, interest, principal, owed after)`` of each payment, in the order walked."""
    walk = walk_loan_ledger(loan.id, seed_user["scenario"].id)
    return [
        (outcome.cash, outcome.interest, outcome.principal, outcome.split.balance_after)
        for outcome in walk.settled_splits
    ]


def _payments(account, scenario_id):
    """``(amount, day it arrived)`` of each of *account*'s payments that have happened."""
    return [
        (payment.amount, payment.arrived_on and payment.arrived_on.civil)
        for payment in loan_loaders.settled_payments(account.id, scenario_id)
    ]


def _moved(account, scenario_id):
    """What each thing the bank took moved *account* by, in the bank's order."""
    return [share.amount for share in moved_on(account.id, scenario_id)]


def _figures(*rows):
    """The rows of a worked example as money."""
    return [tuple(Decimal(figure) for figure in row) for row in rows]


class TestAMonthClosedAtNothing:
    """A $0.00 close pays none of its month's interest, wherever it falls among the payments."""

    @pytest.mark.parametrize(("closed", "expected"), [
        # March: nothing against 500.00, so 100,500.00 is owed.  April: 502.50 of interest.
        # May: 0.5% of 100,002.50 is 500.0125.
        pytest.param(0, _figures(
            ("0.00", "500.00", "-500.00", "100500.00"),
            ("1000.00", "502.50", "497.50", "100002.50"),
            ("1000.00", "500.01", "499.99", "99502.51"),
        ), id="the first record"),
        # April: nothing against 0.5% of 99,500.00.  May: 0.5% of 99,997.50 is 499.9875.
        pytest.param(1, _figures(
            ("1000.00", "500.00", "500.00", "99500.00"),
            ("0.00", "497.50", "-497.50", "99997.50"),
            ("1000.00", "499.99", "500.01", "99497.49"),
        ), id="between two payments"),
        # May: nothing against 0.5% of 98,997.50, which is 494.9875.
        pytest.param(2, _figures(
            ("1000.00", "500.00", "500.00", "99500.00"),
            ("1000.00", "497.50", "502.50", "98997.50"),
            ("0.00", "494.99", "-494.99", "99492.49"),
        ), id="the last record"),
    ])
    def test_where_it_falls(self, app, seed_user, seed_periods, closed, expected):
        """Three months, $1,000.00 paid towards two of them and nothing towards the third.

        March's close is of a month already due.  April's and May's are of months ahead, paid
        and closed today, and the walk books each on its own month all the same.
        """
        del app
        loan = _loan(seed_user)
        for month, (due, period) in enumerate(_MONTHS):
            transferred(
                _planned(seed_user, loan, seed_periods[period], "1000.00", due),
                amount=ZERO if month == closed else None,
            )
        db.session.commit()

        assert _splits(loan, seed_user) == expected


class TestTwoPaymentsDueOnOneDay:
    """The earlier paycheck's is walked first, then the one recorded first, whatever the bank did."""

    def test_in_two_paychecks(self, app, seed_user, seed_periods):
        """$600.00 recorded first, in the later paycheck: the earlier one's $400.00 goes first.

        It leaves $100.00 of the month's $500.00 owing, so $100,100.00, and the $600.00 is all
        principal.  By the order recorded, $600.00 would split $500.00 and $100.00.
        """
        del app
        loan = _loan(seed_user)
        for period, amount in ((_PERIOD + 1, "600.00"), (_PERIOD, "400.00")):
            transferred(_planned(seed_user, loan, seed_periods[period], amount), on=_CLOSED_ON)
        db.session.commit()

        assert _splits(loan, seed_user) == _figures(
            ("400.00", "500.00", "-100.00", "100100.00"),
            ("600.00", "0.00", "600.00", "99500.00"),
        )

    def test_both_paid(self, app, seed_user, seed_periods):
        """$600.00 then $400.00, both due 03-01: the first pays the month's $500.00.

        The second is paid first, and the bank took it four days sooner, so neither the
        order recorded nor the bank's is the one walked.
        """
        del app
        loan = _loan(seed_user)
        first = _planned(seed_user, loan, seed_periods[_PERIOD], "600.00")
        second = _planned(seed_user, loan, seed_periods[_PERIOD], "400.00")
        transferred(second, on=_DUE)
        transferred(first, on=_CLOSED_ON)
        db.session.commit()

        assert _splits(loan, seed_user) == _figures(
            ("600.00", "500.00", "100.00", "99900.00"),
            ("400.00", "0.00", "400.00", "99500.00"),
        )

    def test_the_first_closed_at_nothing(self, app, seed_user, seed_periods):
        """The close is walked first, so it leaves the $500.00 owing and the payment pays principal.

        The other way round the payment would split $500.00 and $500.00 and the close nothing.
        """
        del app
        loan = _loan(seed_user)
        closed = _planned(seed_user, loan, seed_periods[_PERIOD], "600.00")
        transferred(_planned(seed_user, loan, seed_periods[_PERIOD], "1000.00"), on=_DUE)
        transferred(closed, amount=ZERO)
        db.session.commit()

        assert _splits(loan, seed_user) == _figures(
            ("0.00", "500.00", "-500.00", "100500.00"),
            ("1000.00", "0.00", "1000.00", "99500.00"),
        )


class TestWhatIsAPayment:
    """Money that arrived by transfer, and nothing else the bank took through the loan."""

    def test_a_bill_on_the_loan(self, app, seed_user, seed_periods):
        """$1,000.00 in and a $45.00 late fee: one payment, of $1,000.00.

        Both moved money on the loan, so the list every account's balance is built on holds
        both.
        """
        del app
        loan, scenario_id = _loan(seed_user), seed_user["scenario"].id
        transferred(_planned(seed_user, loan, seed_periods[_PERIOD], "1000.00"), on=_DUE)
        paid(one_off_row_of(
            seed_periods[_PERIOD], name="Late fee", amount=Decimal("45.00"),
            user_id=seed_user["user"].id, account_id=loan.id, scenario_id=scenario_id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        ), on=_CLOSED_ON)
        db.session.commit()

        assert _moved(loan, scenario_id) == [Decimal("1000.00"), Decimal("-45.00")]
        assert _payments(loan, scenario_id) == [(Decimal("1000.00"), _DUE)]

    def test_money_sent_back_out(self, app, seed_user, seed_periods):
        """$250.00 put into savings and $100.00 taken back out: one contribution, of $250.00.

        Read on savings, whose contributions are this same list: the app refuses a transfer out
        of a loan.
        """
        del app
        checking, scenario_id = seed_user["account"], seed_user["scenario"].id
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        for source, target, amount, day in (
            (checking, savings, "250.00", _DUE), (savings, checking, "100.00", _CLOSED_ON),
        ):
            transferred(create_transfer(
                seed_user, source, target, seed_periods[_PERIOD], amount=Decimal(amount),
            ), on=day)
        db.session.commit()

        assert _moved(savings, scenario_id) == [Decimal("250.00"), Decimal("-100.00")]
        assert _payments(savings, scenario_id) == [(Decimal("250.00"), _DUE)]

    @pytest.mark.parametrize("amount", ["1000.00", "0.00"], ids=["paid", "closed at nothing"])
    def test_another_scenarios(self, app, seed_user, seed_periods, amount):
        """A payment made in one scenario is that scenario's alone, money or a close at nothing."""
        del app
        loan, scenario_id = _loan(seed_user), seed_user["scenario"].id
        what_if = Scenario(user_id=seed_user["user"].id, name="What-If", is_baseline=False)
        db.session.add(what_if)
        db.session.flush()
        transferred(
            _planned(seed_user, loan, seed_periods[_PERIOD], "1000.00"), amount=Decimal(amount),
        )
        db.session.commit()

        assert [paid_in for paid_in, _ in _payments(loan, scenario_id)] == [Decimal(amount)]
        assert _payments(loan, what_if.id) == []

    def test_it_is_asked_of_the_money_and_not_of_the_plan(self, app, seed_user, seed_periods):
        """Money that moved under a transfer still open reaches the loan as it reaches checking.

        Laid by hand and never committed: no door makes it, and the database refuses it at the
        commit.  The loan asked the transfer's status until step#6231, so it answered nothing
        here while checking was $1,000.00 lower.
        """
        del app
        loan, scenario_id = _loan(seed_user), seed_user["scenario"].id
        transfer = _planned(seed_user, loan, seed_periods[_PERIOD], "1000.00")
        transferred(transfer, on=_CLOSED_ON)
        db.session.commit()
        transfer.status_id = ref_cache.status_id(StatusEnum.PROJECTED)
        db.session.flush()

        left, arrived = _moved(seed_user["account"], scenario_id), _payments(loan, scenario_id)
        db.session.rollback()

        assert left == [Decimal("-1000.00")]
        assert arrived == [(Decimal("1000.00"), _CLOSED_ON)]
