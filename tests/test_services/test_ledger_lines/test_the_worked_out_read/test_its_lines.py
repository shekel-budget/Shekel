"""The worked-out read's lines are the rules' own, written out by hand: a bill, an account's
opening and true-up, an archived account, and a loan's anchors and payment split.
"""

from datetime import timedelta
from decimal import Decimal

from app.enums import LedgerAccountClassEnum, LedgerAccountKindEnum
from app.extensions import db as _db
from app.models.account import AccountAnchorHistory
from app.services.cash_ledger import account_opening_fact
from app.services.ledger_lines import (
    LedgerLine,
    account_counter_key,
    category_key,
    linked_key,
    loan_key,
)
from app.services.pay_calendar import calendar_for
from tests._test_helpers import (
    create_account_of_type,
    create_settled_cash_transaction,
    create_settled_transfer,
)

from ._helpers import (
    _TODAY,
    _budgeted,
    _loan_anchor_lines,
    _read,
    _trued_up_loan,
)


class TestTheLinesAreTheRules:
    """Each kind of line, written out by hand."""

    def test_a_paid_bill_is_two_lines_in_its_rows_paycheck_on_its_bank_day(
        self, app, db, seed_user, seed_periods,
    ):
        """$40.00 Groceries, budgeted in January, paid May 15: two lines.

        Checking ``-40.00`` and Groceries (Expense) ``+40.00``, both in the ROW's
        January paycheck and dated the movement's own May 15 -- the paycheck
        is the owner's budgeting choice, never the day's (ruling
        pay_calendar:R-PC53), and the day is when the money moved.  A reader
        windowing by paycheck files both in January too
        (:meth:`~app.services.ledger_lines.LedgerLine.filed_period_id`), where
        May 15's own paycheck is the last one.
        """
        with app.app_context():
            groceries = seed_user["categories"]["Groceries"]
            txn = create_settled_cash_transaction(
                seed_user, seed_periods[0], Decimal("40.00"),
                category=groceries,
            )
            (movement,) = txn.entries
            assert movement.settled_on == _TODAY

            lines = _budgeted(_read(seed_user))

            assert lines == [
                LedgerLine(
                    linked_key(seed_user["account"]), seed_periods[0].id,
                    _TODAY, Decimal("-40.00"),
                ),
                LedgerLine(
                    category_key(groceries.id, LedgerAccountClassEnum.EXPENSE),
                    seed_periods[0].id, _TODAY, Decimal("40.00"),
                ),
            ]
            calendar = calendar_for(seed_user["user"].id)
            assert calendar.filing_period(_TODAY).period_id == seed_periods[-1].id
            assert [line.filed_period_id(calendar) for line in lines] == [
                seed_periods[0].id, seed_periods[0].id,
            ]

    def test_an_opening_and_a_true_up_are_filed_by_their_days(
        self, app, db, seed_user,
    ):
        """$1,000.00 asserted May 12, trued up to $1,150.00 May 13: four lines.

        The opening books ``+1,000.00`` on the account and ``-1,000.00`` on
        its equity counter on the day its books opened, the stored opening's
        own day; the true-up
        ``1,150.00 - 1,000.00 = +150.00`` and ``-150.00`` on Interest Income,
        a Money Market's true-up being interest (ruling R-FO).  The May 12
        assertion books ``1,000.00 - 1,000.00 = 0.00`` and so is no line.
        Each is budgeted in no paycheck, and a reader windowing by paycheck
        files each in the paycheck its DAY files in on the owner's calendar
        (ruling plan#2519,
        :meth:`~app.services.ledger_lines.LedgerLine.filed_period_id`).
        """
        with app.app_context():
            asserted_on = _TODAY - timedelta(days=3)
            account = create_account_of_type(
                seed_user, _db.session, "Money Market", "Filed Money Market",
                anchor_balance=Decimal("1000.00"), observed_on=asserted_on,
            )
            opened_on = account_opening_fact(account.id).opened_on
            trued_on = asserted_on + timedelta(days=1)
            _db.session.add(AccountAnchorHistory(
                account_id=account.id, anchor_balance=Decimal("1150.00"),
                observed_on=trued_on, recorded_on=trued_on,
            ))
            _db.session.flush()
            calendar = calendar_for(seed_user["user"].id)

            lines = [
                line for line in _read(seed_user)
                if line.key.record_id == account.id
            ]

            opened_in = calendar.filing_period(opened_on).period_id
            trued_in = calendar.filing_period(trued_on).period_id
            assert lines == [
                LedgerLine(
                    linked_key(account), None, opened_on,
                    Decimal("1000.00"),
                ),
                LedgerLine(
                    account_counter_key(
                        LedgerAccountKindEnum.ANCHOR_EQUITY, account.id,
                    ),
                    None, opened_on, Decimal("-1000.00"),
                ),
                LedgerLine(
                    linked_key(account), None, trued_on,
                    Decimal("150.00"),
                ),
                LedgerLine(
                    account_counter_key(
                        LedgerAccountKindEnum.INTEREST_INCOME, account.id,
                    ),
                    None, trued_on, Decimal("-150.00"),
                ),
            ]
            assert [line.filed_period_id(calendar) for line in lines] == [
                opened_in, opened_in, trued_in, trued_in,
            ]

    def test_two_cancelling_same_day_true_ups_each_keep_their_lines(
        self, app, db, seed_user,
    ):
        """$1,000.00 -> $1,150.00 -> $1,000.00 on one day: two pairs of lines.

        The first true-up books ``1,150.00 - 1,000.00 = +150.00`` on the
        account and ``-150.00`` on its Interest Income counter, the second
        ``1,000.00 - 1,150.00 = -150.00`` and ``+150.00``.  Each is an act of
        its own, so each keeps its lines though the day nets to ``0.00``, as
        the same pair on two days does (ruling plan#4779).
        """
        with app.app_context():
            opened_on = _TODAY - timedelta(days=3)
            account = create_account_of_type(
                seed_user, _db.session, "Money Market", "Cancel Money Market",
                anchor_balance=Decimal("1000.00"), observed_on=opened_on,
            )
            trued_on = opened_on + timedelta(days=1)
            for balance in ("1150.00", "1000.00"):
                _db.session.add(AccountAnchorHistory(
                    account_id=account.id, anchor_balance=Decimal(balance),
                    observed_on=trued_on, recorded_on=trued_on,
                ))
                _db.session.flush()

            trued_up = [
                line for line in _read(seed_user)
                if line.key.record_id == account.id
                and line.entry_date == trued_on
            ]

            own = linked_key(account)
            interest = account_counter_key(
                LedgerAccountKindEnum.INTEREST_INCOME, account.id,
            )
            assert trued_up == [
                LedgerLine(own, None, trued_on, Decimal("150.00")),
                LedgerLine(interest, None, trued_on, Decimal("-150.00")),
                LedgerLine(own, None, trued_on, Decimal("-150.00")),
                LedgerLine(interest, None, trued_on, Decimal("150.00")),
            ]

    def test_an_archived_accounts_corrections_are_read(
        self, app, db, seed_user,
    ):
        """An archived Savings keeps its $500.00 opening's two lines.

        Archiving stops new activity and erases no recorded fact, so the read
        walks archived accounts too, as the stored ledger's writers' account
        set did until plan task plan#3133 deleted it.
        """
        with app.app_context():
            account = create_account_of_type(
                seed_user, _db.session, "Savings", "Archived Savings",
                anchor_balance=Decimal("500.00"),
                observed_on=_TODAY - timedelta(days=3),
            )
            account.is_active = False
            _db.session.flush()

            amounts = sorted(
                line.amount for line in _read(seed_user)
                if line.key.record_id == account.id
            )

            assert amounts == [Decimal("-500.00"), Decimal("500.00")]

    def test_a_loans_anchors_and_payment_split_are_its_lines(
        self, app, db, seed_user, seed_periods,
    ):
        """A $1,000.00 payment on a 6% loan trued up to $100,000.00.

        The opening ``-250,000.00`` owed against ``+250,000.00`` opening
        equity; the true-up ``+150,000.00`` / ``-150,000.00`` (owed
        ``250,000.00`` before it, ``100,000.00`` after); and the payment's
        split, ``100,000.00 x 0.06 / 12 = 500.00`` of interest moved off the
        loan's own line onto its Interest line, in the PAYMENT's
        paycheck on its day.  The payment's own cash, ``+1,000.00`` on the
        loan's line, is the transfer's movement's and comes before them all.
        """
        with app.app_context():
            loan = _trued_up_loan(seed_user, "Lines Loan")
            create_settled_transfer(
                seed_user, _db.session, seed_user["account"], loan,
                seed_periods[1], amount=Decimal("1000.00"),
            )
            lines = [
                line for line in _read(seed_user)
                if line.key.record_id == loan.id
            ]

            assert lines == [
                LedgerLine(
                    linked_key(loan), seed_periods[1].id, _TODAY,
                    Decimal("1000.00"),
                ),
                *_loan_anchor_lines(loan),
                LedgerLine(
                    linked_key(loan), seed_periods[1].id, _TODAY,
                    Decimal("-500.00"),
                ),
                LedgerLine(
                    loan_key(LedgerAccountKindEnum.LOAN_INTEREST, loan.id),
                    seed_periods[1].id, _TODAY, Decimal("500.00"),
                ),
            ]
