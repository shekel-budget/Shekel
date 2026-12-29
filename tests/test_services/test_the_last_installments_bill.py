"""A loan's LAST installment bills what closes the loan on its record (ruling#3980).

Plan step recurrence:R16-f, finding **REC-517**.  The derive arm billed the
rate period's level payment on every installment, the term's last included,
so a loan priced in derive mode was a cent or so short at maturity and needed
a further installment that refunded nearly all of itself.  The last
installment bills :func:`app.services.loan_ledger.closing_cash` now: the
contract line over the record's facts dated before it, whose closing payment
pays the running balance and every charge standing.

Two tiers here: the producer over hand-stated streams
(:class:`TestTheClosingPaymentOnTheRecord`), and the amount model's derive
arm over a stored loan (:class:`TestTheDeriveArmBillsIt`).

The loan in both is ruling#4029's: $3,000.00 at 5% over three months
from 2026-01-15, due the 15th, level payment $1,008.34, accruing one twelfth
of the annual rate a month.  Unpaid but for the contract, its installments
run 3,000.00 -> 2,004.16 (12.50 interest) -> 1,004.17 (8.35) and the last
bills 1,004.17 + 1,004.17 x 0.05 / 12 = 1,004.17 + 4.18 = $1,008.35.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import derive_cash
from app.services.loan_ledger import (
    LoanCalendar,
    LoanCashEvent,
    LoanEventStream,
    LoanResetEvent,
    closing_cash,
    with_contract_charges,
)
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
from tests.oracles.loan_monthly_composition import rate_period

_ORIGINATION = date(2026, 1, 15)
_LAST = date(2026, 4, 15)
_NO_EXTRA = Decimal("0.00")


def _calendar() -> LoanCalendar:
    """The loan's terms: $3,000.00 at 5% over three months, escrowing nothing."""
    return LoanCalendar(
        origination_date=_ORIGINATION,
        payment_day=15,
        term_months=3,
        periods=[rate_period(Decimal("0.05"), period_pi=Decimal("1008.34"))],
        escrow_lines=(),
    )


def _record(
    *,
    payments: tuple[tuple[date, str], ...] = (),
    true_ups: tuple[tuple[date, str], ...] = (),
) -> LoanEventStream:
    """The loan's recorded stream: its opening, *payments* settled and *true_ups*."""
    calendar = _calendar()
    return with_contract_charges(
        LoanEventStream(
            charges=(),
            payments=[
                LoanCashEvent(
                    on_date=on_date, cash=Decimal(cash), source=None,
                    visible_on=on_date,
                )
                for on_date, cash in payments
            ],
            resets=[
                LoanResetEvent(
                    on_date=_ORIGINATION, balance=Decimal("3000.00"),
                    source=None, is_opening=True, is_tracking_start=False,
                ),
                *(
                    LoanResetEvent(
                        on_date=on_date, balance=Decimal(balance), source=None,
                        is_opening=False, is_tracking_start=False,
                    )
                    for on_date, balance in true_ups
                ),
            ],
        ),
        calendar,
    )


