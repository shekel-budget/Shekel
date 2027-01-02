"""Reconcile asks when a new item would have a paid bill's name (step#8039).

**The example**: checking has $1,000.00 and sets $350.00 aside in Unplanned.  Electric is planned
at $120.00, the bank took $70.00 on Jan 17 and that line is matched, and a charge of Jan 19 waits.
Its owner types *Electric* for a new envelope, read on Jan 20.  More of the bill leaves Unplanned
its $350.00; something extra comes out of it.
"""

from decimal import Decimal

import pytest

from app.extensions import db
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
)
from tests._empty import EMPTY_LIST
from tests._events import matched, payment_of
from tests._ledger_rows import a_purchase
from tests._test_helpers import freeze_today, one_off_row_of

_TWENTY = Decimal("20.00")


@pytest.fixture(name="books")
def _books(seed_user, seed_periods, monkeypatch):
    """Electric, Paid at $120.00 and made $70.00 by its line; $350.00 in Unplanned."""
    freeze_today(monkeypatch, JAN_20)
    books = repeating_and_paid_in_full(seed_user, seed_periods[1])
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


def _typed(books, line, name="Electric"):
    """What its owner types to put *line* in a new envelope called *name*, under Groceries."""
    return {
        f"envelope_name-{line.id}": name,
        f"category_id-{line.id}": str(books.seed_user["categories"]["Groceries"].id),
    }


@pytest.mark.parametrize("script", [True, False])
class TestHeTypesTheBillsName:
    """The line comes back asking, and either answer is one press."""

    def _asked(self, client, books, line, script):
        """The line after *Electric* was typed for a new envelope and *Make it* pressed."""
        page = BankPage.opened(client, books.account)
        asked = page.press("Make it", line.id, typed=_typed(books, line), script=script)
        (refusal,) = asked.refusals(line.id)
        assert "Electric is also the name of a bill your bank took." in refusal
        assert "Is this more of Electric?" in asked.says(line.id)
        assert bank_took(books.bill) == [(JAN_17, SEVENTY)]
        return asked

    def test_more_of_the_bill(self, auth_client, on_checking, script):
        """The bill takes it, and the button for it is there once."""
        line = a_line(on_checking, "-20.00")
        asked = self._asked(auth_client, on_checking, line, script)

        answer = asked.press("More of Electric", line.id, script=script)

        assert line.id in answer.ids("done")
        assert bank_took(on_checking.bill) == [(JAN_17, SEVENTY), (JAN_19, _TWENTY)]

    def test_something_extra(self, auth_client, on_checking, script):
        """An item of its own, called what he typed."""
        line = a_line(on_checking, "-20.00")
        asked = self._asked(auth_client, on_checking, line, script)

        answer = asked.press("Something extra", line.id, script=script)

        assert line.id in answer.ids("done")
        assert "Electric" in answer.row(line.id)
        assert bank_took(on_checking.bill) == [(JAN_17, SEVENTY)]


class TestHeHasAnsweredAlready:
    """Nothing is asked twice."""

    def test_a_no_to_the_rest_of_the_bill(self, auth_client, books):
        """*The rest of Electric?*  No.  So an Electric he then makes is something extra."""
        page = BankPage.opened(auth_client, books.account)
        assert "the rest of Electric, $50.00 of $120.00" in page.row(books.second.id)

        answer = page.press("Make it", books.second.id, typed=_typed(books, books.second))

        assert answer.refusals(books.second.id) == EMPTY_LIST
        assert books.second.id in answer.ids("done")
        assert bank_took(books.bill) == [(JAN_17, SEVENTY)]
        assert left_in_unplanned(books) == Decimal("300.00")

    def test_the_bill_then_an_item_he_has_already(self, auth_client, on_checking):
        """Refused once more over a purchase written down since, his answer is still sent."""
        line = a_line(on_checking, "-20.00")
        asked = BankPage.opened(auth_client, on_checking.account).press(
            "Make it", line.id, typed=_typed(on_checking, line),
        )
        groceries = one_off_row_of(
            on_checking.periods[1], name="Groceries", amount="300.00", is_envelope=True,
            user_id=on_checking.seed_user["user"].id, account_id=on_checking.account.id,
            scenario_id=on_checking.seed_user["scenario"].id,
            transaction_type_id=on_checking.bill.transaction_type_id,
        )
        a_purchase(
            on_checking.seed_user, groceries, amount="20.00", description="Power Co",
            purchased_on=JAN_19,
        )
        db.session.commit()

        again = asked.press("Something extra", line.id)

        (refusal,) = again.refusals(line.id)
        assert "Electric is also the name" not in refusal
        assert "Is this more of Electric?" not in again.says(line.id)
        sent = again.sent("Make it", line.id, typed=_typed(on_checking, line))[1]
        assert (f"extra-{line.id}", str(on_checking.bill.id)) in sent
        assert bank_took(on_checking.bill) == [(JAN_17, SEVENTY)]


def test_another_envelope_of_the_name_is_asked_about_too(auth_client, on_checking):
    """One he made before is picked from the list, and the same two answers stand."""
    one_off_row_of(
        on_checking.periods[0], name="Electric", amount="80.00", is_envelope=True,
        user_id=on_checking.seed_user["user"].id, account_id=on_checking.account.id,
        scenario_id=on_checking.seed_user["scenario"].id,
        transaction_type_id=on_checking.bill.transaction_type_id,
    )
    line = a_line(on_checking, "-20.00")
    page = BankPage.opened(auth_client, on_checking.account)
    (picked,) = page.offers(line.id, f"destination-{line.id}").values()

    asked = page.press("Put it there", line.id, typed={f"destination-{line.id}": picked})
    assert "Is this more of Electric?" in asked.says(line.id)
    answer = asked.press("Something extra", line.id)

    assert line.id in answer.ids("done")
    assert bank_took(on_checking.bill) == [(JAN_17, SEVENTY)]
