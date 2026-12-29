"""
Shekel Budget App -- a transfer moved onto a loan from a later day pays the loan from then

Step#5218, its task#7044 (a Decision on the card).  A loan states the due dates of its own
payment, and the amount of one that follows it.  A transfer moved onto the loan from Mar 1 still
goes to Savings until then, so what it pays before keeps its day and its amount.  Before,
January's and February's moved to the loan's day; and once the payment followed the loan the
grid could not price them and did not open.

Paydays are every second Friday from Nov 28, 2025.  The transfer is $300.00 from Checking to
Savings on the 5th from Dec 5.  The loan is $10,000.00 over 60 months, its payment due on the
15th.  Every save is made on Dec 10 and posts what its page renders.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.account import Account
from app.services.balance_at import BalanceContext
from app.services.obligations_aggregator import todays_price
from tests._definition_edits import post_edit, save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import every_row_of, price_read_at, recurring_item
from tests._test_helpers import (
    create_account_of_type,
    create_loan_account,
    LoanSpec,
    rebuild_calendar,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests._cadences import ShapeCadence
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_transfer_move_asks_about_rows_changed_by_hand import _said
from tests.test_routes.test_what_a_loans_start_leaves_alone import _set_payment_day

_NOV_28 = date(2025, 11, 28)
_DEC_5 = date(2025, 12, 5)
_DEC_10 = date(2025, 12, 10)
_JAN_5 = date(2026, 1, 5)
_FEB_5 = date(2026, 2, 5)
_MAR_10 = date(2026, 3, 10)
_MAR_15 = date(2026, 3, 15)
_FROM_MAR_1 = {"effective_from": "2026-03-01"}
_TO_SAVINGS = [(_DEC_5, "Savings"), (_JAN_5, "Savings"), (_FEB_5, "Savings")]
_STATED = Decimal("300.00")
#: What the loan asks each month: 10000.00 * r / (1 - (1 + r) ** -60), r = 0.05 / 12.
_CONTRACT = Decimal("188.71")


@pytest.fixture(name="loan")
def _loan(seed_user):
    """The loan, taken out on Nov 28."""
    rebuild_calendar(seed_user["user"].id, _NOV_28, 14, 14)
    return create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Car loan", principal=Decimal("10000.00"), term=60, origination_date=_NOV_28,
            payment_day=15,
        ),
    )


@pytest.fixture(name="transfer")
def _transfer(auth_client, seed_user, loan):
    """The transfer, moved onto the loan from Mar 1.  Today is Dec 10."""
    transfer = recurring_item(seed_user, "transfer", MONTHLY, _DEC_5, "300.00")
    with signed_in_on(auth_client, _DEC_10):
        save_edit(auth_client, transfer, to_account_id=str(loan.id), **_FROM_MAR_1)
        yield transfer


def _into_the_loan(*days):
    """What :func:`_due` answers for payments into the loan on *days*."""
    return [(day, "Car loan") for day in days]


def _in_order(transfer):
    """The transfer's rows, the earliest due first."""
    return sorted(every_row_of(transfer).values(), key=lambda row: row.due_date)


def _due(transfer):
    """When each of the transfer's rows is due, and the account it goes to."""
    return [(row.due_date, row.to_account.name) for row in _in_order(transfer)]


def _priced(transfer):
    """What each of the transfer's rows is worth on Dec 10, the earliest due first."""
    return [price_read_at(row, _DEC_10) for row in _in_order(transfer)]


def _press(client, loan, transfer, door, **typed):
    """Press one of the loan page's controls on *transfer*."""
    response = client.post(
        f"/accounts/{loan.id}/loan/payments/{transfer.id}/{door}", data=typed,
        follow_redirects=True,
    )
    assert response.status_code == 200
    db.session.expire_all()


