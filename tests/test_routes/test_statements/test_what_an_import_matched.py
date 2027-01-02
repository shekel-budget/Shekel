"""What an import says it matched with no press: its message, Done, the log, the statements page.

step#7760 and its Decisions.  An import makes the matches it is sure of (ruling#7756), and marks a
bill, a deposit or a transfer planned and not paid yet as paid by one.  So it says how many lines
it matched and names what it marked paid, and each line says so in Done, with its Undo.

Which matches it makes are the service's own cases (``test_certain.py`` and
``test_the_matches_it_makes.py``).  The figures and the stores are made up.
"""

from datetime import timedelta
from decimal import Decimal
import html
import re

import pytest

from app.extensions import db
from app.utils.log_events import EVT_STATEMENT_RULES_FILED
from tests._bank_page import BankPage
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._events import match_on, undone_by
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase
from tests._plans import a_plan, day_of, savings_of
from tests._statement_rows import a_rule
from tests._test_helpers import LogCapture, create_transfer, restate_account_opening
from tests._undo_question import undo
from tests.test_routes._statement_upload import upload_statement

from ._helpers import _flash_toasts, _payload

#: What the message ends with: where each line is, on the page the import lands on.
_WHERE = "  Each is under Done on this page, with an Undo."


@pytest.fixture(name="planned")
def _planned(seed_user):
    """Three items of his: a bill and a deposit to come, and a coffee he wrote down."""
    a_plan(seed_user, "Electricity", "180.00")
    a_plan(seed_user, "Paycheck", "1500.00", is_income=True)
    a_purchase(
        seed_user, an_envelope(seed_user, "Eating out"), amount="25.00", description="Coffee",
        purchased_on=day_of(seed_user, 1),
    )
    db.session.commit()


def _import(client, seed_user, *lines):
    """Import *lines*, each ``(amount, store)`` on the paycheck's third day.

    Returns:
        The message, in the words he reads, and the page the import lands on.
    """
    answer = upload_statement(client, seed_user["account"].id, _payload(entries=[
        (day_of(seed_user, 2), amount, f"POINT OF SALE DEBIT L340 {store.upper()} ({store})")
        for amount, store in lines
    ]))
    page = BankPage.answering(client, answer)
    (said,) = [said for _, said in _flash_toasts(page.html) if "Recorded" in said]
    return html.unescape(said), page


_THREE = (("-180.00", "Duke Energy"), ("1500.00", "Payroll"), ("-25.00", "Coffee"))


@pytest.mark.usefixtures("planned")
class TestAFileOfHisOwnItems:
    """One file of three lines, each an item of his, and no rule anywhere."""

    def test_the_message_names_what_was_marked_paid(self, auth_client, seed_user):
        """All three are counted; the coffee was paid already, so only two are named."""
        said, _ = _import(auth_client, seed_user, *_THREE)

        assert (
            "  3 of the new lines matched items you already had, which marked Electricity paid, "
            f"and Paycheck received.{_WHERE}"
        ) in said
        assert "standing rules" not in said

    def test_done_says_each_matched_itself(self, auth_client, seed_user):
        """The heading counts them, and each line says where it went and why with no press."""
        _, page = _import(auth_client, seed_user, *_THREE)

        rows = [page.row(line_id) for line_id in page.ids("done")]
        assert [[name in row for row in rows].count(True) for name in (
            "Electricity, matched at import", "Paycheck, matched at import",
            "Eating out, matched at import",
        )] == [1, 1, 1]
        assert _heading(page) == "Done 3 matched by themselves"
        assert [page.buttons(line_id) for line_id in page.ids("done")] == [["Undo"]] * 3

    def test_an_undo_puts_the_line_back(self, auth_client, seed_user):
        """Two are left, and the bill's line asks him."""
        _, page = _import(auth_client, seed_user, *_THREE)
        (power,) = [one for one in page.ids("done") if "Electricity" in page.row(one)]

        undo(
            auth_client, f"/accounts/{seed_user['account'].id}/statements/reconcile/release",
            match_id=undone_by(match_on(power)),
        )

        page = BankPage.opened(auth_client, seed_user["account"])
        assert _heading(page) == "Done 2 matched by themselves"
        assert page.ids("together") == [power]
        assert "your Electricity, not marked paid yet" in page.row(power)

    def test_the_log_says_it_apart_from_what_was_filed(self, auth_client, seed_user):
        """-$180.00, $1,500.00 and -$25.00 are $1,295.00, and nothing was filed."""
        with LogCapture("app.routes.accounts.statements") as events:
            _import(auth_client, seed_user, *_THREE)

        (event,) = events.find_all(EVT_STATEMENT_RULES_FILED)
        assert (
            event.matched_count, event.matched_total, event.newly_paid_count,
            event.match_refused_count, event.filed_count, event.filed_total,
        ) == (3, "1295.00", 2, 0, 0, "0.00")

    def test_the_statements_page_lists_them(self, auth_client, seed_user):
        """With an Undo each, and what an Undo of a match leaves."""
        _import(auth_client, seed_user, *_THREE)

        page = " ".join(auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements",
        ).get_data(as_text=True).split())

        listed = page[page.index('id="filed-at-import"'):]
        assert all(f"<div>{name}</div>" in listed for name in (
            "Electricity", "Paycheck", "Coffee",
        ))
        assert "a line that was an item you already had was matched to it" in listed
        assert (
            "Undoing one removes the item it created, or for a match keeps your item, unpaid "
            "again if the match marked it paid."
        ) in listed


