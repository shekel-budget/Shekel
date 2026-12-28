"""A loan's schedule rows are its payments' own outcomes, named by the installment each pays.

Plan step **recurrence:R16-f** (ruling#3988, task#4006).  One
builder makes a row of a recorded payment and of what the plan pays toward an
installment (:func:`app.services.balance_at.loan_schedule_rows`), and every
figure on the row is the one walk's.  These cases hold the shapes where the
table and the walk parted before it:

* **The escrow** was looked up by the row's date, so a second payment inside
  one installment's interval, or one a balance statement had squared, showed a
  month's escrow it never paid, and one clearing two months showed one (finding
  **REC-551**).
* **The catch-ups** on skipped months behind a later recorded payment were one
  row, numbered as the month that payment cleared, and any overdue row was
  dated the day after the read (finding **REC-543**).

What a confirmed row holds for the ordinary payment is
``test_confirmed_view``'s, and what the plan pays is ``test_loan_timeline``'s;
the route's table over these rows is ``test_routes/test_loan/test_schedule*``.

The loan is $200,000.00 at 6% over 30 years: 0.5% a month, 1,000.00 on the
opening balance, level P&I ``200000 * 0.005 * 1.005^360 / (1.005^360 - 1)`` =
**1,199.10**.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.models.amount_ownership import AmountOwnership
from app.services import balance_at, transfer_service
from app.services.balance_at import BalanceContext
from tests._test_helpers import (
    add_escrow_line,
    create_loan_account,
    create_settled_transfer,
    freeze_today,
    insert_trueup_event,
    loan_params_for,
    LoanSpec,
    make_loan_payment_template,
)

_PRINCIPAL = Decimal("200000.00")
_LEVEL_PI = Decimal("1199.10")
_ZERO = Decimal("0.00")


def _loan(
    seed_user, db, *, origination=date(2026, 1, 1), payment_day=1, escrow=None,
):
    """The module's loan, escrowing *escrow* a year from its origination, or nothing."""
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Schedule Loan", principal=_PRINCIPAL, rate=Decimal("0.06"), term=360,
            origination_date=origination, payment_day=payment_day,
        ),
    )
    if escrow is not None:
        add_escrow_line(
            db.session, loan.id, "Property Tax", escrow,
            effective_date=origination,
        )
    return loan


def _settled(seed_user, db, loan, period, due, cash):
    """Settle a payment of *cash* due *due*, its money moving that day."""
    create_settled_transfer(
        seed_user, db.session, seed_user["account"], loan, period,
        amount=cash, settled_on=due, due_date=due,
    )


def _projected(seed_user, loan, period, due, cash):
    """Leave a payment of *cash* PROJECTED on *due*."""
    transfer_service.create_transfer(
        transfer_service.TransferSpec(
            user_id=seed_user["user"].id,
            from_account_id=seed_user["account"].id,
            to_account_id=loan.id,
            pay_period_id=period.id,
            scenario_id=seed_user["scenario"].id,
            amount_ownership=AmountOwnership.own(cash),
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            category_id=None,
            name="Loan Payment",
            due_date=due,
        ),
    )


def _rows(seed_user, loan, as_of):
    """The schedule's rows as read on *as_of*."""
    return balance_at.loan_schedule_rows(
        loan, BalanceContext.build(seed_user["user"].id, as_of),
    )


def _names(rows):
    """Each row as ``(number, installment, is_confirmed)``."""
    return [(row.month, row.payment_date, row.is_confirmed) for row in rows]


def _parts(row):
    """One row as ``(interest, escrow, principal, balance)``."""
    return row.interest, row.escrow, row.principal, row.remaining_balance


def _moved(row):
    """The cash the row says moved: what the table's Payment column totals."""
    return row.payment + row.escrow + row.extra_payment


