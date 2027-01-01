"""The page in a browser that runs no script: every press is answered with the page.

step#7759.  Script puts the lines a press answered in their lists; without it the same form goes
to the same address, and what comes back is the whole page, holding what it held.
"""

from decimal import Decimal

from app.services.statement_match import skip_line
from app.extensions import db
from tests._empty import EMPTY_TUPLE
from tests._events import event, match_on, matches, payment_of, purchases_of
from tests._filed_lines import an_envelope, an_unexplained_outflow
from tests._ledger_rows import a_purchase, a_transaction
from tests._plans import a_plan
from tests._test_helpers import a_later_period
from tests._bank_page import BankPage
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


def test_the_link_reaches_an_item_of_any_paycheck(auth_client, seed_user):
    """With script the list opens on the line's paycheck and a search widens it; here nothing
    can search, so *Payback* of the next one is listed from the start."""
    later = a_transaction(
        seed_user, name="Payback", amount="700.00", period=a_later_period(seed_user),
    )
    line = a_line(seed_user, "Card Payment", "-793.23")
    page = BankPage.opened(auth_client, seed_user["account"])
    assert later.name not in page.look(line.id).items(line.id)

    opened = BankPage.opened(auth_client, seed_user["account"], open=line.id)

    assert list(opened.items(line.id)) == ["Payback"]
    assert not [one for one in opened.html.split("<input") if f'name="q-{line.id}"' in one]


def test_the_link_opens_no_line_of_another_owners(auth_client, seed_user, second_user):
    """Named in the address, it draws nothing of theirs; his own line, named so, is opened."""
    a_plan(seed_user, "Electricity", "500.00")
    theirs = an_unexplained_outflow(second_user, merchant="Someone Else Ltd", amount="-4321.00")
    mine = a_line(seed_user, "Kroger", "-12.34")

    page = BankPage.opened(auth_client, seed_user["account"], open=theirs.id)

    assert page.status == 200
    assert "Someone Else Ltd" not in page.html and f"items-{theirs.id}" not in page.html
    opened = BankPage.opened(auth_client, seed_user["account"], open=mine.id)
    assert list(opened.items(mine.id)) == ["Electricity"]


def test_a_line_answered_since_leaves_the_page_as_it_is(auth_client, seed_user):
    """The address still names it, and there is nothing to open."""
    line = a_line(seed_user, "Fee Refund", "3.00")
    skip_line(line.id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()

    page = BankPage.opened(auth_client, seed_user["account"], open=line.id)

    assert (page.status, page.ids("done")) == (200, [line.id])
    assert f"items-{line.id}" not in page.html


def test_a_match_with_nothing_ticked_is_refused(auth_client, seed_user):
    """Match is always there, since nothing here changes as he ticks."""
    a_plan(seed_user, "Storage", "75.00")
    line = a_line(seed_user, "Lockers", "-74.10")
    page = BankPage.opened(auth_client, seed_user["account"], open=line.id)

    answer = page.press("Match", line.id, script=False)

    assert answer.refusals(line.id) == [
        "A match needs a line of your bank's and at least one of your items. Nothing was changed.",
    ]
    assert matches() == EMPTY_TUPLE
