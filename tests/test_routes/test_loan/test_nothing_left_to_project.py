"""What the loan's pages say when no payment is left to project for it.

task#4953, the adversarial review's finding on step#1249.  A loan still
owing after its term's last installment has no bill left: that is the contract's
own answer, and the app invents no payment for it.  The pages explained the empty
plan as something it was not: the schedule and the chart said the loan was paid
off, and the target-date answer blamed the date.  Each says why now, through one
partial (``loan/_nothing_projected.html``).

The loan is $20,000.00 at 6% over 36 months, read on the package's frozen today,
2026-03-20.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import AcctTypeEnum
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    insert_trueup_event,
    loan_params_for,
    LoanSpec,
    make_loan_payment_template,
    state_end,
)

_PAST_TERM = "This loan is past its last scheduled payment and still owes {owed}."
_UNPLANNED = "This loan still owes {owed}, and no payments are planned for it."

#: What these pages said of a loan that owes: each is untrue of one.
_UNTRUE = (
    "paid off",
    "may be in the past or too soon",
    "Never, at this extra",
)


def _loan(seed_user, db, originated):
    """The module's loan, originated on *originated* with nothing recurring."""
    return create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Note", principal=Decimal("20000.00"), rate=Decimal("0.06"), term=36,
            origination_date=originated, payment_day=1, account_type=AcctTypeEnum.MORTGAGE,
        ),
    )


def _state_balance(db, account, owed, on_date):
    """Record *owed* as the lender's balance on *on_date*."""
    insert_trueup_event(
        loan_params_for(db.session, account.id), Decimal(owed), on_date,
    )
    db.session.commit()


def _past_term(seed_user, db):
    """A loan whose last bill was Jan 1, 2023, stated owing $5,000.00 on Feb 1, 2026."""
    account = _loan(seed_user, db, date(2020, 1, 1))
    _state_balance(db, account, "5000.00", date(2026, 2, 1))
    return account


def _page(auth_client, account, path=""):
    """GET a page of *account*'s loan, its whitespace collapsed."""
    resp = auth_client.get(f"/accounts/{account.id}/loan{path}")
    assert resp.status_code == 200
    return " ".join(resp.data.decode().split())


def _lever(auth_client, account, **form):
    """POST the payoff calculator for *account*, its whitespace collapsed."""
    resp = auth_client.post(f"/accounts/{account.id}/loan/payoff", data=form)
    assert resp.status_code == 200
    return " ".join(resp.data.decode().split())


def _every_lever(auth_client, account):
    """The extra-payment answer, then the target-date one for a near and a far day."""
    return [
        _lever(auth_client, account, mode="extra_payment", extra_monthly="100.00"),
        _lever(auth_client, account, mode="target_date", target_date="2027-06-15"),
        _lever(auth_client, account, mode="target_date", target_date="2090-03-01"),
    ]


def _assert_says(html, sentence):
    """Assert *html* holds *sentence* and none of the untrue ones."""
    assert sentence in html
    for untrue in _UNTRUE:
        assert untrue not in html


@pytest.mark.usefixtures("seed_periods")
class TestALoanPastItsTerm:
    """Still owing after the last scheduled payment, with nothing recurring."""

    def test_every_page_says_it_is_past_its_last_scheduled_payment(
        self, auth_client, seed_user, db,
    ):
        """The chart, the schedule and all three calculator answers give the reason."""
        account = _past_term(seed_user, db)
        says = _PAST_TERM.format(owed="$5,000.00")

        for html in [
            _page(auth_client, account),
            _page(auth_client, account, "/schedule"),
            *_every_lever(auth_client, account),
        ]:
            _assert_says(html, says)

    def test_a_short_payment_on_the_last_installment_leaves_the_same_answer(
        self, auth_client, seed_user, db, seed_periods,
    ):
        """A loan WITH a recorded payment gives it too: the plan-aware answer's arm.

        The term's last installment is Mar 1, 2026, and the balance is stated
        as $900.00 on Feb 15.  $300.00 settled Mar 1: $4.50 of it is interest
        (900.00 x 0.06 / 12), so $604.50 is left and the record has reached
        the last installment.  The schedule lists the recorded payment, so it
        has nothing to explain.
        """
        account = _loan(seed_user, db, date(2023, 3, 1))
        _state_balance(db, account, "900.00", date(2026, 2, 15))
        create_settled_transfer(
            seed_user, db.session, seed_user["account"], account,
            next(p for p in reversed(seed_periods)
                 if p.start_date <= date(2026, 3, 1)),
            amount=Decimal("300.00"),
            settled_on=date(2026, 3, 1), due_date=date(2026, 3, 1),
        )
        db.session.commit()

        for html in _every_lever(auth_client, account):
            _assert_says(html, _PAST_TERM.format(owed="$604.50"))
        schedule = _page(auth_client, account, "/schedule")
        assert "$604.50" in schedule
        assert "No schedule to display" not in schedule

    def test_a_recurring_payment_still_pays_it_down(
        self, auth_client, seed_user, db,
    ):
        """With a recurring payment the levers answer, and the chart tells the truth.

        The payment clears the loan past its term, so there is a plan to
        answer from.  Nothing is recorded and the contract bills nothing, so
        there is still no line to chart: the reason is the same sentence, and
        not that the loan is paid off.
        """
        account = _past_term(seed_user, db)
        make_loan_payment_template(db.session, seed_user, account)
        db.session.commit()

        _assert_says(
            _page(auth_client, account), _PAST_TERM.format(owed="$5,000.00"),
        )
        extra, _near, far = _every_lever(auth_client, account)
        assert "Interest Saved" in extra
        assert "already pays this loan off by the target date" in far
        for html in (extra, far):
            assert "past its last scheduled payment" not in html


@pytest.mark.usefixtures("seed_periods")
class TestTheOtherEmptyPlans:
    """The two other ways a loan's plan holds no payment, each given its own reason."""

    def test_a_loan_whose_recurring_payment_has_ended(
        self, auth_client, seed_user, db,
    ):
        """Mid-term, with a recurring payment that ended: no payments are planned.

        The payment's authored end is Feb 1, 2026 and the balance is stated
        after it, so the plan is empty while the contract still bills.  The
        loan is not past its term and the target date is not the trouble.
        """
        account = _loan(seed_user, db, date(2026, 1, 1))
        template = make_loan_payment_template(db.session, seed_user, account)
        state_end(template.recurrence_rule, end_date=date(2026, 2, 1))
        _state_balance(db, account, "19000.00", date(2026, 2, 15))
        says = _UNPLANNED.format(owed="$19,000.00")

        for html in [
            _page(auth_client, account, "/schedule"),
            *_every_lever(auth_client, account),
        ]:
            _assert_says(html, says)

    def test_a_paid_off_loan(self, auth_client, seed_user, db):
        """A loan stated at $0.00 is the one the pages call paid off."""
        account = _loan(seed_user, db, date(2026, 1, 1))
        _state_balance(db, account, "0.00", date(2026, 2, 1))

        page = _page(auth_client, account)
        assert "No balance to chart. This loan is paid off." in page
        schedule = _page(auth_client, account, "/schedule")
        assert "No schedule to display. This loan is paid off." in schedule
        for html in (page, schedule):
            assert "still owes" not in html
