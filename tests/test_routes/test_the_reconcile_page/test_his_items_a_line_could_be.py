"""The list under *On my grid already*: the items it holds, what each says, what a search does.

It opens with the items of the line's own paycheck and those the line asks him about, which may
be planned for the paycheck beside it (step#5198, ruling#7804), and a search widens it.  Each
item says when it was, by its kind (ruling **R-BI9**).

The seeded paycheck runs January 5 to 18, 2024; payday here is January 19 and the next is
February 2.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import event, in_balance
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction, an_assertion
from tests._made_transfers import a_card, a_transfer_line
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    a_later_period,
    a_payday_on,
    create_settled_transfer,
    create_transfer,
    generate_row_of,
)
from tests.test_routes._reconcile_page import ReconcilePage, a_payroll_deposit

PAYDAY, NEXT_PAYDAY = date(2024, 1, 19), date(2024, 2, 2)
_THE_DAY_BEFORE = PAYDAY - timedelta(days=1)

#: The paycheck of each payday, as the page says it.
SECOND, THIRD = "01/19 - 02/01", "02/02 - 02/15"


@pytest.fixture(name="paydays")
def _paydays(seed_user):
    """The paycheck that starts on payday, and the one after it."""
    second, third = a_later_period(seed_user), a_payday_on(seed_user, NEXT_PAYDAY)
    assert (second.start_date, third.start_date) == (PAYDAY, NEXT_PAYDAY)
    return second, third


@pytest.fixture(name="pay")
def _pay(seed_user, paydays):
    """One salary of $2,473.38, planned for each of the two paydays."""
    second, third = paydays
    first = a_transaction(seed_user, name="Salary", amount="2473.38", income=True, period=second)
    return first, generate_row_of(first.template, third)


@pytest.fixture(name="page")
def _page(auth_client, seed_user):
    """What opens Checking's page once a case has staged its records."""
    return lambda account=None: ReconcilePage(auth_client, account or seed_user["account"])


def _deposit(seed_user, on):
    """Record $2,400.00 of pay arriving on *on*."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="2400.00", posted_on=on,
        description="ACH CREDIT PAYROLL", merchant="Some Employer",
    )
    db.session.commit()
    return line


def _at_the_store(seed_user, on=_THE_DAY_BEFORE):
    """Record $54.12 spent at Food Lion."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-54.12", posted_on=on, merchant="Food Lion",
        description="POINT OF SALE (Food Lion)",
    )
    db.session.commit()
    return line


def _listed(page, line):
    """Return the names of the items *line*'s list holds as it opens."""
    return list(page.redraws(line).page.items(line.id))


class TestAnItemPlannedForThePaycheckBeside:
    """The line asks about it, says which paycheck it is in, and lists it."""

    @pytest.mark.usefixtures("pay")
    def test_two_of_one_name_are_told_apart(self, seed_user, page):
        """On payday both salaries are near."""
        line = _deposit(seed_user, PAYDAY)

        said = page().says(line)

        assert (
            f"Could it be one of these? Salary $2,473.38, planned in the {SECOND} paycheck "
            f"Salary $2,473.38, planned in the {THIRD} paycheck"
        ) in said

    @pytest.mark.usefixtures("pay")
    def test_the_day_before_payday_that_payday_alone_is_near(self, seed_user, page):
        """January 18 is one day before one payday and fifteen before the next.

        Its salary is listed beside what the line's own paycheck holds.
        """
        a_transaction(seed_user, name="Phone allowance", amount="40.00", income=True)
        line = _deposit(seed_user, _THE_DAY_BEFORE)
        opened = page()

        said = opened.says(line)

        assert f"planned in the {SECOND} paycheck" in said and THIRD not in said
        assert sorted(_listed(opened, line)) == ["Phone allowance", "Salary"]
        assert opened.page.ticked(line.id, f"rows-{line.id}") == EMPTY_LIST

    @pytest.mark.usefixtures("pay")
    def test_one_the_line_does_not_ask_about_is_found_by_a_search(self, seed_user, paydays, page):
        """A bill of the next paycheck, which a deposit could not be."""
        a_transaction(seed_user, name="Electricity", amount="180.00", period=paydays[0])
        line = _deposit(seed_user, _THE_DAY_BEFORE)
        opened = page()

        assert _listed(opened, line) == ["Salary"]
        opened.redraws(line, **{f"q-{line.id}": "Electr"})
        assert list(opened.page.items(line.id)) == ["Electricity"]

    def test_a_purchase_says_no_paycheck(self, seed_user, page):
        """It has a day of its own, and its envelope's paycheck is not it."""
        a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00", description="Food Lion",
            purchased_on=PAYDAY - timedelta(days=3),
        )

        line = _at_the_store(seed_user)

        said = page().says(line)

        assert "Groceries: Food Lion $50.00" in said and "planned in" not in said


