"""The seam's ONE loan timeline (recurrence:R16-c-1): what the merge must not move.

Plan step **recurrence:R16-c-1** replays a loan's recorded facts and its forward
plan as ONE stream (``balance_at._loan_stream``).  Ruling **R-R90** made it the
MERGE leaf -- byte-identical to the two folds it replaced -- and these pin the
two shapes an adversarial review of the first cut measured moving:

* **A delinquent loan**: installments skipped with their rows still PROJECTED
  behind a later SETTLED payment.  The plan's charges for the skipped months
  ride the stream as projected charges, walked behind the facts in contract
  order with the catch-ups (April's charge, April's catch-up, May's charge,
  May's catch-up), which is the order the retired forward fold applied them.
  A first cut re-dated those charges to the boundary and applied both before
  both catch-ups: ``+$2.54`` on the balance, and the first catch-up read as an
  underpayment.  Every figure below is stated by hand.
* **The date a charge is rendered under**: ``charge_date`` is the accrual
  period's identity (the loan page groups on it and prints it), so a projected
  charge keeps its own date however far behind the facts it is walked.

And the pass's visibility bound (ruling **R-R91**): a pass's walk holds the
facts visible by its ``as_of`` -- the opening always -- so a true-up dated
after the read is not folded, a payment settled after the read is not
counted, and a not-yet-originated loan still projects from its opening.  A
payment the bound leaves out of the facts is PLANNED (plan step
recurrence:R16-f, finding **REC-529**), so no payment is in neither half.
"""

from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.models.amount_ownership import AmountOwnership
from app.services import balance_at, loan_ledger, transfer_service
from app.services.balance_at import BalanceContext
from app.services.liability_sign import owed
from app.services.settle_day import SettleDay
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    freeze_today,
    generate_transfer_of,
    insert_trueup_event,
    loan_params_for,
    make_loan_payment_template,
    on_both_sides,
)

_PRINCIPAL = Decimal("200000.00")
_RATE = Decimal("0.06")            # 1,000.00 a month on the opening balance
_CASH = Decimal("1500.00")
_ORIGINATION = date(2026, 1, 1)
_AS_OF = date(2026, 6, 15)


def _loan(seed_user, db, name="Delinquent"):
    """A $200,000 loan at 6% over 30 years, due on the 1st, originated 2026-01-01."""
    return create_loan_account(
        seed_user, db.session, name=name,
        principal=_PRINCIPAL, rate=_RATE, term=360,
        origination_date=_ORIGINATION, payment_day=1,
    )


def _settled(seed_user, db, loan, period, due, settled_on):
    """Settle a $1,500 payment on installment *due*, its cash moving *settled_on*."""
    create_settled_transfer(
        seed_user, db.session, seed_user["account"], loan, period,
        amount=_CASH, settled_on=settled_on, due_date=due,
    )


def _projected(seed_user, loan, period, due):
    """Leave a $1,500 payment PROJECTED on installment *due* (a skipped month)."""
    transfer_service.create_transfer(
        transfer_service.TransferSpec(
            user_id=seed_user["user"].id,
            from_account_id=seed_user["account"].id,
            to_account_id=loan.id,
            pay_period_id=period.id,
            scenario_id=seed_user["scenario"].id,
            amount_ownership=AmountOwnership.own(_CASH),
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            category_id=None,
            name="Loan Payment",
            due_date=due,
        ),
    )


