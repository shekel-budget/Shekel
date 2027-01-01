"""Into a loan, TRANSFER asks which month it pays (ruling#5265).

task#5272 of step#5047.  The ruling's own made-up figures, moved into the
seeded paychecks: a loan at 6% due on the 22nd, January's payment made, so it
owes $20,000.00, and $400.00 leaving Checking for the lender on February 19.
As February's payment it is due February 22, pays February's $100.00 interest
and leaves $19,700.00 owed; as extra toward principal it is due on the bank's
day, all of it comes off, $19,600.00 is owed, and February is still owed.

The loan is $20,300.00 from December 22: January 22 charges a month's
interest on it, 20,300.00 * 0.06 / 12 = 101.50, so January's $401.50 pays
101.50 of interest and 300.00 of principal, and the loan owes
20,300.00 - 300.00 = 20,000.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transfer import Transfer
from app.services import loan_ledger
from app.services.balance_at import BalanceContext
from app.services.balance_at._plan import loan_plan
from app.services.statement_match import (
    LoanMonthAnswer,
    LoanMonthQuestion,
    loan_month_question,
)
from tests._made_transfers import a_savings, a_transfer_line, make_transfer, transfers_of
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    create_transfer,
    LoanSpec,
)

from ._helpers import nothing_written

#: The loan's day of the month, and the months the cases name.
PAYMENT_DAY = 22
JANUARY = date(2026, 1, 22)
FEBRUARY = date(2026, 2, 22)
MARCH = date(2026, 3, 22)

#: The day the bank shows the $400.00 leaving Checking: before February's
#: due day, in the paycheck of February 13 to 26.
BANK_DAY = date(2026, 2, 19)

#: What the bank moved.
PAID = Decimal("400.00")

#: What the loan owes once January is paid (the module docstring's sum).
OWED = Decimal("20000.00")


def _a_loan(seed_user, seed_periods, *, origination=date(2025, 12, 22)):
    """Return the $20,300.00 car loan at 6%, due the 22nd, its January paid.

    January's $401.50 is a transfer from Checking, due and settled on
    January 22, in the paycheck of January 16 to 29.  More than the pairing
    window from :data:`BANK_DAY`, so TRANSFER does not ask about it.
    """
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Car Loan", principal=Decimal("20300.00"), rate=Decimal("0.06000"), term=60,
            origination_date=origination, payment_day=PAYMENT_DAY,
        ),
    )
    if origination < JANUARY:
        create_settled_transfer(
            seed_user, seed_user["account"], loan, seed_periods[1],
            amount=Decimal("401.50"), settled_on=JANUARY, due_date=JANUARY,
        )
    db.session.commit()
    return loan


def _line(seed_user, posted_on=BANK_DAY):
    """Stage $400.00 leaving Checking on *posted_on*."""
    line = a_transfer_line(seed_user, amount=str(-PAID), posted_on=posted_on)
    db.session.commit()
    return line


def _press(seed_user, line, loan, answer):
    """Press TRANSFER on *line* naming *loan*, answering *answer*, and commit."""
    made = make_transfer(seed_user, line, loan, loan_month=answer)
    db.session.commit()
    db.session.expire_all()
    return made


def _payment_split(seed_user, loan, due_date):
    """Return the loan walk's outcome for its recorded payment due *due_date*."""
    walk = loan_ledger.walk_loan_ledger(loan.id, seed_user["scenario"].id)
    (outcome,) = [
        outcome for outcome in walk.settled_splits
        if outcome.due_date == due_date
    ]
    return outcome


def _estimated_dues(seed_user, loan, as_of=BANK_DAY):
    """Return the due dates the loan's forward plan estimates from its contract, read on
    *as_of*.
    """
    plan = loan_plan(
        loan,
        BalanceContext(
            user_id=seed_user["user"].id, scenario=seed_user["scenario"],
            as_of=as_of,
        ),
    )
    return [payment.due_date for payment in plan.payments if payment.is_estimated]