class TestItsDates:
    """The loan's day from its first payment, and the transfer's own before."""

    def test_what_goes_to_savings_keeps_its_day(self, transfer):
        """Feb 5 is the last into Savings, and Mar 15 the first into the loan."""
        assert _due(transfer) == _TO_SAVINGS + _into_the_loan(
            _MAR_15, date(2026, 4, 15), date(2026, 5, 15),
        )

    def test_a_loan_day_that_comes_before_the_day_typed(self, auth_client, seed_user, loan):
        """From Mar 4, the loan due the 3rd: Mar 5's goes to it on its own day, then Apr 3.

        Mar 3 is a day the transfer still goes to Savings, so March's is paid into the loan
        once, on Mar 5, and no month is left out (a Decision on step#5218).
        """
        transfer = recurring_item(seed_user, "transfer", MONTHLY, _DEC_5, "300.00")
        with signed_in_on(auth_client, _DEC_10):
            _set_payment_day(auth_client, loan, 3)
            save_edit(
                auth_client, transfer, to_account_id=str(loan.id), effective_from="2026-03-04",
            )

        assert _due(transfer) == _TO_SAVINGS + _into_the_loan(
            date(2026, 3, 5), date(2026, 4, 3), date(2026, 5, 3), date(2026, 6, 3),
        )

    def test_the_edit_page_lists_them_before_the_save(self, auth_client, seed_user, loan):
        """The list shows what the save then leaves."""
        transfer = recurring_item(seed_user, "transfer", MONTHLY, _DEC_5, "300.00")
        with signed_in_on(auth_client, _DEC_10):
            listing = listed_by(
                auth_client, transfer, to_account_id=str(loan.id), **_FROM_MAR_1,
            )

        assert [one.due_after for one in listing.still_due][:5] == [
            _DEC_5, _JAN_5, _FEB_5, _MAR_15, date(2026, 4, 15),
        ]

    def test_the_loans_day_changed_while_the_move_waits(self, auth_client, loan, transfer):
        """Its payments follow the loan to the 20th, and the ones into Savings stay."""
        _set_payment_day(auth_client, loan, 20)

        assert _due(transfer) == _TO_SAVINGS + _into_the_loan(
            date(2026, 3, 20), date(2026, 4, 20), date(2026, 5, 20),
        )

    def test_made_every_paycheck_while_the_move_waits(self, auth_client, transfer):
        """The loan is paid each payday from Mar 6, and Savings as it was until then."""
        save_edit(auth_client, transfer, **_repeats(RecurrenceUnitEnum.PERIOD))

        assert _due(transfer) == _TO_SAVINGS + _into_the_loan(
            date(2026, 3, 6), date(2026, 3, 20), date(2026, 4, 3), date(2026, 4, 17),
            date(2026, 5, 1), date(2026, 5, 15), date(2026, 5, 29),
        )

    def test_one_every_second_paycheck(self, auth_client, seed_user, loan):
        """Feb 20's into Savings is due midway between Feb 6 and Mar 6, two dates of the loan's.

        It pays neither, so it stays: the loan's first is Mar 6, on its every second payday
        from Dec 12, the paycheck its first installment is in.
        """
        transfer = recurring_item(
            seed_user, "transfer",
            ShapeCadence(2, RecurrenceUnitEnum.PERIOD, PeriodPlacementEnum.CONTAINING_DATE),
            date(2025, 12, 26), "300.00",
        )
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, transfer, to_account_id=str(loan.id), **_FROM_MAR_1)

        assert _due(transfer) == [
            (date(2025, 12, 26), "Savings"), (date(2026, 1, 23), "Savings"),
            (date(2026, 2, 20), "Savings"),
        ] + _into_the_loan(
            date(2026, 3, 6), date(2026, 4, 3), date(2026, 5, 1), date(2026, 5, 29),
        )


