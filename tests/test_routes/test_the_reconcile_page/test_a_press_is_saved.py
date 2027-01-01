"""What one press saves, and what it is answered with.

step#7759, ruling#7756: an answer is saved as it is pressed.  Each case presses a button the page
drew, sends exactly what a browser would, and checks the money the books then hold beside what
the line says of itself.
"""

import logging
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.utils.log_events import EVT_STATEMENT_BATCH_APPLIED
from tests._card_items import CASH_BACK_ITEM_NAME
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import (
    Kind,
    all_events,
    event,
    match_on,
    matches,
    payment_of,
    purchases_of,
)
from tests._filed_lines import a_one_off_envelope, an_envelope
from tests._made_transfers import a_card, a_savings
from tests._plans import a_plan
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import a_later_period
from tests._bank_page import BankPage
from tests.test_routes.test_the_reconcile_page._lines import (
    POSTED,
    a_bill_and_its_line,
    a_line,
    a_purchase_the_bank_has_at,
)


def _pressed(answer, *lines):
    """Check that a press was answered with exactly *lines*, all done, each in its own place."""
    assert answer.status == 200
    assert sorted(answer.ids("done")) == sorted(line.id for line in lines)
    assert len(answer.tree.children) == len(lines), "a press redraws only the lines it pressed"