class TestTheQuestion:
    """The month offered is the one the loan's record has not reached."""

    def test_after_januarys_payment_february_is_unpaid_and_extra_is_offered(
        self, seed_user, seed_periods,
    ):
        """The record's latest fact is January 22, so February 22 is unpaid.

        February 19 comes before February 22, so extra toward principal is
        offered beside it.
        """
        loan = _a_loan(seed_user, seed_periods)

        question = loan_month_question(loan, BANK_DAY, seed_user["scenario"].id)

        assert question == LoanMonthQuestion(
            loan_name="Car Loan", unpaid=FEBRUARY, extra_offered=True,
        )

    @pytest.mark.parametrize("bank_day", [FEBRUARY, date(2026, 2, 24)])
    def test_on_or_after_the_unpaid_due_day_extra_is_not_offered(
        self, seed_user, seed_periods, bank_day,
    ):
        """On February 22 or later the money pays February whatever it is called."""
        loan = _a_loan(seed_user, seed_periods)

        question = loan_month_question(loan, bank_day, seed_user["scenario"].id)

        assert (question.unpaid, question.extra_offered) == (FEBRUARY, False)

    @pytest.mark.usefixtures("seed_periods")
    def test_an_account_that_is_no_loan_asks_nothing(self, seed_user):
        """Savings has no installments, so there is no month to ask about."""
        savings = a_savings(seed_user)

        assert loan_month_question(
            savings, BANK_DAY, seed_user["scenario"].id,
        ) is None


class TestTheMonthItPays:
    """February's payment: due February 22, it pays February's interest."""

    def test_it_is_due_on_the_installment_in_the_bank_days_paycheck(self, seed_user, seed_periods):
        """Two dates: the paycheck holding February 19, and due February 22."""
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)

        made = _press(seed_user, line, loan, LoanMonthAnswer(FEBRUARY))

        transfer = db.session.get(Transfer, made.transfer_id)
        assert transfer.due_date == FEBRUARY
        assert transfer.pay_period_id == seed_periods[3].id
        assert made.posts_on == BANK_DAY

    def test_the_walk_pays_februarys_interest_and_the_loan_owes_19700(
        self, seed_user, seed_periods,
    ):
        """20,000.00 * 0.06 / 12 = 100.00 interest; 400.00 - 100.00 = 300.00 principal.

        The loan then owes 20,000.00 - 300.00 = 19,700.00.
        """
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)

        _press(seed_user, line, loan, LoanMonthAnswer(FEBRUARY))

        outcome = _payment_split(seed_user, loan, FEBRUARY)
        assert outcome.interest == Decimal("100.00")
        assert outcome.principal == Decimal("300.00")
        assert outcome.balance_after == Decimal("19700.00")

    def test_the_forward_plan_no_longer_estimates_february(self, seed_user, seed_periods):
        """February is paid, so the contract's estimate starts at March 22."""
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)
        assert _estimated_dues(seed_user, loan)[0] == FEBRUARY

        _press(seed_user, line, loan, LoanMonthAnswer(FEBRUARY))

        assert _estimated_dues(seed_user, loan)[0] == MARCH

    def test_overdue_the_month_is_the_one_answer_and_it_pays_it(self, seed_user, seed_periods):
        """$400.00 on February 24, February unpaid: it pays February's 100.00.

        Charged February 22 on 20,000.00: 100.00 interest, 300.00 principal,
        19,700.00 owed, as on the 19th.
        """
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user, posted_on=date(2026, 2, 24))

        made = _press(seed_user, line, loan, LoanMonthAnswer(FEBRUARY))

        outcome = _payment_split(seed_user, loan, FEBRUARY)
        assert (outcome.interest, outcome.principal, outcome.balance_after) == (
            Decimal("100.00"), Decimal("300.00"), Decimal("19700.00"),
        )
        assert made.posts_on == date(2026, 2, 24)


class TestExtraTowardPrincipal:
    """Extra toward principal: due on the bank's day, all of it comes off."""

    def test_it_is_due_on_the_banks_day(self, seed_user, seed_periods):
        """Due February 19, inside January's interval."""
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)

        made = _press(seed_user, line, loan, LoanMonthAnswer(None))

        (_, transfer) = transfers_of(seed_user)
        assert transfer.id == made.transfer_id
        assert transfer.due_date == BANK_DAY

    def test_the_walk_takes_all_400_off_and_the_loan_owes_19600(self, seed_user, seed_periods):
        """January's payment cleared January's charge, so nothing stands on the 19th.

        0.00 interest, 400.00 principal: 20,000.00 - 400.00 = 19,600.00.
        """
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)

        _press(seed_user, line, loan, LoanMonthAnswer(None))

        outcome = _payment_split(seed_user, loan, BANK_DAY)
        assert outcome.interest == Decimal("0.00")
        assert outcome.principal == Decimal("400.00")
        assert outcome.balance_after == Decimal("19600.00")

    def test_the_forward_plan_still_estimates_february(self, seed_user, seed_periods):
        """February is still owed: the contract's estimate starts there."""
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)

        _press(seed_user, line, loan, LoanMonthAnswer(None))

        assert _estimated_dues(seed_user, loan)[:2] == [FEBRUARY, MARCH]


