"""Money that moved between two accounts of his: which he may pick, and what picking one asks.

step#5047, step#7759.  The door's own cases are ``test_services/test_statement_match``'s
``test_transfer``.  Here is what only the page can show: the accounts it lists, what it asks
under the list once one is picked, and that a press sends the answer it was asked for.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.utils.dates import display_today
from tests._empty import EMPTY_LIST
from tests._events import match_on
from tests._made_transfers import (
    MOVED,
    a_card,
    a_savings,
    a_savings_opening_after,
    a_transfer_line,
    other_books_refusal,
    transfers_of,
)
from tests._plans import day_of
from tests._test_helpers import (
    LoanSpec,
    a_later_period,
    a_payday_on,
    create_loan_account,
    create_settled_transfer,
    create_transfer,
    last_covered_day,
    transfer_amount,
)
from tests._bank_page import BankPage

#: The loan's months: January paid, and $400.00 leaving Checking on February 19, three days
#: before February's is due, so extra toward principal may be said too.
JANUARY, FEBRUARY = date(2026, 1, 22), date(2026, 2, 22)
BANK_DAY = date(2026, 2, 19)


@pytest.fixture(name="savings")
def _savings(seed_user):
    """Rainy Day, an account of his."""
    return a_savings(seed_user)


@pytest.fixture(name="line")
def _line(seed_user):
    """$500.00 leaving Checking, five days into the paycheck."""
    line = a_transfer_line(seed_user)
    db.session.commit()
    return line


def _planned(seed_user, savings, amount="450.00", *, period=None, due=None):
    """Plan *amount* from Checking to *savings*, on the line's own day unless *due* says."""
    planned = create_transfer(
        seed_user, seed_user["account"], savings, period or seed_user["bootstrap_period"],
        amount=Decimal(amount), due_date=due or day_of(seed_user, 5),
    )
    db.session.commit()
    return planned


def _picked(line, account):
    """What picking *account* under the line's *Transfer* changes, as a press takes it."""
    return {f"other_account-{line.id}": account.id}


class TestTheAccountsItLists:
    """Every other account of his, less one no transfer may leave."""

    def test_money_that_left_may_have_gone_to_any(self, auth_client, seed_user, savings, line):
        """Rainy Day and the card, never Checking itself, and neither is picked for him."""
        card = a_card(seed_user)
        db.session.commit()

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.offers(line.id, f"other_account-{line.id}") == {
            "Everyday Card": str(card.id), "Rainy Day": str(savings.id),
        }
        assert "Which account did it go to?" in page.says(line.id)

    def test_money_that_came_in_came_from_no_card(self, auth_client, seed_user, savings):
        """No transfer may leave a card, so Rainy Day alone is listed."""
        a_card(seed_user)
        line = a_transfer_line(seed_user, amount=str(MOVED))
        db.session.commit()

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.offers(line.id, f"other_account-{line.id}") == {"Rainy Day": str(savings.id)}
        assert "Which account did it come from?" in page.says(line.id)

    def test_a_card_alone_leaves_it_out_for_money_that_came_in(self, auth_client, seed_user):
        """There is nothing to pick, and a card picked anyway is not found."""
        card = a_card(seed_user)
        line = a_transfer_line(seed_user, amount=str(MOVED))
        db.session.commit()

        page = BankPage.opened(auth_client, seed_user["account"])

        assert "Transfer" not in page.buttons(line.id)
        assert auth_client.post(
            f"/accounts/{seed_user['account'].id}/statements/reconcile/line/{line.id}/transfer",
            data=_picked(line, card),
        ).status_code == 404


class TestALineNoTransferCanBeMadeOf:
    """The door would refuse it whatever he picked, so *Transfer* is not there."""

    def test_one_the_bank_posts_after_today(self, auth_client, seed_user, savings):
        """Three days out, in a paycheck of his: nothing has moved, and a pick is not found."""
        day = display_today() + timedelta(days=3)
        a_payday_on(seed_user, display_today())
        line = a_transfer_line(seed_user, posted_on=day)
        db.session.commit()

        page = BankPage.opened(auth_client, seed_user["account"])

        assert "Transfer" not in page.buttons(line.id)
        assert auth_client.post(
            f"/accounts/{seed_user['account'].id}/statements/reconcile/line/{line.id}/transfer",
            data=_picked(line, savings),
        ).status_code == 404

    @pytest.mark.usefixtures("savings")
    def test_one_no_paycheck_covers(self, auth_client, seed_user):
        """400 days past his last saved paycheck, and before today."""
        beyond = last_covered_day(seed_user["bootstrap_period"]) + timedelta(days=400)
        assert beyond < display_today()
        line = a_transfer_line(seed_user, posted_on=beyond)
        db.session.commit()

        page = BankPage.opened(auth_client, seed_user["account"])

        assert "Transfer" not in page.buttons(line.id)
        assert f"No pay period covers {beyond.isoformat()}" in page.says(line.id)