class TestItsAmounts:
    """What the loan's page says of its payment is said of what goes into the loan alone."""

    def test_one_set_to_follow_the_loan(self, auth_client, loan, transfer):
        """$300.00 into Savings each month, and what the loan asks from Mar 15."""
        _press(auth_client, loan, transfer, "track")

        assert _priced(transfer) == [_STATED] * 3 + [_CONTRACT] * 3
        assert auth_client.get("/grid").status_code == 200

    def test_an_extra_on_top_of_it(self, auth_client, loan, transfer):
        """$50.00 more to the loan each month, and none of it to Savings."""
        _press(auth_client, loan, transfer, "settings", extra_principal="50.00")

        assert _priced(transfer) == [_STATED] * 3 + [Decimal("350.00")] * 3

    def test_todays_price(self, auth_client, seed_user, loan, transfer):
        """The Recurring page's Amount: what goes to Savings today, and the loan's in March."""
        _press(auth_client, loan, transfer, "track")

        assert [
            todays_price(
                [transfer], BalanceContext.build(seed_user["user"].id, as_of=day),
            )[transfer].amount
            for day in (_DEC_10, _MAR_10)
        ] == [_STATED, _CONTRACT]

    def test_the_loans_page_names_its_first_payment(self, auth_client, loan, transfer):
        """The next payment into the loan is Mar 15's, not January's into Savings."""
        page = auth_client.get(f"/accounts/{loan.id}/loan").data.decode()

        assert transfer.name in page
        assert "next payment, Mar 15" in page


def test_one_that_leaves_a_loan_pays_it_no_longer_than_it_lasts(auth_client, seed_user):
    """$100.00 more a month to a $900.00 loan is sent to Holiday Fund from May 1.

    The loan is paid off Feb 15: $300.00 on Dec 15, Jan 15 and then what is left, with the
    $100.00 of Jan 5 and Feb 5.  So nothing is planned on Mar 5 or Apr 5, though the transfer
    still pays the loan until Apr 30.
    """
    rebuild_calendar(seed_user["user"].id, _NOV_28, 14, 14)
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Car loan", principal=Decimal("900.00"), term=60, origination_date=_NOV_28,
            payment_day=15,
        ),
    )
    holiday_fund = create_account_of_type(
        seed_user, db.session, "Savings", "Holiday Fund",
        anchor_balance=Decimal("0.00"), observed_on=_NOV_28,
    )
    payment = recurring_item(seed_user, "transfer", MONTHLY, _DEC_5, "300.00")
    # The helper names every transfer and its savings account alike.
    payment.name = "Car payment"
    db.session.get(Account, payment.newest_to_account_id).name = "Emergency Fund"
    db.session.commit()
    extra = recurring_item(seed_user, "transfer", MONTHLY, _JAN_5, "100.00")
    with signed_in_on(auth_client, _DEC_10):
        save_edit(auth_client, payment, to_account_id=str(loan.id))
        save_edit(auth_client, extra, to_account_id=str(loan.id))

        save_edit(
            auth_client, extra, to_account_id=str(holiday_fund.id),
            effective_from="2026-05-01",
        )

    assert _due(extra) == _into_the_loan(_JAN_5, _FEB_5) + [
        (date(2026, 5, 5), "Holiday Fund"), (date(2026, 6, 5), "Holiday Fund"),
    ]


def test_onto_a_loan_taken_out_after_an_unpaid_one(auth_client, seed_user):
    """Dec 5's is unpaid on Dec 14, and the loan began Dec 8 owing what it owed then.

    With no day typed Dec 5's would be paid into the loan, so the save is refused and names it.
    From Mar 1 it stays in Savings.
    """
    rebuild_calendar(seed_user["user"].id, _NOV_28, 14, 14)
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Car loan", principal=Decimal("10000.00"), term=60,
            origination_date=date(2025, 12, 8), payment_day=15,
        ),
    )
    transfer = recurring_item(seed_user, "transfer", MONTHLY, _DEC_5, "300.00")
    with signed_in_on(auth_client, date(2025, 12, 14)):
        page = _said(post_edit(auth_client, transfer, to_account_id=str(loan.id)))
        assert (
            'This change cannot be saved: "Rent" is still projected and due 2025-12-05, '
            "and Car loan's books open 2025-12-08."
        ) in page
        assert {name for _day, name in _due(transfer)} == {"Savings"}

        save_edit(auth_client, transfer, to_account_id=str(loan.id), **_FROM_MAR_1)

    assert _due(transfer)[:4] == _TO_SAVINGS + _into_the_loan(_MAR_15)