class TestWhatItRefuses:
    """Each refusal fires before anything is written."""

    def _refused(self, seed_user, line, other, answer, match):
        """Press, assert the refusal, and that nothing new was written."""
        before = len(transfers_of(seed_user))
        with pytest.raises(ValidationError, match=match):
            make_transfer(seed_user, line, other, loan_month=answer)
        db.session.rollback()
        assert len(transfers_of(seed_user)) == before

    def test_a_payment_into_a_loan_that_says_no_month_is_refused(self, seed_user, seed_periods):
        """The question names both choices: February's payment, or extra."""
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)

        self._refused(
            seed_user, line, loan, None,
            "Car Loan is a loan, so this payment has to say which month it "
            "pays: its payment due 2026-02-22, which is unpaid, or extra "
            "toward principal",
        )

    @pytest.mark.parametrize("paycheck", [3, 4], ids=["the lines own", "the next"])
    def test_a_planned_payment_is_asked_about_before_the_month(
        self, seed_user, seed_periods, paycheck,
    ):
        """ADD's question first: February's $531.94 is planned and not yet paid.

        In the line's own paycheck, or in the next one, which opens on
        February 27, eight days after the file's newest line (step#5198).
        Unasked, both left Checking: 531.94 + 400.00 = $931.94.  The press
        answers no month either, and the refusal is about the planned payment
        the line could be, not about the month.
        """
        loan = _a_loan(seed_user, seed_periods)
        create_transfer(
            seed_user, seed_user["account"], loan, seed_periods[paycheck],
            amount=Decimal("531.94"), due_date=FEBRUARY,
        )
        db.session.commit()
        line = _line(seed_user)

        self._refused(
            seed_user, line, loan, None,
            r"it could be the \$531\.94 item you already have",
        )

    def test_extra_on_or_after_the_unpaid_due_day_is_refused(self, seed_user, seed_periods):
        """On February 24 with February unpaid, the money pays February first."""
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user, posted_on=date(2026, 2, 24))

        self._refused(
            seed_user, line, loan, LoanMonthAnswer(None),
            "cannot go to principal alone",
        )

    @pytest.mark.parametrize("answered", [JANUARY, MARCH])
    def test_a_month_that_is_not_the_unpaid_one_is_refused(
        self, seed_user, seed_periods, answered,
    ):
        """The page answered for a month the loan does not call unpaid now."""
        loan = _a_loan(seed_user, seed_periods)
        line = _line(seed_user)

        self._refused(
            seed_user, line, loan, LoanMonthAnswer(answered),
            "unpaid payment is the one due 2026-02-22, not "
            f"{answered.isoformat()}",
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_month_answered_for_an_account_that_is_no_loan_is_refused(self, seed_user):
        """Savings has no months; an answer naming one is a page out of step."""
        savings = a_savings(seed_user)
        line = _line(seed_user)

        self._refused(
            seed_user, line, savings, LoanMonthAnswer(FEBRUARY),
            "Rainy Day is not a loan",
        )
        assert nothing_written(seed_user)

    def test_a_payment_on_the_loans_origination_stays_refused(self, seed_user, seed_periods):
        """A loan from February 19 owes nothing before then: its books open that day.

        The month answered is its first installment, March 22, and the press
        is refused all the same, by the loan's books, before the month is
        asked.
        """
        loan = _a_loan(seed_user, seed_periods, origination=BANK_DAY)
        line = _line(seed_user)

        self._refused(
            seed_user, line, loan, LoanMonthAnswer(MARCH),
            "Car Loan's books open on 2026-02-19",
        )
        assert nothing_written(seed_user)
