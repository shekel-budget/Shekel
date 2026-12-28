"""An extra an owner only tries out: when it starts, and which bill each amount joins.

Plan step **recurrence:R16-f** (task#4955), **ruling#4952**: an
extra monthly payment tried out on the loan page or the Debt Payoff Strategy
page starts with the next bill not due yet, on both, and never joins an overdue
one.  One leaf module states it
(:mod:`app.services.loan_ledger._dated_money`); the loan page reaches it
through the seam's what-if and the strategy page through its cascade.

*Until that task the loan page's replay added the extra at each installment
charged after the loan's record, overdue ones included.*

Every loan is made up.  Interest is the balance x rate / 12, rounded to the
cent.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import AcctTypeEnum
from app.extensions import db
from app.services import balance_at
# Pylint: ``shekel-private-module-import`` -- the seam publishes its what-if over
# a stored loan alone (``balance_at.loan_installments`` with an extra), so the
# tests of an extra over a hand-stated stream reach the seam module that joins
# it, as the contract line's own tests do (``test_the_contract_line``).
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._loan_stream import replayed_with
from app.services.debt_strategy_service import (
    STRATEGY_AVALANCHE,
    StrategyRequest,
    calculate_strategy,
)
from app.services.loan_ledger import (
    ClosingCash,
    DatedMoney,
    LoanCashEvent,
    LoanEventStream,
    LoanResetEvent,
    first_bill_ahead,
    money_per_bill,
    monthly_money,
    replay_loan_stream,
    with_money_joined,
)
from app.utils.dates import display_today
from tests._test_helpers import billed_debt, create_loan_account, LoanSpec
from tests.oracles.loan_monthly_composition import accrual_charge

_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100.00")
_OPENED = date(2026, 1, 1)
#: The 1st of each month from February, the loans' installment days.
_FIRSTS = [date(2026, month, 1) for month in range(2, 10)]
_FEB, _MAR, _APR, _MAY, _JUN, _JUL = _FIRSTS[:6]
#: The ruling's read: Feb 1's and Mar 1's bills are overdue, Apr 1's is next.
_READ = date(2026, 3, 20)


def _bill(due: date, cash: str = "500.00") -> LoanCashEvent:
    """A bill of *cash* due on *due*."""
    return LoanCashEvent(
        on_date=due, cash=Decimal(cash), source=None, visible_on=due,
    )


def _stream(
    *bills: LoanCashEvent, paid: tuple[LoanCashEvent, ...] = (),
    charged: tuple[date, ...] = tuple(_FIRSTS),
) -> LoanEventStream:
    """$10,000.00 at 6% opened Jan 1, charged on *charged*, *paid*, then owing *bills*."""
    return LoanEventStream(
        charges=[
            accrual_charge(on_date, Decimal("0.06"), _ZERO)
            for on_date in charged
        ],
        payments=list(paid),
        resets=[LoanResetEvent(
            on_date=_OPENED, balance=Decimal("10000.00"), source=None,
            is_opening=True, is_tracking_start=False,
        )],
        projections=list(bills),
    )


def _days(stream: LoanEventStream, read: date = _READ) -> list[date]:
    """The days $100.00 a month is there on, tried out on *read*."""
    money = monthly_money(stream, _HUNDRED, read, _FIRSTS)
    assert {cash.amount for cash in money} <= {_HUNDRED}
    return [cash.available_on for cash in money]


def _joined(stream: LoanEventStream, read: date = _READ) -> list[str]:
    """What each of *stream*'s bills takes of $100.00 a month tried out on *read*."""
    return [str(amount) for amount in money_per_bill(
        stream.projections, monthly_money(stream, _HUNDRED, read, _FIRSTS),
    )]


