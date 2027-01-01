"""A match the books refuse for what he ticked: what the line then says and asks.

The deposit is $2,573.43 for a salary of $2,473.38 and a $100.00 allowance.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.services.row_valuation import settled_figure
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import matches
from tests._ledger_rows import a_transaction
from tests.test_routes._reconcile_page import ReconcilePage, a_payroll_deposit
from tests.test_routes.test_the_reconcile_page._lines import a_line

_SALARY, _ALLOWANCE = "2473.38", "100.00"


class TestAnotherItemTickedJustBeforeMatch:
    """He agreed to one difference, ticked another item, and pressed before the list caught up."""

    @staticmethod
    def _pressed(page, line, agreed):
        """Agree to *agreed* over the salary alone, tick the allowance too, and press Match."""
        rows = f"rows-{line.id}"
        page.picks(line, _SALARY).redraws(line, **{f"consent-{line.id}": [agreed]})
        assert page.page.ticked(line.id, f"consent-{line.id}") == [agreed]
        return page.is_refused(line, **{rows: page.page.boxes(line.id, rows)})

    def test_the_difference_is_another_one(self, auth_client, seed_user):
        """$100.05 was agreed to; the two leave $0.05, and he is asked about that."""
        line, _salary, _allowance = a_payroll_deposit(seed_user)
        page = ReconcilePage(auth_client, seed_user["account"])

        why = self._pressed(page, line, "100.05")

        assert "+$100.05 and now comes to +$0.05. Choose again what to do with" in why
        assert not matches()
        assert len(page.page.ticked(line.id, f"rows-{line.id}")) == 2
        assert page.page.ticked(line.id, f"consent-{line.id}") == EMPTY_LIST

    def test_there_is_no_difference_any_more(self, auth_client, seed_user):
        """$2,573.38 is the two exactly, so Match pressed again saves it."""
        line, salary, _allowance = a_payroll_deposit(seed_user, amount="2573.38")
        page = ReconcilePage(auth_client, seed_user["account"])

        why = self._pressed(page, line, "100.00")

        assert "+$100.00 and now adds up exactly. Press Match again to record it." in why
        page.matches(line)
        assert settled_figure(salary) == Decimal("2473.38")


def test_money_that_moved_the_other_way_has_no_match_to_press(auth_client, seed_user):
    """A $45.00 bill ticked for a deposit: the list says why, and offers no Match."""
    line, _salary, _allowance = a_payroll_deposit(seed_user)
    a_transaction(seed_user, name="Water", amount="45.00")
    db.session.commit()

    page = ReconcilePage(auth_client, seed_user["account"]).picks(line, "-45.00")

    (why,) = page.page.refusals(line.id)
    assert "they are not the same movement" in why
    assert "Match" not in page.page.buttons(line.id)


@pytest.mark.parametrize("script", [True, False], ids=["script", "no script"])
def test_an_item_he_picked_over_the_suggested_one_stays_picked(auth_client, seed_user, script):
    """Water is suggested for the $45.00 and he ticks Gas, $40.00: refused for the $5.00.

    The line comes back on Gas; drawn afresh it is the suggestion again.
    """
    water = a_transaction(seed_user, name="Water", amount="45.00")
    gas = a_transaction(seed_user, name="Gas", amount="40.00")
    line = a_line(seed_user, "City Water", "-45.00")
    page = ReconcilePage(
        auth_client, seed_user["account"], script=script, **({} if script else {"open": line.id}),
    )
    assert line.id in page.page.ids("together")
    rows = f"rows-{line.id}"
    if script:
        page.redraws(line)
    picked = [value for value in page.page.boxes(line.id, rows) if f":{gas.id}:" in value]

    why = page.is_refused(line, **{rows: picked})

    assert "of $0.00 and now comes to $5.00. Choose again what to do with" in why
    assert page.page.ticked(line.id, rows) == picked
    assert (settled_figure(water), settled_figure(gas), matches()) == (None, None, EMPTY_TUPLE)
    fresh = ReconcilePage(auth_client, seed_user["account"])
    assert fresh.page.ids("together") == [line.id]