class TestPickingAnAccount:
    """What the page asks under the list before Transfer is pressed."""

    def test_asks_nothing_where_there_is_nothing_to_ask(
        self, auth_client, seed_user, savings, line,
    ):
        """Rainy Day is no loan, was open by then, and has nothing planned near the day."""
        page = BankPage.opened(auth_client, seed_user["account"])

        asked = page.pick_account(line.id, savings.id)

        assert asked.status == 200
        assert asked.named(f"transfer-question-{line.id}").text() == ""

    def test_then_picking_none_clears_what_was_asked(self, auth_client, seed_user, savings, line):
        """The list is put back on *Pick one*."""
        _planned(seed_user, savings)
        asked = BankPage.opened(auth_client, seed_user["account"]).pick_account(
            line.id, savings.id,
        )
        question = f"transfer-question-{line.id}"
        assert asked.named(question).text() != ""

        assert asked.pick_account(line.id, "").named(question).text() == ""

    def test_asks_about_a_transfer_he_planned(self, auth_client, seed_user, savings, line):
        """$450.00 to Rainy Day near the day, and the bank shows $500.00."""
        _planned(seed_user, savings)

        asked = BankPage.opened(auth_client, seed_user["account"]).pick_account(
            line.id, savings.id,
        )

        said = asked.named(f"transfer-question-{line.id}").text()
        assert "This could be money you already have: Transfer to Rainy Day" in said
        assert "$450.00" in said
        assert "This is a separate transfer, not any of those." in said
        assert asked.ticked(line.id, f"transfer_separate-{line.id}") == EMPTY_LIST

    def test_says_which_paycheck_it_was_planned_in(self, auth_client, seed_user, savings):
        """Planned for payday, the 19th, and the bank's line is the day before (ruling#7804)."""
        payday = a_later_period(seed_user)
        _planned(seed_user, savings, period=payday, due=payday.start_date)
        line = a_transfer_line(seed_user, posted_on=payday.start_date - timedelta(days=1))
        db.session.commit()

        asked = BankPage.opened(auth_client, seed_user["account"]).pick_account(
            line.id, savings.id,
        )

        assert "$450.00, planned in the 01/19 - 02/01 paycheck." in (
            asked.named(f"transfer-question-{line.id}").text()
        )

    def test_says_when_its_books_start_after_the_line(self, auth_client, seed_user, line):
        """They open the day after, so what they open with has this money in it already."""
        day = day_of(seed_user, 5)
        savings, opened = a_savings_opening_after(seed_user, day)
        db.session.commit()

        asked = BankPage.opened(auth_client, seed_user["account"]).pick_account(
            line.id, savings.id,
        )

        assert asked.status == 400
        assert asked.refusals(line.id) == [" ".join(other_books_refusal(day, opened).split())]

    @pytest.mark.usefixtures("savings")
    def test_a_card_the_list_never_showed_is_refused_in_words(self, auth_client, seed_user):
        """Money coming in, and a card named by hand."""
        card = a_card(seed_user)
        line = a_transfer_line(seed_user, amount=str(MOVED))
        db.session.commit()

        answer = auth_client.post(
            f"/accounts/{seed_user['account'].id}/statements/reconcile/line/{line.id}/transfer",
            data=_picked(line, card),
        )

        assert answer.status_code == 400
        assert "Cannot transfer money out of a credit card" in answer.get_data(as_text=True)

    def test_another_owners_account_is_not_found(
        self, auth_client, seed_user, seed_second_user, savings, line,
    ):
        """As one since deleted would not be; his own is, by the same address."""
        door = (
            f"/accounts/{seed_user['account'].id}/statements/reconcile/line/{line.id}/transfer"
        )

        def picks(account):
            return auth_client.post(door, data=_picked(line, account)).status_code

        assert (picks(seed_second_user["account"]), picks(savings)) == (404, 200)