class TestATransferHeCouldPick:
    """$450.00 planned to the card on payday, and $500.00 leaving the day before."""

    @pytest.fixture(name="card")
    def _card(self, seed_user, paydays):
        """The card, the payment planned."""
        card = a_card(seed_user)
        create_transfer(
            seed_user, seed_user["account"], card, paydays[0], amount=Decimal("450.00"),
            due_date=PAYDAY,
        )
        return card

    @pytest.fixture(name="line")
    def _line(self, seed_user):
        """The bank's $500.00."""
        line = a_transfer_line(seed_user, posted_on=_THE_DAY_BEFORE)
        db.session.commit()
        return line

    def test_is_listed_once_its_account_is_picked(self, seed_user, card, line, page):
        """What was ticked before the pick is ticked after it."""
        a_transaction(seed_user, name="Water", amount="80.00")
        db.session.commit()
        opened = page().picks(line, "-80.00")
        assert list(opened.page.items(line.id)) == ["Water"]

        redrawn = opened.page.look(line.id, account=card.id)

        assert list(redrawn.items(line.id)) == [
            "Water", "Transfer to Everyday Card (transfer leg)",
        ]
        assert redrawn.ticked(line.id, f"rows-{line.id}") == [redrawn.items(line.id)["Water"]]

    @pytest.mark.usefixtures("card")
    def test_an_account_not_his_lists_nothing(self, line, page):
        """A pick no page offers is answered as no pick is."""
        opened = page()

        assert opened.page.look(line.id, account=999_999_999).items(line.id) == EMPTY_DICT


class TestAPaymentOnTheCardsOwnStatement:
    """$300.00 paid to the card, from Checking."""

    #: What the card's side of it is called.
    SIDE = "Transfer from Checking (transfer leg)"

    @staticmethod
    def _line(seed_user, card, on):
        """The card's own line for the $300.00."""
        line = a_bank_line(
            seed_user,
            an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
            amount="300.00", posted_on=on, description="CAPITAL ONE MOBILE PYMT",
            merchant="CAPITAL ONE MOBILE PYMT",
        )
        db.session.commit()
        return line

    @pytest.mark.usefixtures("paydays")
    def test_one_sent_in_the_paycheck_before_is_listed(self, seed_user, page):
        """$320.00 marked Paid on January 18, shown by the card on the 19th."""
        card = a_card(seed_user)
        create_settled_transfer(
            seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
            amount=Decimal("320.00"), settled_on=_THE_DAY_BEFORE,
        )
        line = self._line(seed_user, card, PAYDAY)

        assert _listed(page(card), line) == [self.SIDE]

    def test_the_next_paychecks_is_listed_once_checking_is_picked(
        self, seed_user, paydays, page,
    ):
        """$450.00 planned from the 19th, and the card's line is the 18th's."""
        card = a_card(seed_user)
        create_transfer(
            seed_user, seed_user["account"], card, paydays[0], amount=Decimal("450.00"),
            due_date=PAYDAY,
        )
        line = self._line(seed_user, card, _THE_DAY_BEFORE)
        opened = page(card)
        assert _listed(opened, line) == EMPTY_LIST

        redrawn = opened.page.look(line.id, account=seed_user["account"].id)

        assert list(redrawn.items(line.id)) == [self.SIDE]


def test_an_item_on_another_account_is_asked_about_and_never_listed(seed_user, paydays, page):
    """A bank line is matched to an item of its own account alone."""
    a_transaction(
        seed_user, name="Food Lion club", amount="30.00", period=paydays[0],
        account=a_card(seed_user),
    )
    line = _at_the_store(seed_user)

    said = page().says(line)

    assert "Could it be this one?" in said and "Food Lion club" in said
    assert "It's this one" not in said