def test_one_matched_beside_one_a_rule_filed(auth_client, seed_user):
    """Each has its own sentence, and the heading counts both and says which matched itself."""
    groceries = an_envelope(seed_user)
    a_rule(seed_user, "Kroger", template_id=groceries.template_id)
    a_purchase(
        seed_user, groceries, amount="50.00", description="Kroger",
        purchased_on=day_of(seed_user, 1),
    )
    db.session.commit()

    said, page = _import(auth_client, seed_user, ("-50.00", "Kroger"), ("-41.10", "Kroger"))

    assert (
        "  1 of the new lines matched an item you already had."
        f"  Your standing rules filed 1 as purchases, -41.10 in total.{_WHERE}"
    ) in said
    assert _heading(page) == "Done 2, 1 matched by itself"


@pytest.mark.usefixtures("planned")
def test_a_line_he_answers_counts_beside_them(auth_client, seed_user):
    """The import matched the coffee; he then puts the other line in an envelope himself."""
    _, page = _import(auth_client, seed_user, ("-25.00", "Coffee"), ("-31.34", "La Cocina"))
    (asked,) = page.ids("unanswered")
    assert _heading(page) == "Done 1 matched by itself"

    page.press("Eating out", asked)

    page = BankPage.opened(auth_client, seed_user["account"])
    assert _heading(page) == "Done 2, 1 matched by itself"


def _heading(page):
    """Return what the heading over Done says, in the words he sees."""
    (head,) = page.named("bank-done").inside("bank-head")
    return " ".join(head.text().split())


def _to_pay(seed_user, account, *amounts):
    """Plan a transfer of each amount from Checking to *account*."""
    for amount in amounts:
        create_transfer(
            seed_user, seed_user["account"], account, seed_user["bootstrap_period"],
            amount=Decimal(amount),
        )


def test_two_transfers_of_one_name_are_named_once(auth_client, seed_user):
    """$150.00 and $40.00 to savings, which is paid whichever way it goes, and a bill."""
    _to_pay(seed_user, savings_of(seed_user), "150.00", "40.00")
    a_plan(seed_user, "Water", "45.00")
    db.session.commit()

    said, _ = _import(
        auth_client, seed_user, ("-150.00", "A"), ("-40.00", "B"), ("-45.00", "City"),
    )

    (names,) = re.findall(r"which marked (.*?) paid\.", said)
    assert "  3 of the new lines matched items you already had, which marked " in said
    assert sorted(names.split(" and ")) == ["Transfer to Savings (2)", "Water"]


def test_a_transfer_coming_in_is_paid_too(auth_client, seed_user):
    """$75.00 from savings: a transfer is *paid* on both its accounts, and never *received*."""
    create_transfer(
        seed_user, savings_of(seed_user), seed_user["account"], seed_user["bootstrap_period"],
        amount=Decimal("75.00"),
    )
    db.session.commit()

    said, _ = _import(auth_client, seed_user, ("75.00", "Transfer"))

    assert (
        "  1 of the new lines matched an item you already had, which marked "
        f"Transfer from Savings paid.{_WHERE}"
    ) in said


def test_more_than_three_are_counted(auth_client, seed_user):
    """Five bills: three by name, and two more."""
    bills = {"Water": "20.00", "Trash": "21.00", "Power": "22.00", "Gas": "23.00", "TV": "24.00"}
    for name, amount in bills.items():
        a_plan(seed_user, name, amount)
    db.session.commit()

    said, _ = _import(
        auth_client, seed_user, *((f"-{amount}", "City") for amount in bills.values()),
    )

    (names,) = re.findall(r"  5 of the new lines .*?, which marked (.*?) and 2 more paid\.", said)
    assert len(names.split(", ")) == 3
    assert set(names.split(", ")) < set(bills)


@pytest.fixture(name="refused")
def _refused(seed_user):
    """$250.00 planned to a card whose books open two days after the bank took it."""
    card = add_card(seed_user)
    restate_account_opening(db.session, card, day_of(seed_user, 2) + timedelta(days=2))
    _to_pay(seed_user, card, "250.00")
    db.session.commit()


@pytest.mark.usefixtures("refused")
def test_one_that_was_refused_says_why(auth_client, seed_user):
    """It is the file's one line, so nothing is under Done."""
    said, page = _import(auth_client, seed_user, ("-250.00", "Visa"))

    assert (
        "  1 line(s) this import tried to match were refused, and still wait for you: "
    ) in said
    assert "Visa's books open on" in said
    assert _WHERE not in said
    assert page.ids("done") == EMPTY_LIST


@pytest.mark.usefixtures("refused")
def test_one_that_was_refused_is_not_said_to_be_paid(auth_client, seed_user):
    """Beside a bill that was matched, which alone is named."""
    a_plan(seed_user, "Water", "45.00")
    db.session.commit()

    said, page = _import(auth_client, seed_user, ("-250.00", "Visa"), ("-45.00", "City"))

    assert (
        f"  1 of the new lines matched an item you already had, which marked Water paid.{_WHERE}"
        "  1 line(s) this import tried to match were refused, and still wait for you: "
    ) in said
    (done,) = page.ids("done")
    assert "Water" in page.row(done)