class TestARowsEscrowIsWhatItsPaymentImpounded:
    """Finding REC-551: the escrow is the walk's split, never the row's date's.

    The loan escrows $1,200.00 a year, $100.00 a month.
    """

    def test_a_second_payment_inside_one_interval_impounds_none(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Two payments toward Feb 1: the first clears its charge, the second only pays down.

        Feb 1 charges 1,000.00 of interest and 100.00 of escrow.  The
        $1,500.00 due that day clears both and pays 400.00 down, 199,600.00;
        the $200.00 due Feb 15 finds nothing standing and pays 200.00 down,
        199,400.00.  Both pay installment #1.  The second row showed $100.00 of
        escrow until this step, a total of $300.00 for a $200.00 payment.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 2, 20))
            loan = _loan(seed_user, db, escrow=Decimal("1200.00"))
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     Decimal("1500.00"))
            _settled(seed_user, db, loan, seed_periods[3], date(2026, 2, 15),
                     Decimal("200.00"))
            db.session.commit()

            first, second = _rows(seed_user, loan, date(2026, 2, 20))[:2]
            assert _names([first, second]) == [
                (1, date(2026, 2, 1), True), (1, date(2026, 2, 1), True),
            ]
            assert _parts(first) == (
                Decimal("1000.00"), Decimal("100.00"), Decimal("400.00"),
                Decimal("199600.00"),
            )
            assert _parts(second) == (
                _ZERO, _ZERO, Decimal("200.00"), Decimal("199400.00"),
            )
            assert (_moved(first), _moved(second)) == (
                Decimal("1500.00"), Decimal("200.00"),
            )

    def test_a_payment_after_a_balance_statement_impounds_none(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """A true-up squares the month's charge, so the payment behind it owes none of it.

        Feb 1's 1,000.00 and 100.00 stand until the Feb 10 statement of
        199,000.00 supersedes them (ruling R-R72); the $1,500.00 due Feb 15
        pays 1,500.00 down, 197,500.00.  Its row's balance starts from the
        statement, so it is read off the walk and not from the row above it.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 2, 20))
            loan = _loan(seed_user, db, escrow=Decimal("1200.00"))
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("199000.00"),
                anchor_date=date(2026, 2, 10),
            )
            _settled(seed_user, db, loan, seed_periods[3], date(2026, 2, 15),
                     Decimal("1500.00"))
            db.session.commit()

            row = _rows(seed_user, loan, date(2026, 2, 20))[0]
            assert _names([row]) == [(1, date(2026, 2, 1), True)]
            assert _parts(row) == (
                _ZERO, _ZERO, Decimal("1500.00"), Decimal("197500.00"),
            )
            assert _moved(row) == Decimal("1500.00")

    def test_a_payment_clearing_two_months_impounds_both(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """February unpaid, March's $2,500.00 clears both months' charges.

        Two charges of 1,000.00 and 100.00 stand on the untouched balance, so
        the payment splits 2,000.00 interest, 200.00 escrow and 300.00
        principal, 199,700.00.  Its P&I of 2,300.00 is the level 1,199.10 and
        1,100.90 above it.  The row showed one month's $100.00 until this step,
        a total of $2,400.00.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 3, 5))
            loan = _loan(seed_user, db, escrow=Decimal("1200.00"))
            _settled(seed_user, db, loan, seed_periods[4], date(2026, 3, 1),
                     Decimal("2500.00"))
            db.session.commit()

            row = _rows(seed_user, loan, date(2026, 3, 5))[0]
            assert _names([row]) == [(2, date(2026, 3, 1), True)]
            assert _parts(row) == (
                Decimal("2000.00"), Decimal("200.00"), Decimal("300.00"),
                Decimal("199700.00"),
            )
            assert (row.payment, row.extra_payment) == (
                _LEVEL_PI, Decimal("1100.90"),
            )
            assert _moved(row) == Decimal("2500.00")


