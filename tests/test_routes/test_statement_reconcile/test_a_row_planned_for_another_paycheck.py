"""A line that could be money planned for the paycheck beside its own.

step#5198, ruling#7804.  Pay that lands the day before payday is asked about
against the pay planned for that payday, and a deposit on payday is near the
next payday's pay as well, under the same name.  So the card says which
paycheck each planned row is in, and MATCH opens with the rows the card names,
which its own pay period alone does not hold.

The seeded paycheck runs January 5 to 18, 2024; payday here is January 19 and
the next is February 2.  The figures are made up.
"""

import html
import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import StatementSourceEnum
from app.extensions import db
from tests._ledger_rows import a_purchase, a_transaction
from tests._made_transfers import a_card, a_transfer_line
from tests._statement_forms import (
    card_markup,
    choosing,
    reconcile_form_fields,
)
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    a_later_period,
    a_payday_on,
    create_settled_transfer,
    create_transfer,
    generate_row_of,
)
from tests.test_routes._reconcile_page import match_url, reconcile_page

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


class _TheMatchTab:
    """One card's MATCH tab, asked for as its page's own form stands."""

    def __init__(self, client, seed_user, line):
        """Read what the page's form holds for *line*'s card."""
        self._client = client
        self._seed_user = seed_user
        self._line = line
        self._fields = reconcile_form_fields(card_markup(
            reconcile_page(client, seed_user), line.id,
        ))

    def pick(self, control, value):
        """Pick *value* in the card's *control*, under ADD or TRANSFER."""
        self._fields = choosing(
            self._fields, f"{control}-{self._line.id}", str(value),
        )

    def rows(self, *, query=None, ticked=()):
        """Return ``{name: whether it is ticked}`` for the rows the tab lists.

        Args:
            query: What is typed in its search, or ``None``.
            ticked: The values of the boxes ticked before it is asked for.
        """
        return {
            html.unescape(name): "checked" in box
            for box, name in self._boxes(query, ticked)
        }

    def value_of(self, name):
        """Return what the box beside the row called *name* submits."""
        [value] = [
            html.unescape(re.search(r'value="([^"]*)"', box).group(1))
            for box, label in self._boxes(None, ()) if html.unescape(label) == name
        ]
        return value

    def _boxes(self, query, ticked):
        """Return each row's checkbox and the name printed beside it, as ``(box, name)``."""
        fields = [
            *self._fields,
            *((f"rows-{self._line.id}", value) for value in ticked),
            *(() if query is None else ((f"q-{self._line.id}", query),)),
        ]
        answer = self._client.post(
            match_url(self._seed_user["account"].id, self._line.id),
            data=MultiDict(fields),
        )
        assert answer.status_code == 200
        return re.findall(
            r'(<input class="form-check-input" type="checkbox"[^>]*'
            r'name="rows-[^>]*>).*?<span class="rec-row-name">(.*?)</span>',
            answer.get_data(as_text=True), re.S,
        )