class TestWhereAnExtraStarts:
    """With the first bill due after the read and after the loan's record."""

    def test_an_overdue_bill_takes_none(self):
        """Feb 1 and Mar 1 unpaid on Mar 20: Apr 1's bill is the first to take it."""
        stream = _stream(*map(_bill, (_FEB, _MAR, _APR, _MAY)))

        assert first_bill_ahead(stream, _READ) == _APR
        assert _joined(stream) == ["0.00", "0.00", "100.00", "100.00"]

    def test_a_bill_due_on_the_read_day_is_due(self):
        """Read on Mar 1 itself, Mar 1's bill is due and Apr 1's is next.

        The day before, Mar 1's is still ahead.
        """
        stream = _stream(*map(_bill, (_MAR, _APR)))

        assert first_bill_ahead(stream, _MAR) == _APR
        assert first_bill_ahead(stream, date(2026, 2, 28)) == _MAR

    def test_a_loan_paid_ahead_starts_after_its_record(self):
        """Apr 1's and May 1's bills already paid by Mar 20: the extra starts Jun 1.

        Once: the paid months hold no extra back for it.
        """
        stream = _stream(
            *map(_bill, (_JUN, _JUL)), paid=(_bill(_APR), _bill(_MAY)),
        )

        assert first_bill_ahead(stream, _READ) == _JUN
        assert _joined(stream) == ["100.00", "100.00"]

    def test_a_bill_the_record_has_passed_takes_none(self):
        """May 1 paid early with Apr 1 still unpaid: the extra starts Jun 1.

        Apr 1's bill is a month the record has passed, and the contract line
        the strategy page adds to bills nothing there either.
        """
        stream = _stream(*map(_bill, (_APR, _JUN)), paid=(_bill(_MAY),))

        assert first_bill_ahead(stream, _READ) == _JUN
        assert _joined(stream) == ["0.00", "100.00"]

    def test_a_plan_that_starts_later_holds_nothing_back_for_its_first_bill(self):
        """First billed Jun 1, read Mar 20: Jun 1 takes one $100.00, not April's and May's too."""
        assert _joined(_stream(*map(_bill, (_JUN, _JUL)))) == ["100.00", "100.00"]

    def test_with_every_bill_due_it_goes_on_from_the_read(self):
        """Feb 1 and Mar 1 are the last bills: no bill is ahead, and Apr 1's $100.00 is there.

        None joins a bill here; the strategy page's next loan takes it.
        """
        stream = _stream(*map(_bill, (_FEB, _MAR)))

        assert first_bill_ahead(stream, _READ) is None
        assert _days(stream)[0] == _APR
        assert _joined(stream) == ["0.00", "0.00"]

    def test_a_loan_with_no_bill_has_none_ahead(self):
        """A retired loan's stream projects nothing."""
        assert first_bill_ahead(_stream(), _READ) is None


class TestAnExtraIsAMonthsHoweverTheLoanIsPaid:
    """$100.00 a month on bills that do not fall one to an installment."""

    def test_a_bill_due_after_its_installment_is_still_ahead(self):
        """Paid on the 28th a loan due the 1st, read Mar 20: Mar 28's bill takes the first.

        Mar 1's installment is past, but the bill that pays it is not due
        until Mar 28.  Apr 28 takes the $100.00 there on Apr 1.
        """
        stream = _stream(*(
            _bill(date(2026, month, 28)) for month in (2, 3, 4, 5)
        ))

        assert _days(stream)[:3] == [date(2026, 3, 28), _APR, _MAY]
        assert _joined(stream) == ["0.00", "100.00", "100.00", "100.00"]

    def test_of_two_bills_in_a_month_the_next_one_takes_it(self):
        """Every 14 days, Mar 6 overdue and Mar 20 due the day of the read.

        Apr 3 takes March's, being the next not due yet; Apr 17 takes none,
        and May 1 takes May's.
        """
        stream = _stream(*map(_bill, (
            date(2026, 3, 6), date(2026, 3, 20), date(2026, 4, 3),
            date(2026, 4, 17), date(2026, 5, 1), date(2026, 5, 15),
        )))

        assert _joined(stream) == [
            "0.00", "0.00", "100.00", "0.00", "100.00", "0.00",
        ]

    def test_a_bill_covering_three_months_takes_three(self):
        """Billed Apr 1 and Jul 1: Jul 1 takes May's, June's and its own."""
        assert _joined(_stream(*map(_bill, (_APR, _JUL)))) == ["100.00", "300.00"]


