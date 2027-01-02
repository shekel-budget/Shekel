"""Reconcile puts a charge with the paid bill it is more of (step#8039, ruling#8048).

**The example**: checking has $1,000.00 and sets $350.00 aside in Unplanned.  Electric is planned
at $120.00, the bank took $70.00 on Jan 17 and that line is matched, and a charge of Jan 19
waits.  It is read on Jan 20.  Whatever it comes to, Unplanned keeps its $350.00, and a charge
of $50.00 ends the paycheck with $1,000.00 - $350.00 - $120.00 = $530.00.
"""

import logging
from decimal import Decimal

import pytest

from app.extensions import db
from app.utils.log_events import EVT_STATEMENT_BATCH_APPLIED
from tests._another_charge import (
    JAN_19,
    a_line,
    bank_took,
    electric_and_a_statement,
    left_in_unplanned,
    repeating_and_paid_in_full,
    taken_short,
)
from tests._bank_page import BankPage
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    paychecks_end,
)
from tests._empty import EMPTY_TUPLE
from tests._events import (
    match_on,
    matched,
    matches,
    payment_of,
    purchases_of,
    unmatched,
)
from tests._ledger_rows import a_purchase
from tests._test_helpers import freeze_today, one_off_row_of


@pytest.fixture(name="books", params=["checking", "card"])
def _books(request, seed_user, seed_periods, monkeypatch):
    """Electric, Paid at $120.00 and made $70.00 by its line; $350.00 in Unplanned."""
    freeze_today(monkeypatch, JAN_20)
    books = repeating_and_paid_in_full(
        seed_user, seed_periods[1], on_a_card=request.param == "card",
    )
    matched(books.first, payment_of(books.bill), difference=FIFTY)
    db.session.commit()
    return books