class TestYes:
    """The match the page suggests is right."""

    def test_the_shared_yes_saves_every_line_still_ticked(self, auth_client, seed_user):
        """Two bills paid by one press; the third line, taken out with No, is not touched."""
        power, power_line = a_bill_and_its_line(seed_user)
        water, water_line = a_bill_and_its_line(seed_user, "Water", "City Water", "61.00")
        rent, rent_line = a_bill_and_its_line(seed_user, "Rent", "Landlord", "950.00")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Yes, all 3", typed={f"act-{rent_line.id}": EMPTY_LIST})

        _pressed(answer, power_line, water_line)
        assert (payment_of(power).amount, payment_of(water).amount) == (
            Decimal("180.00"), Decimal("61.00"),
        )
        assert payment_of(power).side.bank_day.day == POSTED
        assert (payment_of(rent), match_on(rent_line.id)) == (None, None)

    def test_a_line_of_its_own_takes_the_banks_amount(self, auth_client, seed_user):
        """He typed $50.00 and the bank took $50.13."""
        bought, line = a_purchase_the_bank_has_at(seed_user, an_envelope(seed_user), "50.13")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Yes", line.id)

        _pressed(answer, line)
        assert "Groceries" in answer.row(line.id)
        assert event(bought.ref).amount == Decimal("50.13")
        assert match_on(line.id).event_refs == {bought.ref}

    def test_what_a_stores_rule_would_do_is_done(self, auth_client, seed_user):
        """An import left it for him; the rule puts Kroger in Groceries."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Kroger", template_id=groceries.template_id)
        line = a_line(seed_user, "Kroger", "-41.10")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Yes", line.id)

        _pressed(answer, line)
        (bought,) = purchases_of(groceries)
        assert (bought.amount, bought.description) == (Decimal("41.10"), "Kroger")

    def test_a_rule_naming_an_envelope_the_paycheck_has_not_makes_it(
        self, auth_client, seed_user,
    ):
        """The rule says Lunches, filed under Groceries, and this paycheck has none."""
        a_rule(
            seed_user, "La Cocina", envelope_name="Lunches",
            category_id=seed_user["categories"]["Groceries"].id,
        )
        line = a_line(seed_user, "La Cocina", "-31.34")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Yes", line.id)

        _pressed(answer, line)
        assert "Lunches" in answer.row(line.id)
        (bought,) = all_events()
        assert (bought.kind, bought.amount) == (Kind.PURCHASE, Decimal("31.34"))


    def test_a_rule_naming_an_envelope_of_another_paycheck_puts_it_in_this_one(
        self, auth_client, seed_user,
    ):
        """He made Amazon once, for his first paycheck; the line is in the next one."""
        first = a_one_off_envelope(seed_user, name="Amazon")
        later = a_later_period(seed_user)
        a_rule(seed_user, "Amazon", template_id=first.template_id)
        line = a_line(seed_user, "Amazon", "-22.10", posted_on=later.start_date)
        page = BankPage.opened(auth_client, seed_user["account"])
        assert "Amazon" in page.row(line.id)

        _pressed(page.press("Yes", line.id), line)

        db.session.expire_all()
        (placed,) = db.session.query(Transaction).filter_by(
            template_id=first.template_id, pay_period_id=later.id,
        )
        assert [one.amount for one in purchases_of(placed)] == [Decimal("22.10")]
        assert purchases_of(first) == EMPTY_TUPLE

    def test_a_rule_says_what_kind_of_income_it_is(self, auth_client, seed_user):
        """The rule files a dividend under Salary; without one the button says *no category*."""
        account = seed_user["account"]
        line = a_line(seed_user, "Dividend Paid", "15.00")
        before = BankPage.opened(auth_client, account)
        assert before.buttons(line.id) == ["Money in", "Skip"]
        assert "no category" in before.says(line.id)
        salary = seed_user["categories"]["Salary"]
        a_rule(seed_user, "Dividend Paid", income_category_id=salary.id)
        db.session.commit()
        page = BankPage.opened(auth_client, account)
        assert salary.display_name in page.row(line.id)

        _pressed(page.press("Yes", line.id), line)

        db.session.expire_all()
        (item,) = db.session.query(Transaction).all()
        assert item.category_id == salary.id


class TestWhereItGoes:
    """A line with no match, put somewhere with one press."""

    def test_an_envelope_of_its_paycheck(self, auth_client, seed_user):
        """The purchase is the bank's: its store, its day and its amount."""
        groceries = an_envelope(seed_user)
        line = a_line(seed_user, "La Cocina", "-31.34")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Groceries", line.id)

        _pressed(answer, line)
        assert "La Cocina" in answer.row(line.id) and "Groceries" in answer.row(line.id)
        (bought,) = purchases_of(groceries)
        assert (bought.amount, bought.happened_on) == (Decimal("31.34"), POSTED)
        assert match_on(line.id).event_refs == {bought.ref}

    def test_an_envelope_he_has_never_had(self, auth_client, seed_user):
        """The box offers the store's name, and he types his own."""
        line = a_line(seed_user, "La Cocina", "-31.34")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Make it", line.id, typed={
            f"envelope_name-{line.id}": "Date night",
            f"category_id-{line.id}": seed_user["categories"]["Groceries"].id,
        })

        _pressed(answer, line)
        assert "Date night" in answer.row(line.id)
        (bought,) = all_events()
        assert bought.amount == Decimal("31.34")

    def test_an_envelope_another_paycheck_has(self, auth_client, seed_user):
        """He had Haircuts in his first paycheck; the line is in the next one, which gets its
        own."""
        earlier = a_one_off_envelope(seed_user, name="Haircuts")
        line = a_line(
            seed_user, "Sport Clips", "-28.00", posted_on=a_later_period(seed_user).start_date,
        )
        page = BankPage.opened(auth_client, seed_user["account"])
        destination = f"destination-{line.id}"

        answer = page.press("Put it there", line.id, typed={
            destination: page.offers(line.id, destination)["Haircuts (Family: Groceries)"],
        })

        _pressed(answer, line)
        assert "Haircuts" in answer.row(line.id)
        assert purchases_of(earlier) == EMPTY_TUPLE
        (bought,) = all_events()
        assert bought.amount == Decimal("28.00")

    def test_money_in(self, auth_client, seed_user):
        """Interest the bank paid, which no paycheck planned."""
        line = a_line(seed_user, "Interest Paid", "1.25")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Money in", line.id)

        _pressed(answer, line)
        (came_in,) = all_events()
        assert (came_in.kind, came_in.amount) == (Kind.PAYMENT, Decimal("1.25"))
        assert "+$1.25" in answer.row(line.id)

    def test_a_transfer(self, auth_client, seed_user):
        """$500.00 to his savings."""
        savings = a_savings(seed_user)
        line = a_line(seed_user, "Online Transfer", "-500.00")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press(
            "Transfer", line.id, typed={f"other_account-{line.id}": savings.id},
        )

        _pressed(answer, line)
        assert "Transfer to Rainy Day" in answer.row(line.id)
        (moved,) = all_events()
        assert [side.account_id for side in moved.sides] == [
            seed_user["account"].id, savings.id,
        ]
        assert moved.amount == Decimal("500.00")

    def test_skip(self, auth_client, seed_user):
        """It goes with nothing here, and no money is recorded."""
        line = a_line(seed_user, "Fee Refund", "3.00")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Skip", line.id)

        _pressed(answer, line)
        assert "skipped" in answer.row(line.id)
        assert (all_events(), matches()) == (EMPTY_TUPLE, EMPTY_TUPLE)


class TestOnACard:
    """What only a credit card's statement has."""

    def test_a_fee_goes_under_the_cards_own_item(self, auth_client, seed_user):
        """Not in an envelope of his."""
        card = a_card(seed_user)
        line = a_line(seed_user, "Past Due Fee", "-29.00", account=card)
        page = BankPage.opened(auth_client, card)

        answer = page.press("Fee", line.id)

        _pressed(answer, line)
        (charged,) = all_events()
        assert (charged.kind, charged.amount) == (Kind.PURCHASE, Decimal("29.00"))
        assert charged.side.account_id == card.id

    def test_cash_back_goes_under_the_cards_own_item(self, auth_client, seed_user):
        """The card's statement calls it cash back, and the app says which item holds it."""
        card = a_card(seed_user)
        line = a_bank_line(
            seed_user,
            an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
            amount="12.50", posted_on=POSTED, description="CASH BACK", merchant="CASH BACK",
        )
        db.session.commit()
        page = BankPage.opened(auth_client, card)

        answer = page.press("Cash back", line.id)

        _pressed(answer, line)
        assert CASH_BACK_ITEM_NAME in answer.row(line.id)
        (redeemed,) = all_events()
        assert redeemed.amount == Decimal("-12.50")