class TestWhichBillTakesIt:
    """Each amount joins the first bill due on or after the day it is there (ruling#4931)."""

    def test_money_between_two_bills_waits_for_the_next(self):
        """$30.00 there Apr 2 and $5.00 there Apr 1, in either order, past and after the last."""
        bills = [_bill(_APR), _bill(_MAY)]
        money = [
            DatedMoney(date(2026, 4, 2), Decimal("30.00")),
            DatedMoney(_APR, Decimal("5.00")),
            DatedMoney(date(2026, 5, 2), Decimal("700.00")),
        ]

        assert money_per_bill(bills, money) == [Decimal("5.00"), Decimal("30.00")]

    def test_of_two_bills_due_one_day_only_the_first_takes_it(self):
        """Two payments due Apr 1 and $100.00 there that day: $100.00 is added once."""
        assert money_per_bill(
            [_bill(_APR), _bill(_APR)], [DatedMoney(_APR, _HUNDRED)],
        ) == [_HUNDRED, _ZERO]

    def test_a_closing_bill_states_no_cash_for_it_to_join(self):
        """The bill before it pays $500.00 + $100.00; the closing one pays what it finds."""
        closing = LoanCashEvent(
            on_date=_MAY, cash=ClosingCash.WHAT_CLOSES_THE_LOAN, source=None,
            visible_on=_MAY,
        )
        stream = _stream(_bill(_APR), closing)

        raised = with_money_joined(stream, [_HUNDRED, _HUNDRED])

        assert [bill.cash for bill in raised.projections] == [
            Decimal("600.00"), ClosingCash.WHAT_CLOSES_THE_LOAN,
        ]
        assert (raised.charges, raised.payments, raised.resets) == (
            stream.charges, stream.payments, stream.resets,
        )


class TestTheReplayWithAnExtra:
    """The seam's what-if over a hand-stated plan, its splits worked by hand."""

    def test_the_bill_between_an_installment_and_its_due_day(self):
        """$10,000.00 at 6% due the 1st, paid $500.00 on the 28th, read Mar 20, $100.00 extra.

        Feb 28, overdue: 50.00 of interest, 450.00 of principal, 9,550.00
        left.  Mar 28 is not due yet, so it is $600.00: 47.75 (9,550.00 x
        0.06 / 12) and 552.25, 8,997.75 left.  Apr 28: 44.99 (44.98875) and
        555.01, 8,442.74 left.  Each $600.00 is the cash the payment moves.
        """
        stream = _stream(
            *(_bill(date(2026, month, 28)) for month in (2, 3, 4)),
            charged=(_FEB, _MAR, _APR),
        )

        topped = replayed_with(replay_loan_stream(stream), _HUNDRED, _READ)

        assert [
            (paid.cash, paid.interest, paid.principal, paid.balance_after)
            for paid in topped.projected_splits
        ] == [
            tuple(map(Decimal, row)) for row in (
                ("500.00", "50.00", "450.00", "9550.00"),
                ("600.00", "47.75", "552.25", "8997.75"),
                ("600.00", "44.99", "555.01", "8442.74"),
            )
        ]


def _chip(html: str, label: str) -> str:
    """The value of the loan page's result chip labelled *label*."""
    found = re.search(
        rf'__label">{label}</div>\s*<div[^>]*>\s*(.*?)\s*</div>', html, re.S,
    )
    assert found, f"no {label!r} chip in the answer"
    return re.sub(r"<[^>]+>", "", found.group(1)).strip()