@pytest.fixture(name="on_checking")
def _on_checking(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00, Paid by a line of $70.00, and an import to hold more lines."""
    freeze_today(monkeypatch, JAN_20)
    books = electric_and_a_statement(seed_user, seed_periods)
    taken_short(books)
    return books


def _groceries(books):
    """An open envelope of the paycheck the lines are in."""
    return one_off_row_of(
        books.periods[1], name="Groceries", amount="300.00", is_envelope=True,
        user_id=books.seed_user["user"].id, account_id=books.account.id,
        scenario_id=books.seed_user["scenario"].id,
        transaction_type_id=books.bill.transaction_type_id,
    )


class TestTheRestOfABill:
    """The line says so, with Yes and No."""

    @pytest.mark.parametrize("script", [True, False])
    def test_yes_adds_it_to_the_bill(self, auth_client, books, script):
        """Electric reads both charges, Unplanned is not touched, and Done names the bill."""
        ends = Decimal(
            "530.00" if books.account is books.seed_user["account"] else "650.00",
        )
        page = BankPage.opened(auth_client, books.account)
        assert page.ids("alone") == [books.second.id]
        assert "the rest of Electric, $50.00 of $120.00" in page.row(books.second.id)

        answer = page.press("Yes", books.second.id, script=script)

        assert books.second.id in answer.ids("done")
        assert "Electric" in answer.row(books.second.id)
        assert bank_took(books.bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]
        assert purchases_of(books.bill) == EMPTY_TUPLE
        assert left_in_unplanned(books) == Decimal("350.00")
        assert paychecks_end(books.bill) == ends

    def test_yes_is_logged_as_one_answer(self, auth_client, books, caplog):
        """One act, saved, which added one charge to a bill."""
        page = BankPage.opened(auth_client, books.account)

        with caplog.at_level(logging.INFO):
            page.press("Yes", books.second.id)

        (entry,) = [
            one for one in caplog.records
            if getattr(one, "event", None) == EVT_STATEMENT_BATCH_APPLIED
        ]
        assert (
            entry.item_count, entry.applied_count, entry.bill_charge_count,
            entry.recorded_count, entry.refused_count,
        ) == (1, 1, 1, 0, 0)

    def test_no_shows_every_other_choice_and_not_the_bill_again(self, auth_client, books):
        """The Yes is the one way to say it on that line."""
        page = BankPage.opened(auth_client, books.account)

        assert "Not that. It is:" in page.says(books.second.id)
        assert "More of Electric" not in page.buttons(books.second.id)


class TestAnyOtherCharge:
    """A button for the bill, before his envelopes."""

    @pytest.mark.parametrize("amount", ["60.00", "30.00"])
    def test_more_of_the_bill(self, auth_client, on_checking, amount):
        """The bill comes to what the bank took, over what was planned or under it."""
        _groceries(on_checking)
        line = a_line(on_checking, f"-{amount}")
        page = BankPage.opened(auth_client, on_checking.account)
        assert page.ids("unanswered") == [line.id]
        assert page.buttons(line.id)[:2] == ["More of Electric", "Groceries"]
        assert "$70.00 of $120.00, Jan 17" in page.says(line.id)

        answer = page.press("More of Electric", line.id)

        assert answer.ids("done") == [line.id]
        assert bank_took(on_checking.bill) == [(JAN_17, SEVENTY), (JAN_19, Decimal(amount))]

    def test_no_button_on_a_line_with_no_such_bill(self, auth_client, on_checking):
        """Once Electric has all of its $120.00."""
        first, second = a_line(on_checking), a_line(on_checking, "-20.00")
        page = BankPage.opened(auth_client, on_checking.account)
        assert "More of Electric" in page.buttons(second.id)

        page.press("Yes", first.id)

        after = BankPage.opened(auth_client, on_checking.account)
        assert "More of Electric" not in after.buttons(second.id)


class TestAPressThatIsRefused:
    """Nothing is saved, and the line comes back saying why."""

    def test_money_he_wrote_down_while_the_page_was_open(self, auth_client, on_checking):
        """He is asked about the $60.00 first; the bill he pressed is still marked, and pressed
        again it is saved, once."""
        line = a_line(on_checking, "-55.00", merchant="Power Co")
        page = BankPage.opened(auth_client, on_checking.account)
        a_purchase(
            on_checking.seed_user, _groceries(on_checking), amount="60.00",
            description="Power Co", purchased_on=JAN_19,
        )
        db.session.commit()

        asked = page.press("More of Electric", line.id)

        assert len(asked.refusals(line.id)) == 1
        assert "Could it be this one?" in asked.says(line.id)
        (marked,) = asked.line(line.id).inside("bank-picked")
        assert "More of Electric" in marked.text()
        assert bank_took(on_checking.bill) == [(JAN_17, SEVENTY)]
        assert asked.look(line.id).status == 200
        assert asked.press("More of Electric", line.id).ids("done") == [line.id]
        assert bank_took(on_checking.bill) == [(JAN_17, SEVENTY), (JAN_19, Decimal("55.00"))]

    def test_the_bills_first_match_undone_while_the_page_was_open(self, auth_client, on_checking):
        """Its $70.00 has no line now, so this charge could be it: the bill is offered no more."""
        line = a_line(on_checking, "-55.00")
        page = BankPage.opened(auth_client, on_checking.account)
        (first,) = matches()
        unmatched(first)
        db.session.commit()

        answer = page.press("More of Electric", line.id)

        (why,) = answer.refusals(line.id)
        assert "have not shown yet" in why
        assert "More of Electric" not in answer.buttons(line.id)
        assert match_on(line.id) is None

    def test_another_owners_bill(
        self, auth_client, on_checking, seed_second_user, seed_second_periods,
    ):
        """A form naming it is answered as one that names nothing is, and theirs is as it was."""
        theirs = taken_short(electric_and_a_statement(seed_second_user, seed_second_periods))
        line = a_line(on_checking, "-55.00")
        door, fields = BankPage.opened(auth_client, on_checking.account).sent(
            "More of Electric", line.id,
        )
        sent = {**dict(fields), f"destination-{line.id}": f"bill:{theirs.id}"}

        answer = BankPage.answering(
            auth_client, auth_client.post(door, data=sent, headers={"HX-Request": "true"}),
        )

        (why,) = answer.refusals(line.id)
        assert "no longer there" in why
        assert bank_took(theirs) == [(JAN_17, SEVENTY)]
        assert match_on(line.id) is None