class TestSkippedMonthsBehindASettledPayment:
    """A later settled payment clears the skipped months first; the catch-ups pay principal.

    Plan step recurrence:R16-c-2 (rulings **R-R72** part (1) and **R-R100**):
    every contractual installment from origination is charged, in the posted
    ledger's walk and a screen's alike, and a charge is never pushed behind
    the recorded facts.  So a month skipped behind a later settled payment is
    that payment's arrears -- cleared before it reaches principal, exactly as a
    servicer's books apply it -- and the overdue catch-up rows, walked after
    every fact (ruling D1), meet nothing standing and pay pure principal.
    Until that step each skipped month's charge waited behind the facts for
    its own catch-up; the developer approved the moved figures (rule 5).

    The seam's balance is HELD, negative when owed (ruling R-CC47), so each
    case reads what the loan owes through ``owed()``.
    """

    def test_the_latest_payment_clears_two_skipped_months_first(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Feb, Mar, Jun paid; Apr and May skipped, rows projected; read 06-15.

        The recorded facts, in contract order (6% is 0.5% a month), every
        installment charged:

          Feb: charge 1,000.00 -> principal 500.00 -> 199,500.00
          Mar: charge   997.50 -> principal 502.50 -> 198,997.50
          Apr: charge   994.99 (on 198,997.50; nothing pays it)
          May: charge   994.99 (on 198,997.50; nothing pays it)
          Jun: charge   994.99 -> 2,984.97 standing; the $1,500.00 payment
               clears it and pays -1,484.97 of principal -> 200,482.47
               (owed 06-15)

        The two catch-ups land the day after the read (ruling D1), walked
        after every fact, with nothing standing:

          Apr catch-up: principal 1,500.00 -> 198,982.47
          May catch-up: principal 1,500.00 -> 197,482.47

        Until plan step recurrence:R16-c-2 the April and May charges waited
        behind the facts for their own catch-ups (992.46 and 989.92 there),
        the loan owed 198,492.49 on 06-15 and 197,474.87 on 06-16: April and
        May's interest accrued on balances the late catch-ups had reduced,
        which they had not when those months fell.  Each catch-up now stands
        under June's charge, the latest installment walked before it.
        """
        with app.app_context():
            freeze_today(monkeypatch, _AS_OF)
            loan = _loan(seed_user, db)
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     date(2026, 2, 1))
            _settled(seed_user, db, loan, seed_periods[4], date(2026, 3, 1),
                     date(2026, 3, 1))
            _projected(seed_user, loan, seed_periods[6], date(2026, 4, 1))
            _projected(seed_user, loan, seed_periods[8], date(2026, 5, 1))
            _settled(seed_user, db, loan, seed_periods[9], date(2026, 6, 1),
                     date(2026, 6, 1))
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)

            assert owed(balance_at.balance_at(loan, ctx, _AS_OF)) == (
                Decimal("200482.47")
            )
            assert owed(balance_at.balance_at(loan, ctx, date(2026, 6, 16))) == (
                Decimal("197482.47")
            )
            # The posted ledger's walk books June's payment as the arrears'
            # clearance: the three standing months, then negative principal.
            june = loan_ledger.compute_loan_payment_splits(
                loan.id, seed_user["scenario"].id,
            )[-1]
            assert (june.due_date, june.interest, june.principal) == (
                date(2026, 6, 1), Decimal("2984.97"), Decimal("-1484.97"),
            )

            april, may = balance_at.loan_installments(loan, ctx)[:2]
            assert (april.due_date, april.visible_on) == (
                date(2026, 4, 1), date(2026, 6, 16),
            )
            assert (april.interest, april.principal, april.balance_after) == (
                Decimal("0.00"), Decimal("1500.00"), Decimal("198982.47"),
            )
            assert (may.interest, may.principal, may.balance_after) == (
                Decimal("0.00"), Decimal("1500.00"), Decimal("197482.47"),
            )
            # Each catch-up stands under the latest installment walked before
            # it -- June's, which the June payment cleared -- not its own month;
            # the schedule names each by its own (test_loan_schedule_rows).
            assert april.charge_date == date(2026, 6, 1)
            assert may.charge_date == date(2026, 6, 1)

    def test_the_latest_payment_clears_one_skipped_month_first(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Feb, Mar, Apr, Jun paid; May skipped, row projected; read 06-15.

        April's payment leaves 198,492.49.  May charges 992.46 on it and
        nothing pays; June charges 992.46 more, so the $1,500.00 June payment
        clears 1,984.92 and pays -484.92 of principal: owed 06-15 198,977.41.
        The May catch-up, walked after every fact, meets nothing standing and
        pays 1,500.00 down: 197,477.41.  Its ``charge_date`` is 06-01, the
        latest installment walked before it, and never the day it is walked on
        (06-02, the boundary behind the June fact -- a day that is no
        installment date at all).  Until plan step recurrence:R16-c-2 the May
        charge waited for the catch-up (owed 06-15 197,984.95; the catch-up
        cleared 989.92 and paid 510.08 down to 197,474.87, charge date 05-01).
        """
        with app.app_context():
            freeze_today(monkeypatch, _AS_OF)
            loan = _loan(seed_user, db)
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     date(2026, 2, 1))
            _settled(seed_user, db, loan, seed_periods[4], date(2026, 3, 1),
                     date(2026, 3, 1))
            _settled(seed_user, db, loan, seed_periods[6], date(2026, 4, 1),
                     date(2026, 4, 1))
            _projected(seed_user, loan, seed_periods[8], date(2026, 5, 1))
            _settled(seed_user, db, loan, seed_periods[9], date(2026, 6, 1),
                     date(2026, 6, 1))
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)

            assert owed(balance_at.balance_at(loan, ctx, _AS_OF)) == (
                Decimal("198977.41")
            )
            june = loan_ledger.compute_loan_payment_splits(
                loan.id, seed_user["scenario"].id,
            )[-1]
            assert (june.due_date, june.interest, june.principal) == (
                date(2026, 6, 1), Decimal("1984.92"), Decimal("-484.92"),
            )
            [may, *_rest] = balance_at.loan_installments(loan, ctx)
            assert may.due_date == date(2026, 5, 1)
            assert may.charge_date == date(2026, 6, 1)
            assert (may.interest, may.principal, may.balance_after) == (
                Decimal("0.00"), Decimal("1500.00"), Decimal("197477.41"),
            )


