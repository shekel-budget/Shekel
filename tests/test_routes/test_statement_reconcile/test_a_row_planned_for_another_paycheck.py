"""A line that could be money planned for the paycheck beside its own.

step#5198, ruling#7804.  Pay that lands the day before payday is asked about
against the pay planned for that payday, and a deposit on payday is near the
next payday's pay as well, under the same name.  So the card says which
paycheck each planned row is in.

The seeded paycheck runs January 5 to 18, 2024; payday here is January 19 and
the next is February 2.  The figures are made up.
"""

import html
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from tests._ledger_rows import a_purchase, a_transaction
from tests._made_transfers import a_card, a_transfer_line
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    a_later_period,
    a_payday_on,
    create_transfer,
    generate_row_of,
)
from tests.test_routes._reconcile_page import reconcile_page

PAYDAY = date(2024, 1, 19)
NEXT_PAYDAY = date(2024, 2, 2)

#: The paycheck of each payday, as the page prints it.
SECOND = "01/19 - 02/01"
THIRD = "02/02 - 02/15"


@pytest.fixture(name="paydays")
def _paydays(seed_user):
    """The paycheck that starts on payday, and the one after it."""
    second = a_later_period(seed_user)
    third = a_payday_on(seed_user, NEXT_PAYDAY)
    assert (second.start_date, third.start_date) == (PAYDAY, NEXT_PAYDAY)
    return second, third


@pytest.fixture(name="pay")
def _pay(seed_user, paydays):
    """One salary of $2,473.38, planned for each of the two paydays."""
    second, third = paydays
    first_pay = a_transaction(
        seed_user, name="Salary", amount="2473.38", income=True, period=second,
    )
    return first_pay, generate_row_of(first_pay.template, third)


def _deposit(seed_user, posted_on):
    """Stage $2,400.00 of pay arriving on *posted_on*."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="2400.00", posted_on=posted_on,
        description="ACH CREDIT PAYROLL", merchant="Some Employer",
    )
    db.session.commit()
    return line


def _said(markup):
    """Return *markup* as the text a reader sees, its whitespace collapsed."""
    return " ".join(html.unescape(markup).split())


class TestTheCardSaysWhichPaycheck:
    """ruling#7804: each planned row's paycheck, wherever the card names it."""

    @pytest.mark.usefixtures("pay")
    def test_two_rows_of_one_name_are_told_apart(self, auth_client, seed_user):
        """On payday both salaries are near: 2 * 2,473.38 = $4,946.76."""
        _deposit(seed_user, PAYDAY)

        page = _said(reconcile_page(auth_client, seed_user))

        assert (
            "Your records already hold 2 row(s) totalling $4,946.76 arriving "
            "that no bank line explains: "
            f"Salary $2,473.38 (planned in the {SECOND} paycheck), "
            f"Salary $2,473.38 (planned in the {THIRD} paycheck). "
            "If this line is those, match it against them instead of "
            "recording it here."
        ) in page

    @pytest.mark.usefixtures("pay")
    def test_the_day_before_payday_names_that_payday_alone(self, auth_client, seed_user):
        """January 18 is one day before one payday and fifteen before the next."""
        _deposit(seed_user, PAYDAY - timedelta(days=1))

        page = _said(reconcile_page(auth_client, seed_user))

        assert f"Salary $2,473.38 (planned in the {SECOND} paycheck). " in page
        assert f"planned in the {THIRD} paycheck" not in page

    def test_a_row_that_happened_says_no_paycheck(self, auth_client, seed_user):
        """A purchase has its own day, and the paycheck of its envelope is not it."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
        )
        a_purchase(
            seed_user, envelope, amount="50.00", description="Food Lion",
            purchased_on=PAYDAY - timedelta(days=3),
        )
        a_bank_line(
            seed_user, an_import(seed_user), amount="-54.12",
            posted_on=PAYDAY - timedelta(days=1), merchant="Food Lion",
            description="POINT OF SALE (Food Lion)",
        )
        db.session.commit()

        page = _said(reconcile_page(auth_client, seed_user))

        assert "Groceries: Food Lion -$50.00. If this line is those" in page

    def test_the_transfer_pane_says_it_too(self, auth_client, seed_user, paydays):
        """$450.00 planned to the card on payday, and $500.00 leaving the day before."""
        card = a_card(seed_user)
        create_transfer(
            seed_user, seed_user["account"], card, paydays[0],
            amount=Decimal("450.00"), due_date=PAYDAY,
        )
        line = a_transfer_line(
            seed_user, posted_on=PAYDAY - timedelta(days=1),
        )
        db.session.commit()

        pane = auth_client.post(
            f"/accounts/{seed_user['account'].id}/statements/reconcile"
            f"/line/{line.id}/transfer",
            data={
                "csrf_token": "x", f"other_account-{line.id}": str(card.id),
            },
        )

        assert pane.status_code == 200
        assert (
            "Transfer to Everyday Card (transfer leg) -$450.00 (planned in "
            f"the {SECOND} paycheck). If this line is those"
        ) in _said(pane.get_data(as_text=True))
