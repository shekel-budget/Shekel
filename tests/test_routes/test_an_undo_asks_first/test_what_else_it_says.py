"""What the question before an undo says of an item its match paid, made or leaves standing.

"Unpaid again", "Removed" and "Stays, and still counts" (step#7253, ruling#7558).  Each case
stages one item and reads its row: its name, what it will be, and why.

The figures are made up.  Days are counted from the seeded paycheck's first day.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services.entry_service import update_entry
from app.services.money_writer import HandEdit
from app.services.statement_match import IncomeCreation
from tests._another_charge import add_charge
from tests._by_hand import saved_by_hand
from tests._events import bought, match_on, purchases_of, shown
from tests._filed_lines import add_income, an_envelope, an_unexplained_outflow, filed_by
from tests._made_transfers import (
    a_savings,
    a_transfer_line,
    make_transfer,
    shown_by_the_other_statement,
    transfers_of,
)
from tests._plans import a_plan, day_of
from tests._shared_lines import bills_on_one_line
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import create_transfer
from tests._undo_outcomes import an_envelope_filled_from
from tests.test_routes._undo_a_match import (
    REMOVED,
    STAYS,
    UNPAID,
    ask_to_undo,
    said_day,
    told_by,
)

_HIS_NOW = "This match made it, but you changed it, so it's yours now."


def _store_b(seed_user, *shown_lines):
    """Store B's envelope, filled from *shown_lines* in one press, and each line's match."""
    envelope, _, lines = an_envelope_filled_from(seed_user, *shown_lines)
    return envelope, [match_on(line.id) for line in lines]


def _made_transfer(seed_user):
    """$500.00 to Rainy Day, made by the Transfer button on checking's line of day 5.

    Returns:
        ``(savings, transfer, match)``.
    """
    savings = a_savings(seed_user)
    line = a_transfer_line(seed_user)
    make_transfer(seed_user, line, savings)
    db.session.commit()
    [transfer] = transfers_of(seed_user)
    return savings, transfer, match_on(line.id)


class TestUnpaidAgain:
    """Nobody but the match said that it moved, so it waits at what was planned."""

    @pytest.mark.parametrize("is_income, moved, said", [
        (False, "-120.00", "paid"), (True, "120.00", "received"),
    ])
    def test_a_bill_and_a_deposit(self, auth_client, seed_user, is_income, moved, said):
        """Planned at $120.00, and the line paid it."""
        plan = a_plan(seed_user, "Dues", "120.00", is_income=is_income)
        match = shown(plan, Decimal(moved), day_of(seed_user, 3))

        asked = ask_to_undo(auth_client, match)

        assert asked.groups == {
            UNPAID: [("Dues", "planned $120.00", f"Only this match said it was {said}.")],
        }
        assert not asked.is_danger

    def test_the_plan_is_told_and_not_the_lines_amount(self, auth_client, seed_user):
        """Planned at $120.00, paid by a line of $131.00."""
        match = shown(
            a_plan(seed_user, "Dues", "120.00"), Decimal("-131.00"), day_of(seed_user, 3),
            difference=Decimal("-11.00"),
        )

        assert ask_to_undo(auth_client, match).groups == {
            UNPAID: [("Dues", "planned $120.00", "Only this match said it was paid.")],
        }

    def test_a_transfer_that_was_planned(self, auth_client, seed_user):
        """Money arriving in savings is a transfer's, so it was paid and not received."""
        savings = a_savings(seed_user)
        transfer = create_transfer(
            seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
            Decimal("50.00"),
        )
        match = shown(transfer, Decimal("50.00"), day_of(seed_user, 5), account=savings)

        assert ask_to_undo(auth_client, match).groups == {UNPAID: [(
            "Transfer from Checking", "planned $50.00", "Only this match said it was paid.",
        )]}


class TestRemoved:
    """The match made it, and nothing else shows it: the red button."""

    def test_a_purchase_and_its_envelope(self, auth_client, seed_user):
        """$10.00 filed into a new envelope."""
        _, [match] = _store_b(seed_user, ("10.00", 1))

        asked = ask_to_undo(auth_client, match)

        assert asked.groups == {REMOVED: [
            ("Store B: STORE B 10.00", "$10.00", "This match made the purchase."),
            ("Store B, its envelope", "", "This match made it, and nothing else is in it."),
        ]}
        assert (asked.button, asked.is_danger) == ("Undo the match", True)

    def test_a_refund_filed_into_his_envelope(self, auth_client, seed_user):
        """$6.00 back, filed under Groceries: a refund is no purchase, and Groceries is his."""
        groceries = an_envelope(seed_user)
        line = an_unexplained_outflow(seed_user, amount="6.00")
        a_rule(seed_user, "Amazon", template_id=groceries.template_id)
        db.session.commit()
        filed_by(seed_user, line, groceries, by_rule=False)

        [(name, amount, why)] = ask_to_undo(auth_client, match_on(line.id)).groups[REMOVED]

        assert name.startswith("Groceries: ")
        assert (amount, why) == ("-$6.00", "This match made it.")

    def test_a_deposit(self, auth_client, seed_user):
        """$75.00 recorded as money in."""
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="75.00", posted_on=day_of(seed_user, 2),
            description="DEPOSIT", merchant="Rebate",
        )
        db.session.commit()
        add_income(seed_user, IncomeCreation(line_id=line.id))

        [(_, amount, why)] = ask_to_undo(auth_client, match_on(line.id)).groups[REMOVED]

        assert (amount, why) == ("$75.00", "This match made it.")

    def test_the_difference_a_line_left(self, auth_client, seed_user):
        """Two planned $100.00 bills on a line of $205.00: $5.00 was put down as its own."""
        line, _ = bills_on_one_line(seed_user, "-205.00", 2, difference="-5.00")

        asked = ask_to_undo(auth_client, match_on(line.id))

        assert [row[:2] for row in asked.groups[UNPAID]] == [
            ("Bill 0", "planned $100.00"), ("Bill 1", "planned $100.00"),
        ]
        [(_, amount, why)] = asked.groups[REMOVED]
        assert (amount, why) == ("$5.00", "This match made it.")

    def test_a_charge_added_to_a_paid_bill(self, auth_client, seed_user):
        """$70.00 paid Electric and $50.00 was added: the bill is not what goes."""
        bill = a_plan(seed_user, "Electric", "120.00")
        shown(bill, Decimal("-70.00"), day_of(seed_user, 1), difference=Decimal("50.00"))
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-50.00", posted_on=day_of(seed_user, 3),
        )
        db.session.commit()
        add_charge(seed_user, line, bill)

        asked = ask_to_undo(auth_client, match_on(line.id))

        assert asked.groups == {REMOVED: [(
            "Electric, one charge", "$50.00",
            "This match added it to the bill, and nothing else in the bill changes.",
        )]}
        assert told_by(auth_client, asked)[1] == (
            f"Match undone.  One charge of Electric ($50.00) is removed.  The bank's "
            f"{said_day(seed_user, 3)} line needs you again."
        )

    def test_a_transfer_the_button_made(self, auth_client, seed_user):
        """$500.00 to Rainy Day, which only checking's line shows."""
        _, _, match = _made_transfer(seed_user)

        assert ask_to_undo(auth_client, match).groups == {REMOVED: [(
            "Transfer to Rainy Day", "$500.00",
            "The Transfer button made it and no other bank line shows it, so it goes from both "
            "accounts.",
        )]}