class TestMatchOpensWithTheRowsTheCardNames:
    """ruling#7804: beside the line's own pay period, with nothing ticked."""

    @pytest.mark.usefixtures("pay")
    def test_pay_planned_from_the_next_day_is_on_it(self, auth_client, seed_user):
        """The deposit is January 18's and the pay is planned from the 19th."""
        a_transaction(
            seed_user, name="Phone allowance", amount="40.00", income=True,
        )
        line = _deposit(seed_user, PAYDAY - timedelta(days=1))

        tab = _TheMatchTab(auth_client, seed_user, line)

        assert tab.rows() == {"Phone allowance": False, "Salary": False}

    @pytest.mark.usefixtures("pay")
    def test_a_row_the_card_does_not_name_is_not(self, auth_client, seed_user, paydays):
        """A bill of the next paycheck: a deposit could not be it, and MATCH
        does not list it until it is searched for."""
        a_transaction(
            seed_user, name="Electricity", amount="180.00", period=paydays[0],
        )
        line = _deposit(seed_user, PAYDAY - timedelta(days=1))

        tab = _TheMatchTab(auth_client, seed_user, line)

        assert tab.rows() == {"Salary": False}
        assert tab.rows(query="Electr") == {"Electricity": False}

    def test_the_account_picked_under_transfer_puts_its_transfer_on_it(
        self, auth_client, seed_user, paydays,
    ):
        """$450.00 planned to the card on payday; $500.00 left the day before.

        ADD names nothing for a line that names no store, so until the card is
        picked nothing says which rows this could be.  What was ticked before
        the pick is ticked after it.
        """
        card = a_card(seed_user)
        create_transfer(
            seed_user, seed_user["account"], card, paydays[0],
            amount=Decimal("450.00"), due_date=PAYDAY,
        )
        a_transaction(seed_user, name="Water", amount="80.00")
        line = a_transfer_line(
            seed_user, posted_on=PAYDAY - timedelta(days=1),
        )
        db.session.commit()
        tab = _TheMatchTab(auth_client, seed_user, line)
        assert tab.rows() == {"Water": False}
        water = tab.value_of("Water")

        tab.pick("other_account", card.id)

        assert tab.rows(ticked=[water]) == {
            "Water": True,
            "Transfer to Everyday Card (transfer leg)": False,
        }

    @pytest.mark.usefixtures("paydays")
    def test_the_envelope_picked_under_add_puts_its_purchases_on_it(
        self, auth_client, seed_user,
    ):
        """$50.00 written down for January 19 in an envelope, and not named for the store.

        The bank's $54.12 is January 18's, a pay period before that purchase.
        """
        groceries = a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
        )
        a_purchase(
            seed_user, groceries, amount="50.00", description="weekly shop",
            purchased_on=PAYDAY,
        )
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-54.12",
            posted_on=PAYDAY - timedelta(days=1), merchant="Food Lion",
            description="POINT OF SALE (Food Lion)",
        )
        db.session.commit()
        tab = _TheMatchTab(auth_client, seed_user, line)
        assert not tab.rows()

        tab.pick("destination", groceries.id)

        assert tab.rows() == {"Groceries: weekly shop": False}

    def test_a_row_on_another_account_is_named_and_never_offered(
        self, auth_client, seed_user, paydays,
    ):
        """A bank line is matched to a row of its own account alone."""
        a_transaction(
            seed_user, name="Food Lion club", amount="30.00",
            period=paydays[0], account=a_card(seed_user),
        )
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-54.12",
            posted_on=PAYDAY - timedelta(days=1), merchant="Food Lion",
            description="POINT OF SALE (Food Lion)",
        )
        db.session.commit()

        page = _said(reconcile_page(auth_client, seed_user))

        assert (
            f"Food Lion club ($30.00) is planned on Everyday Card in the {SECOND} paycheck."
        ) in page
        assert not _TheMatchTab(auth_client, seed_user, line).rows()

    def test_an_account_that_is_not_the_owners_names_nothing(
        self, auth_client, seed_user, paydays,
    ):
        """A crafted pick: MATCH answers as it does for no pick."""
        create_transfer(
            seed_user, seed_user["account"], a_card(seed_user), paydays[0],
            amount=Decimal("450.00"), due_date=PAYDAY,
        )
        line = a_transfer_line(
            seed_user, posted_on=PAYDAY - timedelta(days=1),
        )
        db.session.commit()
        tab = _TheMatchTab(auth_client, seed_user, line)

        tab.pick("other_account", 999_999_999)

        assert not tab.rows()


class TestAPaymentOnTheCardsOwnStatement:
    """The card's sentence says to match its transfer, so MATCH opens with that one."""

    #: The payment planned or paid from Checking, as the card's side of it is called.
    SIDE = "Transfer from Checking (transfer leg)"

    @staticmethod
    def _tab(client, seed_user, card, posted_on):
        """Stage $300.00 paid to *card*, and return its page's text and its MATCH tab."""
        line = a_bank_line(
            seed_user,
            an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
            amount="300.00", posted_on=posted_on,
            description="CAPITAL ONE MOBILE PYMT", merchant="CAPITAL ONE MOBILE PYMT",
        )
        db.session.commit()
        on_the_card = {**seed_user, "account": card}
        return (
            _said(reconcile_page(client, on_the_card)),
            _TheMatchTab(client, on_the_card, line),
        )

    def test_one_recorded_in_the_paycheck_before_is_on_it(self, auth_client, seed_user, paydays):
        """$320.00 marked Paid on January 18, shown by the card on the 19th."""
        assert paydays[0].start_date == PAYDAY
        card = a_card(seed_user)
        create_settled_transfer(
            seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
            amount=Decimal("320.00"), settled_on=PAYDAY - timedelta(days=1),
        )

        page, tab = self._tab(auth_client, seed_user, card, PAYDAY)

        assert "the transfer that paid this card" in page
        assert tab.rows() == {self.SIDE: False}

    def test_the_next_paychecks_plan_is_on_it_once_checking_is_picked(
        self, auth_client, seed_user, paydays,
    ):
        """A second payment on January 18, and $450.00 planned from the 19th.

        The card says Transfer, and names the plan when it is told where the
        money came from.
        """
        card = a_card(seed_user)
        create_transfer(
            seed_user, seed_user["account"], card, paydays[0],
            amount=Decimal("450.00"), due_date=PAYDAY,
        )

        page, tab = self._tab(
            auth_client, seed_user, card, PAYDAY - timedelta(days=1),
        )

        assert "the transfer that paid this card" not in page
        assert "pick the account it came from" in page
        assert not tab.rows()

        tab.pick("other_account", seed_user["account"].id)

        assert tab.rows() == {self.SIDE: False}
