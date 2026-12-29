"""
Shekel Budget App -- a screen shows an item on the account it is on today

Step#5218, its task#7044 (a Decision on the card).  An account change can be saved weeks before
it starts, and until it does a screen that shows what an item costs or brings reads the account
the item is on now, as it reads today's price: the one it is on last was read from the day the
change was typed.

Paydays are every second Friday from Nov 28, 2025, and every change is saved on Dec 10 to start
on Mar 1.  The phone is $80.00 on the 8th from Dec 8, a bill from Checking or a transfer from
Checking to Savings.  80.00 a month is 80.00 * 12 / 26 = $36.92 a paycheck.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.savings_goal import SavingsGoal
from app.services import savings_dashboard_service
from app.services.balance_at import BalanceContext
from app.services.paycheck_contributions import contributions_per_paycheck
from tests._card_payments import worked_out_payment
from tests._definition_edits import save_edit
from tests._held_clock import signed_in_on
from tests._recurring_items import recurring_item
from tests._test_helpers import (
    create_account_of_type,
    make_investment_account,
    rebuild_calendar,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes.test_a_save_from_a_later_date import _moved_to
from tests.test_routes.test_the_card_payment_door import _card

_NOV_28 = date(2025, 11, 28)
_DEC_8 = date(2025, 12, 8)
_DEC_10 = date(2025, 12, 10)
_MAR_10 = date(2026, 3, 10)
_FROM_MAR_1 = {"effective_from": "2026-03-01"}
_PHONE = Decimal("80.00")
_NOTHING = Decimal("0.00")


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to May 29, 2026."""
    return rebuild_calendar(seed_user["user"].id, _NOV_28, 14, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="holiday_fund")
def _holiday_fund(seed_user):
    """A savings account opened on Nov 28 with $500.00."""
    account = create_account_of_type(
        seed_user, db.session, "Savings", "Holiday Fund",
        anchor_balance=Decimal("500.00"), observed_on=_NOV_28,
    )
    db.session.commit()
    return account


@pytest.fixture(name="phone")
def _phone(seed_user, kind):
    """The phone, none of it paid."""
    return recurring_item(seed_user, kind, MONTHLY, _DEC_8, "80.00")


def _paid_from(kind, account):
    """What the form posts to pay the item from *account*."""
    return {"from_account_id" if kind == "transfer" else "account_id": str(account.id)}


def _pass_on(seed_user, day):
    """The owner's read pass on *day*."""
    return BalanceContext.build(seed_user["user"].id, as_of=day)


class TestWhatCheckingMustCover:
    """The savings page's emergency fund: what leaves Checking each month."""

    @staticmethod
    def _each_month(auth_client, seed_user, day):
        """``avg_monthly_expenses`` read on *day*, nothing having been paid."""
        with signed_in_on(auth_client, day):
            return savings_dashboard_service.compute_dashboard_data(
                _pass_on(seed_user, day),
            )["avg_monthly_expenses"]

    def test_an_item_that_leaves_checking_counts_until_it_does(
        self, auth_client, seed_user, phone, kind, holiday_fund,
    ):
        """$80.00 a month on Dec 10, and none of it on Mar 10."""
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, **_paid_from(kind, holiday_fund), **_FROM_MAR_1)

        assert self._each_month(auth_client, seed_user, _DEC_10) == _PHONE
        assert self._each_month(auth_client, seed_user, _MAR_10) == _NOTHING

    def test_one_that_comes_to_checking_counts_from_then(
        self, auth_client, seed_user, phone, kind, holiday_fund,
    ):
        """The other way about: on Holiday Fund now, and Checking's from Mar 1."""
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, **_paid_from(kind, holiday_fund))
            save_edit(
                auth_client, phone, **_paid_from(kind, seed_user["account"]), **_FROM_MAR_1,
            )

        assert self._each_month(auth_client, seed_user, _DEC_10) == _NOTHING
        assert self._each_month(auth_client, seed_user, _MAR_10) == _PHONE

    @pytest.mark.parametrize("kind", ["bill"], indirect=True)
    def test_a_bill_that_goes_onto_a_card_paid_from_checking(
        self, auth_client, seed_user, phone,
    ):
        """Checking covers it either way: itself until Mar 1, and by the card's payment from
        then.
        """
        card = _card(seed_user)
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, account_id=str(card.id), **_FROM_MAR_1)

        assert self._each_month(auth_client, seed_user, _DEC_10) == _PHONE
        assert self._each_month(auth_client, seed_user, _MAR_10) == _PHONE

    @pytest.mark.parametrize("kind", ["transfer"], indirect=True)
    def test_a_transfer_that_goes_to_a_card(self, auth_client, seed_user, phone):
        """$80.00 a month into Savings counts; sent to a card, the card's own bills do instead."""
        card = _card(seed_user)
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, **_moved_to("transfer", card), **_FROM_MAR_1)

        assert self._each_month(auth_client, seed_user, _DEC_10) == _PHONE
        assert self._each_month(auth_client, seed_user, _MAR_10) == _NOTHING