class TestStays:
    """It is there and counts, and the row says what keeps it."""

    def test_a_transfer_the_other_account_shows(self, auth_client, seed_user):
        """Rainy Day's own line of day 7 shows it too."""
        savings, transfer, match = _made_transfer(seed_user)
        shown_by_the_other_statement(
            seed_user, transfer, savings, amount="500.00", posted_on=day_of(seed_user, 7),
        )

        asked = ask_to_undo(auth_client, match)

        [(name, _, why)] = asked.groups[STAYS]
        assert name == "Transfer to Rainy Day"
        assert why == (
            f"Rainy Day's {said_day(seed_user, 7)} bank line still shows it, so it stays paid "
            f"on both accounts."
        )
        assert not asked.is_danger

    def test_an_envelope_another_line_filled(self, auth_client, seed_user):
        """$10.00 of day 1 and $20.00 of day 2, one envelope: undoing the first keeps it."""
        _, [first, _] = _store_b(seed_user, ("10.00", 1), ("20.00", 2))

        asked = ask_to_undo(auth_client, first)

        assert asked.groups[REMOVED] == [
            ("Store B: STORE B 10.00", "$10.00", "This match made the purchase."),
        ]
        [(name, _, why)] = asked.groups[STAYS]
        assert (name, why) == (
            "Store B, its envelope", "Another bank line still shows something in it.",
        )

    def test_an_envelope_he_put_something_in(self, auth_client, seed_user):
        """$10.00 the match made, and $4.00 he bought himself."""
        envelope, [match] = _store_b(seed_user, ("10.00", 1))
        bought(envelope, Decimal("4.00"), day_of(seed_user, 2), description="Batteries")

        asked = ask_to_undo(auth_client, match)

        assert [row[0] for row in asked.groups[REMOVED]] == ["Store B: STORE B 10.00"]
        [(name, _, why)] = asked.groups[STAYS]
        assert (name, why) == (
            "Store B, its envelope", "This match made it, and something in it stays.",
        )

    def test_a_purchase_he_renamed(self, auth_client, seed_user):
        """It keeps the line's amount and day as his, and its envelope stays with it."""
        envelope, [match] = _store_b(seed_user, ("10.00", 1))
        [purchase] = purchases_of(envelope)
        update_entry(purchase.ref, seed_user["user"].id, description="Garden hose")

        asked = ask_to_undo(auth_client, match)

        assert list(asked.groups) == [STAYS]
        [kept, _] = asked.groups[STAYS]
        assert kept == (
            "Store B: Garden hose", f"$10.00, {said_day(seed_user, 1)}",
            f"{_HIS_NOW} If you don't want it, delete it from its envelope afterwards.",
        )

    def test_an_envelope_he_renamed(self, auth_client, seed_user):
        """What one match made is one thing, so what he bought stays in it (Decision 6077)."""
        envelope, [match] = _store_b(seed_user, ("10.00", 1))
        with HandEdit.before(db.session.get(Transaction, envelope.id)):
            envelope.name = "Hardware"

        asked = ask_to_undo(auth_client, match)

        assert list(asked.groups) == [STAYS]
        [purchase, kept] = asked.groups[STAYS]
        assert purchase[0] == "Hardware: STORE B 10.00"
        assert (kept[0], kept[2]) == ("Hardware, its envelope", _HIS_NOW)

    def test_a_transfer_he_changed(self, auth_client, seed_user):
        """Renamed on its page: it is his, on both accounts."""
        _, transfer, match = _made_transfer(seed_user)
        saved_by_hand(transfer, name="Rainy day savings")

        [(_, said, why)] = ask_to_undo(auth_client, match).groups[STAYS]

        assert said == f"$500.00, {said_day(seed_user, 5)}"
        assert why == (
            "The Transfer button made it, but you changed it, so it's yours now. If you don't "
            "want it, delete it afterwards."
        )
