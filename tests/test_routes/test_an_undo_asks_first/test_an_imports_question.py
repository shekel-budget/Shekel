"""What the question before an import is deleted says, where several matches end at once.

The same list as one Undo's (step#7253, ruling#7558), but what goes back unchanged is counted
and not named, or a month's import would bury the items that change.

The figures are made up.  Days are counted from the seeded paycheck's first day.
"""

from decimal import Decimal

from app.extensions import db
from app.models.transaction import Transaction
from tests._another_charge import add_charge
from tests._events import matched, paid
from tests._plans import a_plan, day_of
from tests._statement_rows import a_bank_line, an_import
from tests._undo_outcomes import an_envelope_filled_from
from tests._undo_question import ask
from tests.test_routes._undo_a_match import (
    BACK,
    REMOVED,
    THE_SAME,
    UNPAID,
    said_day,
    told_by,
)


def _delete_url(account_id):
    """Where Delete on an import posts."""
    return f"/accounts/{account_id}/statements/delete"


class _Import:
    """One import of checking's, each of its lines matched to a bill."""

    def __init__(self, seed_user):
        """Stage the import, with no line in it yet."""
        self.seed_user = seed_user
        self.statement = an_import(seed_user)
        self.lines = 0

    def bill(self, name, amount, *, line=None, was_paid=True):
        """Match a line of day 3 to a new bill.

        Args:
            name: The bill.
            amount: What it was planned at, and paid at.
            line: What the line says, where that is another amount.
            was_paid: Whether he had marked it paid, on day 3 too.
        """
        bill = a_plan(self.seed_user, name, amount)
        if was_paid:
            paid(bill, on=day_of(self.seed_user, 3))
        taken = Decimal(line or amount)
        recorded = a_bank_line(
            self.seed_user, self.statement, amount=str(-taken),
            posted_on=day_of(self.seed_user, 3), sequence_in_group=self.lines,
        )
        self.lines += 1
        matched(recorded, bill, difference=(Decimal(amount) - taken) or None)

    def ask(self, client):
        """Commit what was staged, press Delete, and return the question."""
        db.session.commit()
        return ask(
            client, _delete_url(self.seed_user["account"].id), import_id=self.statement.id,
        )


def test_what_goes_back_unchanged_is_counted(auth_client, seed_user):
    """Three bills their lines agreed with, and one the bank took $2.00 more for."""
    imported = _Import(seed_user)
    for name in ("Gas", "Water", "Phone"):
        imported.bill(name, "40.00")
    imported.bill("Electric", "180.00", line="182.00")

    asked = imported.ask(auth_client)

    assert asked.facts == [
        "This removes the 4 bank lines only this file shows, and undoes the 4 matches on them.",
    ]
    assert asked.groups == {BACK: [
        (
            "Electric", f"$180.00, paid {said_day(seed_user, 3)}",
            "The bank's line says $182.00.",
        ),
        ("", "", "3 others keep the same amount and day."),
    ]}


def test_nothing_that_changes_is_a_count_alone(auth_client, seed_user):
    """Two bills their lines agreed with."""
    imported = _Import(seed_user)
    for name in ("Gas", "Water"):
        imported.bill(name, "40.00")

    assert imported.ask(auth_client).groups == {
        BACK: [("", "", "2 items keep the same amount and day.")],
    }


def test_one_that_goes_back_unchanged_is_named(auth_client, seed_user):
    """One bill its line agreed with, and one only its match said was paid."""
    imported = _Import(seed_user)
    imported.bill("Gas", "40.00")
    imported.bill("Water", "30.00", was_paid=False)

    assert imported.ask(auth_client).groups == {
        BACK: [("Gas", f"$40.00, paid {said_day(seed_user, 3)}", THE_SAME)],
        UNPAID: [("Water", "planned $30.00", "Only its match said it was paid.")],
    }


def test_a_bill_and_the_charge_added_to_it(auth_client, seed_user):
    """$70.00 paid Electric and $50.00 was added, each on a line of this import."""
    imported = _Import(seed_user)
    imported.bill("Electric", "120.00", line="70.00", was_paid=False)
    [bill] = db.session.query(Transaction).filter_by(name="Electric")
    line = a_bank_line(
        seed_user, imported.statement, amount="-50.00", posted_on=day_of(seed_user, 3),
    )
    db.session.commit()
    add_charge(seed_user, line, bill)

    assert imported.ask(auth_client).groups == {
        UNPAID: [("Electric", "planned $120.00", "Only its match said it was paid.")],
        REMOVED: [("Electric, one charge", "$50.00", "Its match added it to the bill.")],
    }


def test_an_envelope_its_lines_filled_goes_with_them(auth_client, seed_user):
    """$10.00, $20.00, $30.00 and $40.00 filed in one new envelope: five items go, $100.00.

    Either line alone would leave the envelope standing.  The receipt names three and counts
    the rest, with what they came to.
    """
    _, statement, _ = an_envelope_filled_from(
        seed_user, ("10.00", 1), ("20.00", 2), ("30.00", 3), ("40.00", 4),
    )

    asked = ask(
        auth_client, _delete_url(seed_user["account"].id), import_id=statement.id,
    )
    _, receipt = told_by(auth_client, asked)

    assert asked.groups == {REMOVED: [
        ("Store B: STORE B 10.00", "$10.00", "Its match made the purchase."),
        ("Store B: STORE B 20.00", "$20.00", "Its match made the purchase."),
        ("Store B: STORE B 30.00", "$30.00", "Its match made the purchase."),
        ("Store B: STORE B 40.00", "$40.00", "Its match made the purchase."),
        ("Store B, its envelope", "", "Its match made it, and nothing else is in it."),
    ]}
    assert (
        "Store B: STORE B 10.00 ($10.00), Store B: STORE B 20.00 ($20.00), Store B: STORE B "
        "30.00 ($30.00) and 2 others are removed: -$100.00 in all."
    ) in receipt