class TestTheClosingPaymentOnTheRecord:
    """:func:`~app.services.loan_ledger.closing_cash` over a hand-stated record."""

    def test_a_record_of_its_opening_alone_bills_the_contracts_residual(self):
        """Nothing recorded but the opening: $1,008.35, not the level $1,008.34."""
        assert closing_cash(_record(), _NO_EXTRA) == Decimal("1008.35")

    def test_a_settled_overpayment_lowers_the_bill(self):
        """$1,508.34 settled for Feb 15: Mar 15 billed as the contract bills it, Apr 15 $504.18.

        Feb 15: 12.50 interest, 1,495.84 principal, 1,504.16 owed.  Mar 15 at
        the level payment: 1,504.16 x 0.05 / 12 = 6.27 interest, 1,002.07
        principal, 502.09 owed.  Apr 15: 502.09 x 0.05 / 12 = 2.09, so the
        bill is 502.09 + 2.09 = $504.18.
        """
        assert closing_cash(
            _record(payments=((date(2026, 2, 15), "1508.34"),)),
            _NO_EXTRA,
        ) == Decimal("504.18")

    def test_a_true_up_before_it_is_billed_as_the_balloon(self):
        """A Mar 20 true-up to $1,500.00, nothing paid: Apr 15 bills $1,506.25.

        The true-up clears the two installments standing (ruling R-R72 part
        (2)) and the record's last fact is Mar 20, so Apr 15 is the only
        installment left: 1,500.00 x 0.05 / 12 = 6.25 interest on the balance
        it states, so the bill is 1,500.00 + 6.25 = $1,506.25.
        """
        assert closing_cash(
            _record(true_ups=((date(2026, 3, 20), "1500.00"),)),
            _NO_EXTRA,
        ) == Decimal("1506.25")

    def test_nothing_dated_on_the_last_installment_is_read(self):
        """A payment due Apr 15 is not part of the record its own price is read on.

        Feb 15 and Mar 15 paid at the level payment leave 1,004.17 owed, so
        the bill is $1,008.35 whether or not a payment for Apr 15 itself has
        settled, and whatever it moved: a price never reads itself.
        """
        paid = ((date(2026, 2, 15), "1008.34"), (date(2026, 3, 15), "1008.34"))
        assert closing_cash(_record(payments=paid), _NO_EXTRA) == Decimal("1008.35")
        assert closing_cash(
            _record(payments=(*paid, (_LAST, "50.00"))),
            _NO_EXTRA,
        ) == Decimal("1008.35")

    @pytest.mark.parametrize("stated_on", [
        pytest.param(_LAST, id="on_the_last_installment"),
        pytest.param(date(2026, 4, 20), id="after_it"),
    ])
    def test_a_balance_stated_on_the_last_installment_or_after_is_not_read(
        self, stated_on,
    ):
        """$900.00 stated on Apr 15, or on Apr 20: Apr 15 still bills $1,008.35.

        What the lender states once the bill is due is in the bill's own
        future, so it does not move what was billed.  Read, it would put the
        record's last event at or past the term, leaving the contract no
        closing payment and the bill $0.00.
        """
        assert closing_cash(
            _record(true_ups=((stated_on, "900.00"),)), _NO_EXTRA,
        ) == Decimal("1008.35")

    def test_a_loan_the_record_paid_off_bills_nothing(self):
        """$3,012.50 settled for Feb 15 clears it, so the last installment bills $0.00.

        3,000.00 + 12.50 interest is the whole of what Feb 15 owes, so the
        contract has no installment left to bill: the line ends with the
        record and never reaches Apr 15's closing payment (finding REC-539).
        """
        assert closing_cash(
            _record(payments=((date(2026, 2, 15), "3012.50"),)),
            _NO_EXTRA,
        ) == Decimal("0.00")

    def test_a_loan_an_earlier_installment_clears_bills_nothing(self):
        """$2,500.00 settled for Feb 15: Mar 15 clears it, so Apr 15 bills $0.00.

        Feb 15: $12.50 of interest, so 2,500.00 - 12.50 = $2,487.50 of
        principal leaves $512.50.  Mar 15's $1,008.34 faces 512.50 x 0.05 / 12
        = $2.14 and pays the $512.50: the line ends there, a month before the
        installment that would have closed the loan, with the record itself
        still owing.
        """
        assert closing_cash(
            _record(payments=((date(2026, 2, 15), "2500.00"),)),
            _NO_EXTRA,
        ) == Decimal("0.00")

    def test_a_standing_extra_joins_only_the_bills_still_to_come(self):
        """$1,008.34 settled for Feb 15, then $100.00 extra: Apr 15 bills $907.94.

        The settled payment is what it moved, whatever the extra is now: Feb
        15 leaves 2,004.16.  Mar 15 bills $1,108.34, 8.35 of it interest, so
        1,099.99 of principal leaves 904.17, and Apr 15 bills 904.17 + 3.77.
        """
        assert closing_cash(
            _record(payments=((date(2026, 2, 15), "1008.34"),)),
            Decimal("100.00"),
        ) == Decimal("907.94")

    def test_a_standing_extra_that_clears_the_loan_first_leaves_no_bill(self):
        """$600.00 extra: Feb 15 and Mar 15 clear it, so Apr 15 bills $0.00.

        Each bills 1,608.34.  Feb 15 leaves 3,000.00 - 1,595.84 = 1,404.16,
        and Mar 15 owes that and 5.85 of interest, less than it bills.
        """
        assert closing_cash(_record(), Decimal("600.00")) == Decimal("0.00")


