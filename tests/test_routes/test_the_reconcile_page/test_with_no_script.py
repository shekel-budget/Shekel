"""The page in a browser that runs no script: every press is answered with the page.

step#7759.  htmx draws the lines a press answered over themselves; without it the same form goes
to the same address, and what comes back is the whole page, holding what it held.
"""

from decimal import Decimal

from app.services.statement_match import skip_line
from app.extensions import db
from tests._empty import EMPTY_TUPLE
from tests._events import event, match_on, matches, payment_of, purchases_of
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase
from tests._plans import a_plan
from tests.test_routes._bank_page import BankPage
from tests.test_routes.test_the_reconcile_page._lines import a_bill_and_its_line, a_line


def test_a_press_is_answered_with_the_page(auth_client, seed_user):
    """The line is under Done, and the other line still waits."""
    groceries = an_envelope(seed_user)
    line = a_line(seed_user, "La Cocina", "-31.34")
    other = a_line(seed_user, "Publix", "-12.00")
    page = BankPage.opened(auth_client, seed_user["account"])

    answer = page.press("Groceries", line.id, script=False)

    assert (answer.ids("unanswered"), answer.ids("done")) == ([other.id], [line.id])
    assert "1 line needs you" in answer.named("bank-sums").text()
    (bought,) = purchases_of(groceries)
    assert bought.amount == Decimal("31.34")


def test_the_shared_yes_leaves_out_what_he_unticked(auth_client, seed_user):
    """The tick is a box of the page, so it needs no script."""
    power, _line = a_bill_and_its_line(seed_user)
    water, water_line = a_bill_and_its_line(seed_user, "Water", "City Water", "61.00")
    page = BankPage.opened(auth_client, seed_user["account"])

    answer = page.press("Yes, all 2", typed={f"act-{water_line.id}": ()}, script=False)

    assert answer.ids("together") == [water_line.id]
    assert payment_of(power).amount == Decimal("180.00")
    assert payment_of(water) is None


def test_his_items_are_reached_by_a_link(auth_client, seed_user):
    """Nothing can search there, so the list holds every item, and the press is always shown."""
    lunch = a_purchase(
        seed_user, an_envelope(seed_user, name="Dining"), amount="31.34", description="Tacos",
    )
    a_plan(seed_user, "Storage", "75.00")
    line = a_line(seed_user, "La Cocina", "-31.34")
    closed = BankPage.opened(auth_client, seed_user["account"])
    assert f"/reconcile?open={line.id}#line-{line.id}" in closed.html

    page = BankPage.opened(auth_client, seed_user["account"], open=line.id)

    listed = page.items(line.id)
    assert sorted(listed) == ["Dining: Tacos", "Storage"]
    answer = page.press(
        "Match", line.id, typed={f"rows-{line.id}": [listed["Dining: Tacos"]]}, script=False,
    )
    assert answer.ids("done") == [line.id]
    assert match_on(line.id).event_refs == {lunch.ref}


def test_a_match_that_does_not_add_up_comes_back_with_his_ticks(auth_client, seed_user):
    """No script works out a difference as he ticks, so the press is refused with it, and the
    second press says what becomes of it."""
    bill = a_plan(seed_user, "Storage", "75.00")
    line = a_line(seed_user, "Lockers", "-74.10")
    rows, consent = f"rows-{line.id}", f"consent-{line.id}"
    page = BankPage.opened(auth_client, seed_user["account"], open=line.id)

    asked = page.press(
        "Match", line.id, typed={rows: [page.items(line.id)["Storage"]]}, script=False,
    )

    assert len(asked.refusals(line.id)) == 1
    assert (
        "Your bank has $74.10. What was ticked when this page was drawn comes to $75.00, a "
        "difference of +$0.90."
    ) in asked.says(line.id)
    assert (payment_of(bill), matches()) == (None, EMPTY_TUPLE)
    settled = asked.press(
        "Match", line.id, typed={consent: asked.boxes(line.id, consent)[:1]}, script=False,
    )
    assert settled.ids("done") == [line.id]
    assert payment_of(bill).amount == Decimal("74.10")


def test_the_view_he_is_in_is_kept(auth_client, seed_user):
    """A press on *Everything you've answered* comes back to it."""
    old = a_line(seed_user, "Fee Refund", "3.00")
    skip_line(old.id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()
    line = a_line(seed_user, "La Cocina", "-31.34")
    page = BankPage.opened(auth_client, seed_user["account"], all=1)

    answer = page.press("Skip", line.id, script=False)

    assert answer.ids("done") == [line.id, old.id]


def test_a_yes_changes_the_amount_he_typed(auth_client, seed_user):
    """The bank's $50.13 for his $50.00."""
    bought = a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Kroger")
    line = a_line(seed_user, "Kroger", "-50.13")
    page = BankPage.opened(auth_client, seed_user["account"])

    page.press("Yes", line.id, script=False)

    assert event(bought.ref).amount == Decimal("50.13")
