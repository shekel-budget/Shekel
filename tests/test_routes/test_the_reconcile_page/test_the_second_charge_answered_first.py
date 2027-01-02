"""The second charge of a bill is answered before the first, under the bill's name (step#8039).

**The example**: checking has $1,000.00 and sets $350.00 aside in Unplanned.  Electric is planned
at $120.00, and one file brings the bank's $70.00 of Jan 17 and $50.00 of Jan 19, read on Jan 20.
The newest line is on top, so the $50.00 is answered first: a new envelope called *Electric*.

Whatever state the bill is in, it is asked about.  Said to be for the bill, the $50.00 is matched
to it, and the $70.00 is then the rest of it: the bill took $120.00, Unplanned keeps its $350.00,
and the paycheck ends with $1,000.00 - $350.00 - $120.00 = $530.00.  Said not to be, it comes out
of Unplanned as anything nobody planned does, which keeps $300.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from tests._another_charge import (
    JAN_19,
    a_line,
    bank_took,
    left_in_unplanned,
    repeating_and_paid_in_full,
    repeating_with_both_lines,
)
from tests._bank_page import BankPage
from tests._cards import add_card, give_it_its_payment
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    held,
    paychecks_end,
)
from tests._empty import EMPTY_LIST
from tests._ledger_rows import a_purchase
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import add_txn, freeze_today, one_off_row_of

#: A day after the last saved paycheck, so that a card's payment starting then moves no balance.
_LONG_AFTER = date(2026, 12, 31)


@pytest.fixture(name="books", params=[None, Decimal("120.00"), SEVENTY])
def _books(request, seed_user, seed_periods, monkeypatch):
    """Electric with both of its lines and no answer yet.

    Not paid; marked Paid at its plan; and marked Paid at its first charge, which the page then
    suggests it for.
    """
    freeze_today(monkeypatch, JAN_20)
    return repeating_with_both_lines(seed_user, seed_periods[1], marked=request.param)


def _typed(books, line):
    """What its owner types to put *line* in a new envelope called Electric, under Groceries."""
    return {
        f"envelope_name-{line.id}": "Electric",
        f"category_id-{line.id}": str(books.seed_user["categories"]["Groceries"].id),
    }


def _an_envelope(books, period, name, amount):
    """A one-time envelope of *period* under Groceries, holding *amount* and no purchase."""
    return one_off_row_of(
        period, name=name, amount=amount, is_envelope=True,
        user_id=books.seed_user["user"].id, account_id=books.account.id,
        scenario_id=books.seed_user["scenario"].id,
        transaction_type_id=books.bill.transaction_type_id,
        category_id=books.seed_user["categories"]["Groceries"].id,
    )


def _asked(client, books, *, script=True):
    """The $50.00 after *Make it* was pressed, which recorded nothing and asks about the bill."""
    before = held(books.bill)
    page = BankPage.opened(client, books.account)
    asked = page.press(
        "Make it", books.second.id, typed=_typed(books, books.second), script=script,
    )
    assert len(asked.refusals(books.second.id)) == 1
    assert "Is this for Electric?" in asked.says(books.second.id)
    assert held(books.bill) == before
    assert left_in_unplanned(books) == Decimal("350.00")
    return asked


def _matched_to(page, name, line_id):
    """What *Match* is answered with once *name* is ticked and its new amount agreed to."""
    ticked = page.look(line_id).tick(name, line_id)
    agreed = f"consent-{line_id}"
    return ticked.press("Match", line_id, typed={agreed: ticked.boxes(line_id, agreed)})


class TestItIsForTheBill:
    """The bill takes both charges, whichever was answered first."""

    def test_the_first_charge_is_then_the_rest_of_it(self, auth_client, books):
        """$50.00 matched, $70.00 suggested as the rest, and Unplanned keeps its $350.00."""
        asked = _asked(auth_client, books)

        answer = _matched_to(asked, "Electric", books.second.id)

        assert answer.refusals(books.second.id) == EMPTY_LIST
        assert bank_took(books.bill) == [(JAN_19, FIFTY)]
        page = BankPage.opened(auth_client, books.account)
        assert "the rest of Electric, $70.00 of $120.00" in page.row(books.first.id)
        assert books.first.id in page.press("Yes", books.first.id).ids("done")
        assert sorted(bank_took(books.bill)) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]
        assert left_in_unplanned(books) == Decimal("350.00")
        assert paychecks_end(books.bill) == Decimal("530.00")

    def test_says_what_it_is(self, auth_client, books):
        """The bill is named with its figure, and the answers are yes and no."""
        said = _asked(auth_client, books).says(books.second.id)

        assert "It is It isn't" in said
        assert "Could it be this one?" not in said and "It's this one" not in said


@pytest.mark.parametrize("script", [True, False])
def test_it_is_something_extra(auth_client, books, script):
    """Pressed again as it was, it is an item of its own, and the bill is not touched."""
    before = held(books.bill)
    asked = _asked(auth_client, books, script=script)

    answer = asked.press("Make it", books.second.id, script=script)

    assert books.second.id in answer.ids("done")
    assert held(books.bill) == before
    assert left_in_unplanned(books) == Decimal("300.00")


def test_on_the_card(auth_client, seed_user, seed_periods, monkeypatch):
    """The bill is planned on Checking and was put on the card, whose file brings both."""
    freeze_today(monkeypatch, JAN_20)
    books = repeating_and_paid_in_full(seed_user, seed_periods[1], on_a_card=True)
    give_it_its_payment(books.account, seed_user["account"], since=_LONG_AFTER)
    db.session.commit()

    asked = _asked(auth_client, books)
    _matched_to(asked, "Electric (budgeted on Checking)", books.second.id)
    page = BankPage.opened(auth_client, books.account)
    page.press("Yes", books.first.id)

    assert sorted(bank_took(books.bill)) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]
    assert left_in_unplanned(books) == Decimal("350.00")


def test_a_bill_on_another_account_is_named_and_cannot_be_matched_here(
    auth_client, seed_user, seed_periods, monkeypatch,
):
    """Planned on Checking and not marked, it has to be put on the card first."""
    freeze_today(monkeypatch, JAN_20)
    books = repeating_with_both_lines(seed_user, seed_periods[1], marked=None)
    card = add_card(seed_user)
    give_it_its_payment(card, seed_user["account"], since=_LONG_AFTER)
    line = a_bank_line(
        seed_user, an_import(seed_user, account=card), amount="-50.00", posted_on=JAN_19,
        description="POWER CO",
    )
    db.session.commit()

    asked = BankPage.opened(auth_client, card).press("Make it", line.id, typed=_typed(books, line))

    said = asked.says(line.id)
    assert "Is this for Electric?" in said
    assert "Electric ($120.00) is planned on Checking" in said
    assert "It is " not in said and "It isn't" in said
    assert asked.press("Make it", line.id).ids("done") == [line.id]


class TestSeveralItems:
    """The line could be more than one of his items."""

    @pytest.fixture(name="planned")
    def _planned(self, seed_user, seed_periods, monkeypatch):
        """Electric, not paid, with both of its lines."""
        freeze_today(monkeypatch, JAN_20)
        return repeating_with_both_lines(seed_user, seed_periods[1], marked=None)

    def test_bills_of_one_name_are_one_question(self, auth_client, planned, seed_periods):
        """Another Electric of $95.00 is planned for the next paycheck, and each is listed."""
        add_txn(db.session, planned.seed_user, seed_periods[2], "Electric", "95.00")
        db.session.commit()

        said = BankPage.opened(auth_client, planned.account).press(
            "Make it", planned.second.id, typed=_typed(planned, planned.second),
        ).says(planned.second.id)

        assert "Is this for Electric?" in said
        assert "Electric $120.00, planned in the 01/16 - 01/29 paycheck" in said
        assert "Electric $95.00, planned in the 01/30 - 02/12 paycheck" in said
        assert "It's one of these None of these" in said

    def test_an_envelope_of_the_name_is_not_what_is_asked_about(
        self, auth_client, planned, seed_periods,
    ):
        """This paycheck has an Electric to spend from too, and the typed name could be either."""
        _an_envelope(planned, seed_periods[1], "Electric", "80.00")
        db.session.commit()

        said = BankPage.opened(auth_client, planned.account).press(
            "Make it", planned.second.id, typed=_typed(planned, planned.second),
        ).says(planned.second.id)

        assert "Is this for Electric? Electric $120.00" in said

    def test_bills_of_two_names_are_not_one_bill(self, auth_client, planned, seed_periods):
        """A $95.00 bill called what the store is stands beside Electric, and neither is named."""
        add_txn(db.session, planned.seed_user, seed_periods[1], "Power Co", "95.00")
        line = a_line(planned, "-45.00", merchant="Power Co")

        said = BankPage.opened(auth_client, planned.account).press(
            "Make it", line.id, typed=_typed(planned, line),
        ).says(line.id)

        assert "Could it be one of these, or part of one?" in said
        assert "Is this for" not in said

    @pytest.mark.parametrize("amount, asks", [
        ("-45.00", "Could it be one of these, or part of one?"),
        ("-130.00", "Could it be one of these?"),
    ])
    def test_a_bill_among_other_items_may_be_more_than_the_line(
        self, auth_client, planned, seed_periods, amount, asks,
    ):
        """A $48.00 purchase named for the store is beside the $120.00 bill.

        $45.00 could be part of the bill, and $130.00 is more than all of it.
        """
        groceries = _an_envelope(planned, seed_periods[1], "Groceries", "300.00")
        a_purchase(
            planned.seed_user, groceries, amount="48.00", description="Power Co",
            purchased_on=JAN_19,
        )
        line = a_line(planned, amount, merchant="Power Co")

        said = BankPage.opened(auth_client, planned.account).press(
            "Make it", line.id, typed=_typed(planned, line),
        ).says(line.id)

        assert asks in said