class TestThePassSeesTheFactsVisibleByItsAsOf:
    """Ruling R-R91: the pass's walk is bounded at the load, the opening always in.

    The seam's balance is HELD, negative when owed (ruling R-CC47), so each
    case reads what the loan owes through ``owed()``.
    """

    def test_a_true_up_dated_after_the_read_is_not_folded(
        self, app, db, seed_user, monkeypatch,
    ):
        """Trued to $0.00 on 06-15; read 06-10 the loan still owes its opening.

        No payment was ever made, so the pass's walk holds the opening alone:
        owed 06-10 is 200,000.00, the loan is not retired, and its payoff is
        a FORWARD date.  Read 06-20 the true-up is a fact: owed 0.00, retired.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 6, 20))
            loan = _loan(seed_user, db, name="Trued Later")
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("0.00"),
                anchor_date=date(2026, 6, 15),
            )
            db.session.commit()
            owner = seed_user["user"].id

            before = BalanceContext.build(owner, date(2026, 6, 10))
            assert [r.is_opening for r in before.loan_walk(loan).stream.resets] == [
                True,
            ]
            assert owed(balance_at.balance_at(loan, before, date(2026, 6, 10))) == (
                _PRINCIPAL
            )
            assert balance_at.loan_figures(loan, before).is_retired is False
            assert balance_at.loan_payoff_date(loan, before) > date(2026, 6, 15)

            after = BalanceContext.build(owner, date(2026, 6, 20))
            assert len(after.loan_walk(loan).stream.resets) == 2
            assert owed(balance_at.balance_at(loan, after, date(2026, 6, 20))) == (
                Decimal("0.00")
            )
            assert balance_at.loan_figures(loan, after).is_retired is True

    def test_a_payment_settled_after_the_read_is_not_a_fact_yet(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Two payments on one installment; the earlier-funded one settles late.

        Period 2's payment (due 02-01) settled 01-30; period 1's (also due
        02-01) settled LATE, 02-13.  Read 02-01 the pass has one payment: it
        opens the period, clears 1,000.00 of interest and pays 500.00 down,
        199,500.00 -- what the ledger showed that day.  Read 02-13 both are
        facts in pay-period order: the late one clears the charge (500.00 of
        principal), the other pays 1,500.00 of pure principal: 198,000.00.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 2, 13))
            loan = _loan(seed_user, db, name="Late Settle")
            _settled(seed_user, db, loan, seed_periods[1], date(2026, 2, 1),
                     date(2026, 2, 13))
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     date(2026, 1, 30))
            db.session.commit()
            owner = seed_user["user"].id

            mid = BalanceContext.build(owner, date(2026, 2, 1))
            [only] = mid.loan_walk(loan).settled_splits
            assert (only.interest, only.principal) == (
                Decimal("1000.00"), Decimal("500.00"),
            )
            assert owed(balance_at.balance_at(loan, mid, date(2026, 2, 1))) == (
                Decimal("199500.00")
            )

            later = BalanceContext.build(owner, date(2026, 2, 13))
            first, second = later.loan_walk(loan).settled_splits
            assert (first.interest, first.principal) == (
                Decimal("1000.00"), Decimal("500.00"),
            )
            assert (second.interest, second.principal) == (
                Decimal("0.00"), Decimal("1500.00"),
            )
            assert owed(balance_at.balance_at(loan, later, date(2026, 2, 13))) == (
                Decimal("198000.00")
            )

    def test_a_loan_closing_next_month_projects_from_its_opening(
        self, app, db, seed_user, monkeypatch,
    ):
        """The opening is kept whatever its date: owed 0.00 today, 200,000 on closing."""
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 3, 20))
            loan = create_loan_account(
                seed_user, db.session, name="Closing In April",
                principal=_PRINCIPAL, rate=_RATE, term=360,
                origination_date=date(2026, 4, 15), payment_day=15,
            )
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id, date(2026, 3, 20))

            [opening] = ctx.loan_walk(loan).stream.resets
            assert opening.is_opening and opening.on_date == date(2026, 4, 15)
            assert owed(balance_at.balance_at(loan, ctx, date(2026, 3, 20))) == (
                Decimal("0.00")
            )
            assert owed(balance_at.balance_at(loan, ctx, date(2026, 4, 15))) == (
                _PRINCIPAL
            )
            assert balance_at.loan_figures(loan, ctx).is_retired is False


class TestAPaymentTheReadHasNotSeenIsPlanned:
    """Finding **REC-529**: a payment is a fact of the read or it is in its plan.

    A payment settled after a past-dated read's ``as_of`` was in neither: the
    read's walk holds what settled by its day, and the plan held only the rows
    still Projected.  Every payment the walk leaves out is planned now, at the
    cash it moved, from its due date or the day after the read, whichever is
    later (ruling D1), unless the latest stated balance already covers it
    (ruling R-R72).

    The loan owes $200,000.00 at 6%, so its first month charges $1,000.00.
    """

    def test_a_payment_settled_later_is_planned_at_the_cash_it_moved(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Feb paid on time, March settled 03-03; read 02-15, March is planned.

          Feb: charge 1,000.00 -> principal 500.00 -> 199,500.00 (a fact)
          Mar: charge   997.50 -> principal 502.50 -> 198,997.50 (planned)

        It counts from its own due date, 03-01, and 198,997.50 is what the
        loan owes once March is a fact.  The loan has no recurring payment, so
        its plan is its contract line, and the contract bills no March of its
        own beside the payment: the next installment is April's.  Until
        finding REC-529's fix the contract billed March at its level
        $1,199.10, so the loan read 199,298.40 on 03-01.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 3, 20))
            loan = _loan(seed_user, db, name="Settled Later")
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     date(2026, 2, 1))
            _settled(seed_user, db, loan, seed_periods[4], date(2026, 3, 1),
                     date(2026, 3, 3))
            db.session.commit()
            owner = seed_user["user"].id
            ctx = BalanceContext.build(owner, date(2026, 2, 15))

            assert len(ctx.loan_walk(loan).settled_splits) == 1
            march, april = balance_at.loan_installments(loan, ctx)[:2]
            assert (march.due_date, march.visible_on, march.cash) == (
                date(2026, 3, 1), date(2026, 3, 1), _CASH,
            )
            assert (march.interest, march.principal, march.balance_after) == (
                Decimal("997.50"), Decimal("502.50"), Decimal("198997.50"),
            )
            assert april.due_date == date(2026, 4, 1)
            assert owed(balance_at.balance_at(loan, ctx, date(2026, 2, 28))) == (
                Decimal("199500.00")
            )
            assert owed(balance_at.balance_at(loan, ctx, date(2026, 3, 1))) == (
                Decimal("198997.50")
            )
            after = BalanceContext.build(owner, date(2026, 3, 3))
            assert owed(balance_at.balance_at(loan, after, date(2026, 3, 3))) == (
                Decimal("198997.50")
            )

    def test_a_recurring_payments_later_settled_row_is_planned(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """The finding's own shape: the row answers its occurrence, so nothing estimated it.

        A recurring $1,500.00 payment whose February and March rows are
        written; February settled 02-01 and March 03-03.  Read 02-15, March's
        row answers the 03-01 occurrence, so the estimate skips it, and until
        the fix the plan skipped it too: March's 997.50 stood unpaid and
        April's payment cleared 1,995.00 of interest, growing the debt by
        495.00 to 199,995.00.  Now March is paid (502.50 of principal) and
        April's payment clears its own month alone: 994.99 of interest on
        198,997.50, 505.01 of principal, 198,492.49 left.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 3, 20))
            loan = _loan(seed_user, db, name="Recurring")
            template = make_loan_payment_template(
                db.session, seed_user, loan, "1500.00", derive_from_loan=False,
            )
            for period, settled_on in (
                (seed_periods[2], date(2026, 2, 1)),
                (seed_periods[4], date(2026, 3, 3)),
            ):
                row = generate_transfer_of(template, period)
                transfer_service.update_transfer(
                    row.id, seed_user["user"].id,
                    status_id=ref_cache.status_id(StatusEnum.DONE),
                    side_days=on_both_sides(
                        row.from_account_id, row.to_account_id,
                        SettleDay(
                            day=settled_on, basis=SettledDayBasisEnum.ENTERED,
                        ),
                    ),
                )
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id, date(2026, 2, 15))

            march, april = balance_at.loan_installments(loan, ctx)[:2]
            assert (march.due_date, march.interest, march.principal) == (
                date(2026, 3, 1), Decimal("997.50"), Decimal("502.50"),
            )
            assert (april.due_date, april.interest, april.principal) == (
                date(2026, 4, 1), Decimal("994.99"), Decimal("505.01"),
            )
            assert april.balance_after == Decimal("198492.49")

    def test_an_overdue_one_counts_from_the_day_after_the_read(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """February's payment settled 02-20; read 02-10 it counts from 02-11.

        Nothing is paid by 02-10, so the loan owes its opening that day.  The
        payment is planned for the day after the read (ruling D1), and splits
        on its own installment: 1,000.00 of interest, 500.00 of principal.
        It is the loan's own payment, not an estimate, so the loan has a plan
        of its own on 02-10, when the record holds no payment yet.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 3, 20))
            loan = _loan(seed_user, db, name="Overdue Then Settled")
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     date(2026, 2, 20))
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id, date(2026, 2, 10))

            february = balance_at.loan_installments(loan, ctx)[0]
            assert (february.due_date, february.visible_on) == (
                date(2026, 2, 1), date(2026, 2, 11),
            )
            assert (february.interest, february.principal) == (
                Decimal("1000.00"), Decimal("500.00"),
            )
            assert balance_at.loan_figures(loan, ctx).has_own_plan is True
            assert owed(balance_at.balance_at(loan, ctx, date(2026, 2, 10))) == (
                _PRINCIPAL
            )
            assert owed(balance_at.balance_at(loan, ctx, date(2026, 2, 11))) == (
                Decimal("199500.00")
            )

    def test_one_the_latest_balance_already_covers_is_not_planned(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Ruling R-R72 holds for it as for any planned row: the true-up subsumes it.

        February's payment settled 02-20, and on 02-05 the owner stated
        $190,000.00.  Read 02-10 the statement is the latest fact, and it
        covers everything due by 02-05, so the payment is neither folded nor
        planned: the loan owes 190,000.00 until March, as it does in the
        ledger, which resets at the statement after walking the payment.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 3, 20))
            loan = _loan(seed_user, db, name="Covered")
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     date(2026, 2, 20))
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("190000.00"),
                anchor_date=date(2026, 2, 5),
            )
            db.session.commit()
            owner = seed_user["user"].id

            for read_day in (date(2026, 2, 10), date(2026, 2, 20)):
                ctx = BalanceContext.build(owner, read_day)
                assert balance_at.loan_installments(loan, ctx)[0].due_date == (
                    date(2026, 3, 1)
                ), read_day
                assert owed(
                    balance_at.balance_at(loan, ctx, date(2026, 2, 28))
                ) == Decimal("190000.00"), read_day

    def test_an_installment_closed_at_zero_ahead_of_its_day_is_planned_unpaid(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """March's payment closed at $0.00 on 02-15, TODAY; the loan plans no March cash.

        The one payment a read made today can hold and not have seen: a
        ``$0.00`` close counts from the installment it skips (ruling
        R-BAL139).  Nothing pays March, so its 997.50 joins the debt on 03-01:
        200,497.50.  April's contract installment, $1,199.10, then clears
        1,002.49 of interest (0.5% of 200,497.50) and 196.61 of principal,
        leaving 200,300.89.  Read again on 03-01, when the close is a fact,
        the loan owes the same 200,497.50.  Until finding REC-529's fix the
        contract billed March at $1,199.10 though the owner had closed it.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 2, 15))
            loan = _loan(seed_user, db, name="March Skipped")
            _settled(seed_user, db, loan, seed_periods[2], date(2026, 2, 1),
                     date(2026, 2, 1))
            create_settled_transfer(
                seed_user, db.session, seed_user["account"], loan,
                seed_periods[4], amount=_CASH, settled_amount=Decimal("0.00"),
                settled_on=date(2026, 2, 15), due_date=date(2026, 3, 1),
            )
            db.session.commit()
            owner = seed_user["user"].id
            today = BalanceContext.build(owner, date(2026, 2, 15))

            march, april = balance_at.loan_installments(loan, today)[:2]
            assert (march.due_date, march.cash, march.principal) == (
                date(2026, 3, 1), Decimal("0.00"), Decimal("-997.50"),
            )
            assert (april.due_date, april.cash) == (
                date(2026, 4, 1), Decimal("1199.10"),
            )
            assert (april.interest, april.principal, april.balance_after) == (
                Decimal("1002.49"), Decimal("196.61"), Decimal("200300.89"),
            )
            on_the_day = BalanceContext.build(owner, date(2026, 3, 1))
            for ctx in (today, on_the_day):
                assert owed(
                    balance_at.balance_at(loan, ctx, date(2026, 3, 1))
                ) == Decimal("200497.50")

    def test_every_days_read_reaches_the_balance_the_ledger_reached(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """Four payments, read on each of 112 days: one balance at the end.

        February to May paid $1,500.00 each, settled on, before or after their
        due dates.  Whatever day the loan is read on, each payment is a fact
        of that read or in its plan, once, so the balance on 05-10, when all
        four are facts, is the ledger's: 0.5% a month from 200,000.00 leaves
        199,500.00, 198,997.50, 198,492.49 and 197,984.95.  Until the fix the
        contract's $1,199.10 stood in for each payment a read had not seen.
        """
        with app.app_context():
            end = date(2026, 5, 10)
            freeze_today(monkeypatch, end)
            loan = _loan(seed_user, db, name="Read Every Day")
            for period, due, settled_on in (
                (seed_periods[2], date(2026, 2, 1), date(2026, 2, 4)),
                (seed_periods[4], date(2026, 3, 1), date(2026, 3, 1)),
                (seed_periods[6], date(2026, 4, 1), date(2026, 3, 27)),
                (seed_periods[8], date(2026, 5, 1), date(2026, 5, 6)),
            ):
                _settled(seed_user, db, loan, period, due, settled_on)
            db.session.commit()
            owner = seed_user["user"].id
            first = date(2026, 1, 19)
            days = [
                first + timedelta(days=offset)
                for offset in range((end - first).days + 1)
            ]
            assert len(days) == 112

            read = {
                day: owed(balance_at.balance_at(
                    loan, BalanceContext.build(owner, day), end,
                ))
                for day in days
            }

            assert set(read.values()) == {Decimal("197984.95")}, read