@pytest.mark.parametrize("kind", ["transfer"], indirect=True)
class TestWhatComesInEachMonth:
    """A transfer moved from one account to another counts toward the one it goes to today."""

    def test_toward_a_goal(self, auth_client, seed_user, phone, holiday_fund):
        """Savings' goal has the $80.00 until Mar 1, and Holiday Fund's from then."""
        savings = phone.newest_to_account
        db.session.add_all([
            SavingsGoal(
                user_id=seed_user["user"].id, account_id=account.id, name=account.name,
                target_amount=Decimal("10000.00"), is_active=True,
            )
            for account in (savings, holiday_fund)
        ])
        db.session.commit()
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, **_moved_to("transfer", holiday_fund), **_FROM_MAR_1)

        def monthly(day):
            """Each goal's monthly contribution on *day*, by its name."""
            with signed_in_on(auth_client, day):
                return {
                    one.goal.name: one.monthly_contribution
                    for one in savings_dashboard_service.compute_goal_progress(
                        _pass_on(seed_user, day),
                    )
                }

        assert monthly(_DEC_10) == {"Savings": _PHONE, "Holiday Fund": _NOTHING}
        assert monthly(_MAR_10) == {"Savings": _NOTHING, "Holiday Fund": _PHONE}

    def test_into_an_investment(self, auth_client, seed_user, paydays, phone):
        """The 401(k) has $36.92 a paycheck until Mar 1, and the brokerage from then."""
        retirement, brokerage = (
            make_investment_account(
                seed_user, db.session, paydays[0], Decimal("1000.00"), name,
                type_name=type_name,
            )
            for name, type_name in (("401k", "401(k)"), ("Fund", "Brokerage"))
        )
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, **_moved_to("transfer", retirement))
            save_edit(auth_client, phone, **_moved_to("transfer", brokerage), **_FROM_MAR_1)

        def set_aside(day):
            """What each account is put a paycheck on *day*, the 401(k)'s first."""
            found = contributions_per_paycheck(
                [retirement, brokerage], _pass_on(seed_user, day),
            )
            return [found[account.id].amount_set for account in (retirement, brokerage)]

        assert set_aside(_DEC_10) == [Decimal("36.92"), _NOTHING]
        assert set_aside(_MAR_10) == [_NOTHING, Decimal("36.92")]

    def test_the_recurring_pages_two_accounts(
        self, auth_client, phone, holiday_fund,
    ):
        """ "Checking to Savings" until Mar 1, and "Checking to Holiday Fund" from then."""
        with signed_in_on(auth_client, _DEC_10):
            save_edit(auth_client, phone, **_moved_to("transfer", holiday_fund), **_FROM_MAR_1)
            assert _between(auth_client) == ["Checking", "Savings"]

        with signed_in_on(auth_client, _MAR_10):
            assert _between(auth_client) == ["Checking", "Holiday Fund"]


def _between(client):
    """The two accounts the Recurring page's one transfer names, source first."""
    page = client.get("/templates")
    assert page.status_code == 200
    text = page.data.decode()
    row = text[text.index("<td>Rent</td>"):]
    cell = row[row.index("<td>", len("<td>Rent</td>")) + len("<td>"):]
    return [
        name.strip() for name in cell[:cell.index("</td>")].split(
            '<i class="bi bi-arrow-right mx-1"></i>',
        )
    ]
