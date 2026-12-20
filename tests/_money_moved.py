"""Money that moved on another account than its row's, made through the doors.

Moved out of ``tests/test_routes/test_the_calendar_counts_where_the_money_moved
.py`` (task plan#4940), whose shapes these are, so every screen that counts what
left checking is graded over one set: the analytics calendar there (ruling
plan#4938) and the Savings page's average monthly expenses (ruling plan#4939).

**The setting.**  ``seed_periods``' paydays are Jan 2, Jan 16, Jan 30 and
fortnightly on; checking opens at $1,000.00 and Savings at $500.00.  The Visa is
added owing nothing on Jan 3 with its one payment, which pays on each payday
what the card owes the day before.  Every row is in the Jan 2 paycheck: a bill
due Jan 7, an envelope drawn on Jan 2, a purchase made Jan 7.  So the card's Jan
16 payment is that paycheck's purchases on it.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask.testing import FlaskClient

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import entry_service
from tests._cards import add_card_with_its_payoff
from tests._legacy_credit import plant_old_flagged_purchase
from tests._test_helpers import (
    add_txn,
    create_account_of_type,
    freeze_today,
    generate_row_of,
    make_expense_template,
    typed,
)


@dataclass
class World:
    """The owner, their three accounts, the Jan 2 paycheck and a logged-in client."""

    client: FlaskClient
    seed_user: dict
    period: object
    card: Account
    savings: Account

    @property
    def checking(self) -> Account:
        """The balance account, the owner's primary."""
        return self.seed_user["account"]

    def bill(self, name, amount, **where) -> Transaction:
        """A row of *amount* due Jan 7, on checking unless *where* names an account."""
        row = add_txn(
            db.session, self.seed_user, self.period, name, Decimal(amount),
            due_date=date(2026, 1, 7), **where,
        )
        db.session.commit()
        return row

    def envelope(self, amount, **where) -> Transaction:
        """A Groceries envelope of *amount*, on checking unless *where* names an account."""
        row = generate_row_of(make_expense_template(
            db.session, self.seed_user, amount=amount, name="Groceries",
            category_key="Groceries", is_envelope=True, **where,
        ), self.period)
        db.session.commit()
        return row

    def buy(self, row, amount, **tender) -> None:
        """Record a Jan 7 purchase of *amount* under *row* through its door."""
        self.post(f"/transactions/{row.id}/entries", **{
            "amount": amount, "direction": "charge", "description": "Kroger",
            "purchased_on": "2026-01-07", **tender,
        })

    def paid(self, row, account=None) -> None:
        """Press Paid (or Received) on *row*, from *account* when one is named."""
        tender = {} if account is None else {"tender_account_id": str(account.id)}
        self.post(f"/transactions/{row.id}/mark-done", **tender)

    def undo(self, row) -> None:
        """Set a paid *row* back to Projected through the edit door.

        Its payment is kept as a record with no day, still naming the account
        it left (ruling R-BAL61), which is held here: it moves nothing.
        """
        db.session.refresh(row)
        [account_id] = [entry.account_id for entry in row.entries]
        response = self.client.patch(f"/transactions/{row.id}", data={
            "status_id": str(ref_cache.status_id(StatusEnum.PROJECTED)),
            "version_id": str(row.version_id),
        })
        assert response.status_code == 200, response.get_data(as_text=True)[:500]
        db.session.refresh(row)
        assert [(entry.account_id, entry.settled_on) for entry in row.entries] == [
            (account_id, None),
        ]

    def post(self, url, **data) -> None:
        """POST *data* to *url* and require the door to take it."""
        response = self.client.post(url, data=data)
        assert response.status_code == 200, response.get_data(as_text=True)[:500]


def make_world(client, seed_user, period, monkeypatch, *, today) -> World:
    """Return checking, Savings and the Visa with its payment, the day held at *today*.

    Args:
        client: The owner's logged-in client.
        seed_user: The ``seed_user`` fixture dict (the owner).
        period: The Jan 2 paycheck, ``seed_periods[0]``.
        monkeypatch: The test's, which holds the day.
        today: The day every act is made on.  It is held before the first
            request, because a day moved on after one logs the client out.

    Returns:
        The :class:`World`, committed.
    """
    freeze_today(monkeypatch, date(2026, 1, 3))
    card = add_card_with_its_payoff(seed_user, added_on=date(2026, 1, 3))
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("500.00"),
    )
    db.session.commit()
    freeze_today(monkeypatch, today)
    return World(client, seed_user, period, card, savings)


def put_on_the_card(world):
    """A $75.00 checking bill, Credit pressed."""
    row = world.bill("Dining", "75.00")
    world.post(f"/transactions/{row.id}/mark-credit")


def swiped_in_an_open_envelope(world):
    """A $500.00 checking envelope with $165.00 of it bought on the Visa."""
    world.buy(world.envelope("500.00"), "165.00", is_credit="true")


def swiped_in_a_closed_envelope(world):
    """That envelope with $100.00 more bought from checking, then closed."""
    row = world.envelope("500.00")
    world.buy(row, "165.00", is_credit="true")
    world.buy(row, "100.00")
    world.paid(row)


def flagged(world) -> Transaction:
    """A $500.00 checking envelope holding an old $165.00 CC line, its payback made."""
    row = world.envelope("500.00")
    plant_old_flagged_purchase(
        row.id, world.seed_user["user"].id, entry_service.EntryDetails(
            figure=typed(Decimal("165.00")), description="Kroger",
            purchased_on=date(2026, 1, 7),
        ),
    )
    db.session.commit()
    return row


def flagged_in_a_closed_envelope(world):
    """That old CC line's envelope, closed on it alone."""
    world.paid(flagged(world))


def checking_bill_paid_from_savings(world):
    """A $120.00 checking bill marked Paid from Savings."""
    world.paid(world.bill("Vet", "120.00"), world.savings)


def card_bill_paid_from_checking(world):
    """A $120.00 bill that lives on the Visa, marked Paid from checking."""
    world.paid(world.bill("Phone", "120.00", account=world.card), world.checking)


def savings_bill_paid_from_checking(world):
    """A $120.00 bill that lives on Savings, marked Paid from checking."""
    world.paid(world.bill("Vet", "120.00", account=world.savings), world.checking)


def card_envelope_bought_from_checking(world):
    """A $200.00 envelope on the Visa with $40.00 of it bought from checking."""
    world.buy(
        world.envelope("200.00", account=world.card), "40.00",
        account_id=str(world.checking.id),
    )


def savings_envelope_bought_from_checking(world):
    """A $200.00 envelope on Savings with $40.00 of it bought from checking, not posted."""
    world.buy(
        world.envelope("200.00", account=world.savings), "40.00",
        account_id=str(world.checking.id),
    )


def bought_past_the_budget(world):
    """A $100.00 checking envelope with $130.00 bought, still open."""
    world.buy(world.envelope("100.00"), "130.00")


def bought_past_the_budget_and_refunded(world):
    """That envelope with $40.00 of the $130.00 refunded."""
    row = world.envelope("100.00")
    world.buy(row, "130.00")
    world.buy(row, "40.00", direction="refund")


def income_received_into_savings(world):
    """$200.00 expected into checking, Received into Savings."""
    world.paid(world.bill("Bonus", "200.00", is_income=True), world.savings)


def savings_income_received_into_checking(world):
    """$200.00 expected into Savings, Received into checking."""
    world.paid(
        world.bill("Bonus", "200.00", is_income=True, account=world.savings),
        world.checking,
    )