class TestWhatIsTicked:
    """A box that is not on the page is not sent."""

    def test_stays_through_a_search_that_does_not_find_it(self, seed_user, page):
        """The allowance is ticked, then he looks for the salary."""
        line, _salary, _allowance = a_payroll_deposit(seed_user)
        opened = page()
        search = {f"q-{line.id}": "Data"}
        opened.redraws(line).redraws(line, **search)
        assert list(opened.page.items(line.id)) == ["Data Manager"]

        opened = page().picks(line, "100.00").redraws(line, **search)

        assert sorted(opened.page.items(line.id)) == [
            "Data Manager", "Health Insurance Allowance",
        ]
        assert opened.page.ticked(line.id, f"rows-{line.id}") == [
            opened.page.items(line.id)["Health Insurance Allowance"],
        ]

    def test_so_does_what_he_picked_for_the_difference(self, seed_user, page):
        """$0.05 as an item of its own, and then a word typed in the search."""
        line, _salary, _allowance = a_payroll_deposit(seed_user)
        consent = f"consent-{line.id}"
        opened = page().picks(line, "2473.38", "100.00")
        own = opened.page.boxes(line.id, consent)[0]

        opened.redraws(line, **{consent: [own], f"q-{line.id}": "Data"})

        assert opened.page.ticked(line.id, consent) == [own]


class TestWhenItWas:
    """Each date by its kind, and how far it is from the bank's."""

    def test_a_purchase_says_its_day_its_paycheck_and_the_gap(self, seed_user, page):
        """$47.00 of fuel made three days before the paycheck it is budgeted in, and typed into
        a balance thirty-three days into it, which is no day of the purchase's to say.  The
        bank's $47.61 is another amount, so it is listed rather than suggested."""
        later = a_later_period(seed_user)
        made = later.start_date - timedelta(days=3)
        balance = an_assertion(seed_user, observed_on=later.start_date + timedelta(days=33))
        fuel = a_purchase(
            seed_user, a_transaction(seed_user, name="Gas", is_envelope=True, period=later),
            amount="47.00", description="Bjs", purchased_on=made,
        )
        in_balance(balance, fuel)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-47.61", posted_on=made + timedelta(days=1),
            description="POINT OF SALE DEBIT L343 BJS FUEL #9151",
        )
        db.session.commit()
        opened = page().redraws(line)
        (said,) = [
            one.text() for one in opened.page.named(f"items-{line.id}").inside("bank-item")
        ]

        assert f"purchased {made.strftime('%m/%d')}" in said
        assert f"budgeted {SECOND}" in said
        assert "the bank posted it 1 day after the purchase" in said
        typed_on = event(fuel.ref).side.bank_day.day
        assert typed_on == balance.observed_on
        assert typed_on.strftime("%m/%d") not in said and typed_on.isoformat() not in said

    def test_a_purchase_says_the_day_a_match_would_move(self, seed_user, page):
        """The bank posted $25.00 on Jan 11.  One he typed for Jan 13 cannot have been bought
        after it, so a match moves it; one typed for Jan 9 stays (finding#4861)."""
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        envelope = a_transaction(seed_user, name="Groceries", amount="100.00", is_envelope=True)
        for store, amount, days in (("Food Lion", "31.07", 2), ("Aldi", "12.40", -2)):
            a_purchase(
                seed_user, envelope, amount=amount, description=store,
                purchased_on=bank_day + timedelta(days=days),
            )
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-25.00", posted_on=bank_day,
        )
        db.session.commit()

        opened = page().redraws(line)

        said = {
            next(one.inside("bank-item-name")).text(): one.text()
            for one in opened.page.named(f"items-{line.id}").inside("bank-item")
        }
        assert "a match moves its purchase date from 01/13 to 01/11" in (
            said["Groceries: Food Lion"]
        )
        assert "purchase date" not in said["Groceries: Aldi"]

    def test_a_bill_says_its_paycheck_alone(self, seed_user, page):
        """$180.00 not paid yet was made on no day, and the bank has $181.00."""
        a_transaction(seed_user, name="Electricity", amount="180.00")
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-181.00",
            posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
        )
        db.session.commit()

        said = page().redraws(line).page.named(f"items-{line.id}").text()

        assert "budgeted 01/05 - 01/18" in said
        assert "the bank posted it inside that pay period" in said
        assert "purchased" not in said