class TestBothPagesStartItWithTheSameBill:
    """ruling#4952's example, through each page's own producer and over HTTP."""

    LENT = Decimal("20000.00")
    RATE = Decimal("0.06")

    @pytest.mark.parametrize("extra,interest_and_payoff", [
        # Each paid bill by bill outside the app; $100.00's is the ruling's.
        ("0.00", (Decimal("1903.82"), date(2029, 1, 1))),
        ("100.00", (Decimal("1646.26"), date(2028, 8, 1))),
    ])
    def test_the_rulings_loan_costs_one_figure_on_both(
        self, app, seed_user, extra, interest_and_payoff,
    ):
        """$20,000.00 at 6% over 36 months, Feb 1 and Mar 1 unpaid on Mar 20.

        $1,903.82 of interest as billed, and $1,646.26 with $100.00 a month
        from Apr 1, paid off Aug 1, 2028.  Joined to the two overdue bills it
        was $1,614.55, the loan page's answer until this ruling.
        """
        with app.app_context():
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Odd", principal=self.LENT, rate=self.RATE, term=36,
                    origination_date=_OPENED,
                ),
            )
            db.session.commit()
            ctx = balance_at.BalanceContext.build(seed_user["user"].id, _READ)

            loan_page = balance_at.loan_installments(loan, ctx, Decimal(extra))

            assert (
                sum(paid.interest for paid in loan_page),
                loan_page[-1].due_date,
            ) == interest_and_payoff

        strategy_page = calculate_strategy(StrategyRequest(
            debts=[billed_debt(
                1, "Odd", self.LENT, self.RATE, Decimal("608.44"),
                term=36, originated=_OPENED, as_of=_READ,
            )],
            extra_monthly=Decimal(extra), strategy=STRATEGY_AVALANCHE,
            as_of=_READ,
        ))
        assert (
            strategy_page.total_interest, strategy_page.debt_free_date,
        ) == interest_and_payoff

    @pytest.mark.parametrize("search", [
        balance_at.loan_contract_required_extra, balance_at.loan_required_extra,
    ])
    def test_the_target_date_answers_start_it_there_too(self, app, seed_user, search):
        """Clear by Jun 15, 2027: $708.14 a month, off the contract and off the plan.

        With no recurring payment the loan's plan is its contract, so the two
        searches answer alike.  Apr 1's is the first bill the extra joins, so
        no amount clears the loan by Mar 31 though two bills are paid on Mar
        21; joined to those two it would be $621.68 a month.
        """
        with app.app_context():
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Odd", principal=self.LENT, rate=self.RATE, term=36,
                    origination_date=_OPENED,
                ),
            )
            db.session.commit()
            ctx = balance_at.BalanceContext.build(seed_user["user"].id, _READ)

            assert search(loan, ctx, date(2027, 6, 15)) == Decimal("708.14")
            assert search(loan, ctx, date(2026, 3, 31)) is None

    def test_the_two_pages_print_one_saving(self, auth_client, seed_user):
        """One loan with bills overdue, $100.00 a month asked of each page: one figure.

        The loan page's Interest Saved chip is on the strategy page, whose
        one loan's saving against As Billed is the same question.
        """
        today = display_today()
        loan = create_loan_account(
            seed_user, db.session,
            LoanSpec(
                name="Odd", principal=self.LENT, rate=self.RATE, term=36,
                origination_date=date(today.year - 1, today.month, 1),
                account_type=AcctTypeEnum.MORTGAGE,
            ),
        )
        db.session.commit()

        saved = _chip(auth_client.post(
            f"/accounts/{loan.id}/loan/payoff",
            data={"mode": "extra_payment", "extra_monthly": "100.00"},
        ).get_data(as_text=True), "Interest Saved")
        strategy = auth_client.post(
            "/debt-strategy/calculate",
            data={"extra_monthly": "100.00", "strategy": "avalanche"},
        )

        assert re.fullmatch(r"\$[1-9][\d,]*\.\d\d", saved)
        assert strategy.status_code == 200
        assert saved in strategy.get_data(as_text=True)