class TestTheDeriveArmBillsIt:
    """The amount model's derive arm over a stored loan (``cash_ledger.derive_cash``)."""

    def _loan(self, seed_user):
        """The stored $3,000.00 loan."""
        return create_loan_account(
            seed_user, db.session,
            LoanSpec(
                name="Three Installments", principal=Decimal("3000.00"), rate=Decimal("0.05000"),
                term=3, origination_date=_ORIGINATION, payment_day=15,
            ),
        )

    def _price(self, seed_user, loan, due, extra=Decimal("0.00")):
        """A derive-mode payment's cash for the installment due *due*."""
        return derive_cash(
            BalanceContext.build(seed_user["user"].id).amounts(),
            due, due, loan.id, extra,
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_the_last_installment_bills_what_the_standing_extra_leaves(
        self, app, seed_user, monkeypatch,
    ):
        """A $100.00 standing extra joins Mar 15's bill, and Apr 15's closes what is left.

        Feb 15 and Mar 15 each bill 1,008.34 + 100.00 = $1,108.34.
        ruling#3980 prices the last bill with each payment before it "paid as
        billed", the extra with it: Feb 15 pays 12.50 of interest and
        1,095.84 of principal, leaving 1,904.16; Mar 15 pays 7.93 and
        1,100.41, leaving 803.75; Apr 15 owes 3.35 more, so it bills $807.10.
        No extra joins it: that would be cash the loan refunds.
        """
        freeze_today(monkeypatch, date(2026, 2, 1))
        with app.app_context():
            loan = self._loan(seed_user)
            db.session.commit()
            extra = Decimal("100.00")
            assert self._price(
                seed_user, loan, date(2026, 3, 15), extra,
            ) == Decimal("1108.34")
            assert self._price(seed_user, loan, _LAST, extra) == Decimal("807.10")

    def test_a_settled_payment_moves_the_last_bill(
        self, app, seed_user, seed_periods, monkeypatch,
    ):
        """$1,508.34 settled for Feb 15: the last installment bills $504.18.

        The figures of :meth:`TestTheClosingPaymentOnTheRecord
        .test_a_settled_overpayment_lowers_the_bill`, read off the stored
        loan's record: the settled payment's stored figure, never a price.
        """
        freeze_today(monkeypatch, date(2026, 3, 1))
        with app.app_context():
            loan = self._loan(seed_user)
            # seed_periods[3] opens 2026-02-13, the paycheck the Feb 15
            # installment is paid from.
            create_settled_transfer(
                seed_user, seed_user["account"], loan,
                seed_periods[3], amount=Decimal("1508.34"),
                settled_on=seed_periods[3].start_date,
                due_date=date(2026, 2, 15),
            )
            db.session.commit()
            assert self._price(seed_user, loan, _LAST) == Decimal("504.18")

    @pytest.mark.usefixtures("seed_periods")
    def test_the_last_bill_carries_its_installments_escrow(self, app, seed_user, monkeypatch):
        """$1,200.00 a year of escrow: every installment carries $100.00, the last too.

        Each earlier installment billed as the contract bills it pays its
        $100.00 of escrow and the same P&I as before, so the balance path is
        unchanged, and the last bills 1,008.35 + 100.00 = $1,108.35.
        """
        freeze_today(monkeypatch, date(2026, 2, 1))
        with app.app_context():
            loan = self._loan(seed_user)
            add_escrow_line(db.session, loan.id, "Taxes", Decimal("1200.00"))
            db.session.commit()
            assert self._price(seed_user, loan, _LAST) == Decimal("1108.35")


class TestThePayersForecast:
    """What the closing bill takes from the account that pays the loan."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_loan_behind_with_a_standing_extra_is_not_billed_twice(
        self, app, seed_user, monkeypatch,
    ):
        """$12,000.00 still owed on Mar 18, $150.00 extra: Jan 1 bills $1,698.77, none refunded.

        $12,000.00 at 6% over twelve months from Jan 1, 2026 levels at
        $1,032.80, so Apr 1 to Dec 1 bill $1,182.80 nine times and leave
        $1,690.32, whose January interest is 8.45.  Billed as though no extra
        came first it was $3,082.99, of which the loan side refunded
        $1,384.22 that checking never got back.
        """
        freeze_today(monkeypatch, date(2026, 3, 20))
        with app.app_context():
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Behind", principal=Decimal("12000.00"), rate=Decimal("0.06000"), term=12,
                    origination_date=date(2026, 1, 1), payment_day=1,
                ),
            )
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("12000.00"),
                anchor_date=date(2026, 3, 18),
            )
            make_loan_payment_template(
                db.session, seed_user, loan, extra_principal="150.00",
            )
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id)

            last = balance_at.loan_installments(loan, ctx)[-1]
            before, after = (
                balance_at.balance_at(seed_user["account"], ctx, day)
                for day in (date(2026, 12, 20), date(2027, 2, 20))
            )

        assert (last.due_date, last.cash, last.excess, last.balance_after) == (
            date(2027, 1, 1), Decimal("1698.77"), Decimal("0.00"),
            Decimal("0.00"),
        )
        assert before - after == Decimal("1698.77")