class TestATransferHeAlreadyPlanned:
    """$450.00 planned to Rainy Day near the day, and the bank shows $500.00 leaving."""

    @pytest.fixture(name="page")
    def _page(self, auth_client, seed_user, savings, line):
        """The page, *Transfer* pressed on the line naming Rainy Day, and what came back."""
        _planned(seed_user, savings)
        return BankPage.opened(auth_client, seed_user["account"]).press(
            "Transfer", line.id, typed=_picked(line, savings),
        )

    def test_is_asked_about_before_another_is_made(self, seed_user, savings, line, page):
        """Nothing is made.  Rainy Day is still picked, and his answer is not given for him."""
        (why,) = page.refusals(line.id)

        assert "was not made a transfer" in why
        assert (f"other_account-{line.id}", str(savings.id)) in page.sent("Transfer", line.id)[1]
        assert "This is a separate transfer, not any of those." in page.says(line.id)
        assert page.ticked(line.id, f"transfer_separate-{line.id}") == EMPTY_LIST
        assert [transfer_amount(one) for one in transfers_of(seed_user)] == [Decimal("450.00")]

    def test_pressed_again_with_no_answer_it_is_asked_again(self, seed_user, line, page):
        """The tick is what the next case turns on."""
        again = page.press("Transfer", line.id)

        assert len(again.refusals(line.id)) == 1
        assert len(transfers_of(seed_user)) == 1

    def test_is_left_and_another_made_once_he_says_it_is_separate(self, seed_user, line, page):
        """$450.00 + $500.00 = $950.00 leaves Checking (ruling#5258)."""
        separate = f"transfer_separate-{line.id}"

        answer = page.press(
            "Transfer", line.id, typed={separate: page.boxes(line.id, separate)},
        )

        assert answer.ids("done") == [line.id]
        assert sorted(transfer_amount(one) for one in transfers_of(seed_user)) == [
            Decimal("450.00"), MOVED,
        ]


class TestALoan:
    """$400.00 leaving Checking for the car loan, which has to be told which month it pays."""

    @pytest.fixture(name="loan")
    def _loan(self, seed_user, seed_periods):
        """The car loan, its January payment made."""
        loan = create_loan_account(seed_user, db.session, LoanSpec(
            name="Car Loan", principal=Decimal("20300.00"), rate=Decimal("0.06000"), term=60,
            origination_date=date(2025, 12, 22), payment_day=22,
        ))
        create_settled_transfer(
            seed_user, seed_user["account"], loan, seed_periods[1],
            amount=Decimal("401.50"), settled_on=JANUARY, due_date=JANUARY,
        )
        return loan

    @pytest.fixture(name="paid_line")
    def _paid_line(self, seed_user, loan):
        """The bank's $400.00 of February 19."""
        assert loan is not None
        line = a_transfer_line(seed_user, amount="-400.00", posted_on=BANK_DAY)
        db.session.commit()
        return line

    @pytest.mark.parametrize("said_and_due", [(None, FEBRUARY), ("principal", BANK_DAY)])
    def test_is_paid_the_month_the_page_asked(
        self, auth_client, seed_user, loan, paid_line, said_and_due,
    ):
        """February comes picked, since it is unpaid; extra toward principal is due that day."""
        says, due = said_and_due
        month = f"loan_month-{paid_line.id}"
        asked = BankPage.opened(auth_client, seed_user["account"]).pick_account(
            paid_line.id, loan.id,
        )
        assert "Car Loan is a loan. Which month does this pay?" in asked.says(paid_line.id)
        assert asked.ticked(paid_line.id, month) == [FEBRUARY.isoformat()]

        answer = asked.press("Transfer", paid_line.id, typed={
            **_picked(paid_line, loan), **({} if says is None else {month: [says]}),
        })

        assert answer.ids("done") == [paid_line.id]
        (_january, paid) = transfers_of(seed_user)
        assert (paid.to_account_id, transfer_amount(paid), paid.due_date) == (
            loan.id, Decimal("400.00"), due,
        )

    def test_is_asked_after_a_press_that_did_not_say(
        self, auth_client, seed_user, loan, paid_line,
    ):
        """With no script nothing asks as he picks: the line comes back asking, February picked."""
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press(
            "Transfer", paid_line.id, typed=_picked(paid_line, loan), script=False,
        )

        (why,) = answer.refusals(paid_line.id)
        assert "Car Loan is a loan, so this payment has to say which month" in why
        assert match_on(paid_line.id) is None
        assert answer.press("Transfer", paid_line.id, script=False).ids("done") == [paid_line.id]
        assert transfers_of(seed_user)[1].due_date == FEBRUARY