class TestOnMyGridAlready:
    """The items a line could be, fetched when he looks at them."""

    @pytest.fixture(name="storage")
    def _storage(self, seed_user):
        """A $75.00 bill nothing suggests for the $74.10 line at another store, and the line."""
        return a_plan(seed_user, "Storage", "75.00"), a_line(seed_user, "Public Lockers", "-74.10")

    def test_the_list_is_fetched_with_the_lines_own_form(self, auth_client, seed_user, storage):
        """Nothing is saved by looking, or by a tick."""
        bill, line = storage
        page = BankPage.opened(auth_client, seed_user["account"])

        listed = page.look(line.id)
        ticked = listed.tick("Storage", line.id)

        assert "Storage" in listed.named(f"items-{line.id}").text()
        assert "Match" not in listed.buttons(line.id)
        assert (
            "Your bank has $74.10. What is ticked comes to $75.00, a difference of +$0.90."
            in ticked.named(f"items-{line.id}").text()
        )
        assert (payment_of(bill), matches()) == (None, EMPTY_TUPLE)

    def test_the_items_he_ticks_are_matched(self, auth_client, seed_user):
        """One line that paid two bills: $50.00 and $24.10 are the bank's $74.10."""
        water, trash = a_plan(seed_user, "Water", "50.00"), a_plan(seed_user, "Trash", "24.10")
        line = a_line(seed_user, "Town of Garner", "-74.10")
        page = BankPage.opened(auth_client, seed_user["account"])

        ticked = page.look(line.id).tick("Water", line.id).tick("Trash", line.id)

        assert "What is ticked comes to exactly what your bank has." in ticked.html
        answer = ticked.press("Match", line.id)
        _pressed(answer, line)
        assert "Water and Trash" in answer.row(line.id)
        assert (payment_of(water).amount, payment_of(trash).amount) == (
            Decimal("50.00"), Decimal("24.10"),
        )

    def test_a_search_reaches_an_item_of_another_paycheck(self, auth_client, seed_user):
        """The list holds the line's own paycheck, and looking for a name widens it."""
        a_plan(seed_user, "Storage", "75.00")
        line = a_line(
            seed_user, "Lockers", "-74.10", posted_on=a_later_period(seed_user).start_date,
        )
        listed = BankPage.opened(auth_client, seed_user["account"]).look(line.id)
        assert "Storage" not in listed.items(line.id)

        found = listed.look(line.id, typed={f"q-{line.id}": "stor"})

        assert list(found.items(line.id)) == ["Storage"]


class TestWhatIsLogged:
    """One entry a press, counting what it did."""

    @staticmethod
    def _counted(caplog):
        """Return what the one entry counts: ``(answers, saved, refused, moved, cash back)``."""
        (entry,) = [
            one for one in caplog.records
            if getattr(one, "event", None) == EVT_STATEMENT_BATCH_APPLIED
        ]
        assert (
            entry.recorded_count, entry.deposited_count, entry.skipped_count,
            entry.residual_count, entry.uncategorized_count,
        ) == (0, 0, 0, 0, 0)
        return (
            entry.item_count, entry.applied_count, entry.refused_count,
            entry.transferred_count, entry.redeemed_count,
        )

    def test_a_transfer(self, auth_client, seed_user, caplog):
        """One answer, saved, and one transfer."""
        savings = a_savings(seed_user)
        line = a_line(seed_user, "Online Transfer", "-500.00")
        page = BankPage.opened(auth_client, seed_user["account"])

        with caplog.at_level(logging.INFO):
            page.press("Transfer", line.id, typed={f"other_account-{line.id}": savings.id})

        assert self._counted(caplog) == (1, 1, 0, 1, 0)

    def test_cash_back(self, auth_client, seed_user, caplog):
        """Money it moved is counted, though no envelope and no income has it."""
        card = a_card(seed_user)
        line = a_bank_line(
            seed_user,
            an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
            amount="15.00", posted_on=POSTED, description="CASH BACK", merchant="CASH BACK",
        )
        db.session.commit()
        page = BankPage.opened(auth_client, card)

        with caplog.at_level(logging.INFO):
            page.press("Cash back", line.id)

        assert self._counted(caplog) == (1, 1, 0, 0, 1)