class TestARowIsNamedByTheInstallmentItPays:
    """Finding REC-543 and ruling R-R109: the planned rows are named as the recorded ones are."""

    def test_skipped_months_behind_a_later_payment_are_rows_of_their_own(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Feb, Mar and Jun paid, Apr and May skipped and still planned; read Jun 15.

        The figures are ``test_loan_timeline``'s hand-worked ones: June's
        payment clears all three standing months, 200,482.47, and the two
        catch-ups walk after it with nothing standing, 198,982.47 and
        197,482.47.  Both meet June's charge, and were ONE row under it,
        $3,000.00 dated Jun 16; they are April's row and May's, #3 and #4,
        below June's #5 because that is where the replay pays them, and the
        contract resumes at #6.
        """
        with app.app_context():
            as_of = date(2026, 6, 15)
            freeze_today(monkeypatch, as_of)
            cash = Decimal("1500.00")
            loan = _loan(seed_user, db)
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1), cash)
            _settled(seed_user, db, loan, seed_periods[4], date(2026, 3, 1), cash)
            _projected(seed_user, loan, seed_periods[6], date(2026, 4, 1), cash)
            _projected(seed_user, loan, seed_periods[8], date(2026, 5, 1), cash)
            _settled(seed_user, db, loan, seed_periods[9], date(2026, 6, 1), cash)
            db.session.commit()

            rows = _rows(seed_user, loan, as_of)
            assert _names(rows[:6]) == [
                (1, date(2026, 2, 1), True),
                (2, date(2026, 3, 1), True),
                (5, date(2026, 6, 1), True),
                (3, date(2026, 4, 1), False),
                (4, date(2026, 5, 1), False),
                (6, date(2026, 7, 1), False),
            ]
            assert [_parts(row) for row in rows[2:5]] == [
                (Decimal("2984.97"), _ZERO, Decimal("-1484.97"),
                 Decimal("200482.47")),
                (_ZERO, _ZERO, cash, Decimal("198982.47")),
                (_ZERO, _ZERO, cash, Decimal("197482.47")),
            ]
            # In the walk's order every row's balance is the one before it less
            # its own principal, down the whole table to the payoff.
            owed = _PRINCIPAL
            for row in rows:
                owed -= row.principal
                assert row.remaining_balance == owed, _names([row])
            assert owed == _ZERO

    def test_an_overdue_installment_keeps_its_own_date(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):  # pylint: disable=unused-argument
        """Nothing paid by Mar 20: Feb 1 and Mar 1 are #1 and #2, though paid on Mar 21.

        The loan has no recurring payment, so its contract bills both the day
        after the read (ruling#3983).  Both rows were dated Mar 21 and
        numbered #2 until this step.
        """
        with app.app_context():
            as_of = date(2026, 3, 20)
            freeze_today(monkeypatch, as_of)
            loan = _loan(seed_user, db)
            db.session.commit()

            ctx = BalanceContext.build(seed_user["user"].id, as_of)
            assert [
                paid.visible_on for paid in balance_at.loan_installments(loan, ctx)[:2]
            ] == [date(2026, 3, 21), date(2026, 3, 21)]
            assert _names(_rows(seed_user, loan, as_of)[:3]) == [
                (1, date(2026, 2, 1), False),
                (2, date(2026, 3, 1), False),
                (3, date(2026, 4, 1), False),
            ]

    def test_one_off_day_payment_reads_alike_planned_and_paid(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Due Mar 10 on a loan due the 22nd: the Feb 22 row, before and after it settles.

        The payment settles Mar 10, so a read on Mar 5 plans it and one on
        Mar 12 has it recorded.  Its planned row was dated Mar 10 until this
        step, where the recorded one has read Feb 22 since ruling R-R109.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 3, 12))
            loan = _loan(
                seed_user, db, origination=date(2026, 1, 22), payment_day=22,
            )
            _settled(seed_user, db, loan, seed_periods[4], date(2026, 3, 10),
                     Decimal("1500.00"))
            db.session.commit()

            planned = _rows(seed_user, loan, date(2026, 3, 5))[0]
            paid = _rows(seed_user, loan, date(2026, 3, 12))[0]
            assert _names([planned, paid]) == [
                (1, date(2026, 2, 22), False), (1, date(2026, 2, 22), True),
            ]
            assert _parts(planned) == _parts(paid) == (
                Decimal("1000.00"), _ZERO, Decimal("500.00"),
                Decimal("199500.00"),
            )

    def test_a_payment_before_the_first_installment_is_number_zero(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Due Feb 10 on a loan whose first installment is Feb 22: #0, planned and paid.

        The loan is from Jan 5, so Feb 10 is one calendar month on and shares
        installment #1's month; it pays no installment and keeps its own date
        (ruling R-C's early extra).  Both halves numbered it #1 until this step.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 2, 12))
            loan = _loan(
                seed_user, db, origination=date(2026, 1, 5), payment_day=22,
            )
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 10),
                     Decimal("250.00"))
            db.session.commit()

            for as_of, confirmed in (
                (date(2026, 2, 5), False), (date(2026, 2, 12), True),
            ):
                rows = _rows(seed_user, loan, as_of)
                assert _names(rows[:2]) == [
                    (0, date(2026, 2, 10), confirmed),
                    (1, date(2026, 2, 22), False),
                ]
                assert _parts(rows[0]) == (
                    _ZERO, _ZERO, Decimal("250.00"), Decimal("199750.00"),
                )


class TestThePlanIsGroupedByTheInstallmentItPays:
    """:func:`app.services.balance_at.loan_planned_periods`, the one grouping."""

    def test_two_payments_toward_one_installment_are_one_period(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """A $1,500.00 payment due Mar 1 and $200.00 due Mar 15 are March's period.

        Read Feb 5 with February paid (500.00 down, 199,500.00).  March charges
        997.50, so the two pay 997.50 of interest and 702.50 of principal
        between them, 198,797.50, in one period and one row: 1,199.10 of P&I
        and 500.90 above it.
        """
        with app.app_context():
            as_of = date(2026, 2, 5)
            freeze_today(monkeypatch, as_of)
            loan = _loan(seed_user, db)
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     Decimal("1500.00"))
            _projected(seed_user, loan, seed_periods[4], date(2026, 3, 1),
                       Decimal("1500.00"))
            _projected(seed_user, loan, seed_periods[5], date(2026, 3, 15),
                       Decimal("200.00"))
            db.session.commit()

            ctx = BalanceContext.build(seed_user["user"].id, as_of)
            march, april = balance_at.loan_planned_periods(loan, ctx)[:2]
            assert (march.number, march.installment) == (2, date(2026, 3, 1))
            assert [paid.due_date for paid in march.payments] == [
                date(2026, 3, 1), date(2026, 3, 15),
            ]
            assert (
                march.cash, march.interest, march.escrow, march.principal,
            ) == (
                Decimal("1700.00"), Decimal("997.50"), _ZERO, Decimal("702.50"),
            )
            assert (april.number, april.installment) == (3, date(2026, 4, 1))

            row = _rows(seed_user, loan, as_of)[1]
            assert _names([row]) == [(2, date(2026, 3, 1), False)]
            assert (row.payment, row.extra_payment, row.remaining_balance) == (
                _LEVEL_PI, Decimal("500.90"), Decimal("198797.50"),
            )


class TestTheLastInstallmentHoldsNoExtra:
    """The term's last installment bills whatever closes the loan, so none of it is extra."""

    @pytest.mark.parametrize("derives", [True, False])
    def test_a_last_bill_above_the_level_is_all_payment(
        self, app, db, seed_user, seed_periods, monkeypatch, derives,
    ):
        """$30,000.00 at 7.25% over 60 months closes on $597.64, six cents over its level.

        The level is $597.58 and 59 of them leave $594.05, whose month of
        interest is 3.59: the lender's own last bill, and nobody paid extra.
        With a payment worked out from the loan's terms, and with no recurring
        payment at all, where the plan is the contract's own line.
        """
        with app.app_context():
            as_of = date(2026, 3, 20)
            freeze_today(monkeypatch, as_of)
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Closes Above Its Level", principal=Decimal("30000.00"),
                    rate=Decimal("0.07250"), term=60, origination_date=date(2026, 3, 1),
                    payment_day=1,
                ),
            )
            if derives:
                make_loan_payment_template(db.session, seed_user, loan)
            db.session.commit()

            rows = _rows(seed_user, loan, as_of)

        assert _names([rows[-1]]) == [(60, date(2031, 3, 1), False)]
        assert (
            rows[-1].payment, rows[-1].extra_payment, rows[-1].remaining_balance,
        ) == (Decimal("597.64"), _ZERO, _ZERO)
        assert {row.extra_payment for row in rows} == {_ZERO}

    def test_a_recorded_last_payment_is_all_payment(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """$3,000.00 at 5% over three months, paid to the end: Apr 15 is $1,008.35, no extra.

        The level is $1,008.34; two of them leave $1,004.17 owing 4.18 of
        interest.  Mar 15's $1,108.34 is the control: the $100.00 above its
        level is extra, which leaves $904.17 for Apr 15 to close at $907.94.
        """
        with app.app_context():
            as_of = date(2026, 4, 20)
            freeze_today(monkeypatch, as_of)
            for name, march, april in (
                ("On Schedule", "1008.34", "1008.35"),
                ("Paid Ahead", "1108.34", "907.94"),
            ):
                loan = create_loan_account(
                    seed_user, db.session,
                    LoanSpec(
                        name=name, principal=Decimal("3000.00"), rate=Decimal("0.05000"), term=3,
                        origination_date=date(2026, 1, 15), payment_day=15,
                    ),
                )
                for period, due, cash in (
                    (seed_periods[3], date(2026, 2, 15), "1008.34"),
                    (seed_periods[5], date(2026, 3, 15), march),
                    (seed_periods[7], date(2026, 4, 15), april),
                ):
                    _settled(seed_user, db, loan, period, due, Decimal(cash))
                db.session.commit()

                _feb, mar, apr = _rows(seed_user, loan, as_of)

                assert mar.extra_payment == Decimal(march) - Decimal("1008.34")
                assert (
                    apr.payment, apr.extra_payment, apr.remaining_balance,
                ) == (Decimal(april), _ZERO, _ZERO)
