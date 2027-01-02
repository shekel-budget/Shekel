"""
Shekel Budget App -- migration ``3c8e5a1f7d29``: a date filled in on a card is not his word

step#6537, task#8024.  What is pinned, on this test's own clone:

* the DOWNGRADE says of every payment on a card that he paid it on the day the card counts it
  from, as the app before this wrote;
* the UPGRADE takes that back where the day is the bill's own date and had passed when he pressed,
  and nowhere else: not a day he gave, not the day of the press, not checking's, not a purchase's;
* one since moved off the card keeps the day the downgrade gives it, as nothing says any more that
  the app gave it;
* neither moves the day an account counts any money from.
"""

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
import sqlalchemy

from app.extensions import db
from app.services import transaction_service
from app.utils.dates import DISPLAY_TIMEZONE
from tests._events import bought, entered_at, matched, paid
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_txn,
    create_account_via_service,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module("3c8e5a1f7d29_a_card_date_filled_in_is_not_his.py")

#: The one put on the card and since moved to checking.
_MOVED = "Since moved to checking"
#: Those the app dated itself, by what the bill is called.
_FILLED_IN = {"Pharmacy", "No date", "Shown by its line", _MOVED}


def _he_paid_on():
    """``{what it is called: the day he says he paid it}``, read off the table."""
    return dict(db.session.execute(sqlalchemy.text(
        "SELECT description, occurred_on FROM budget.financial_events ORDER BY id"
    )).all())


def _sides():
    """Every side as it is stored."""
    return db.session.execute(sqlalchemy.text(
        "SELECT * FROM budget.financial_event_sides ORDER BY id"
    )).all()


@pytest.fixture(name="paid_on", autouse=True)
def _each_kind(seed_user, seed_periods):
    """One payment of each kind, with the day he says he paid each before the upgrade."""
    first, due = seed_periods[0].start_date, seed_periods[0].start_date + timedelta(days=2)
    visa = create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa", Decimal("0.00"), first,
    )

    def a_bill(name, period=seed_periods[0], due_date=due, **planned):
        """A $55.00 bill, due on the third day."""
        return add_txn(
            db.session, seed_user, period, name, "55.00", due_date=due_date, **planned,
        )

    def on_the_card(bill, **said):
        """Put a bill on the Visa, and return it."""
        transaction_service.mark_as_credit(bill, card_account_id=visa.id, **said)
        db.session.commit()
        return bill

    on_the_card(a_bill("Pharmacy"))
    on_the_card(a_bill("No date", seed_periods[1], None))
    on_the_card(a_bill("Dated by him"), day=due + timedelta(days=1))
    moved = on_the_card(a_bill(_MOVED))
    transaction_service.apply_requested_status(
        moved, moved.status_id, stated=transaction_service.StatedRecord(
            tender_account_id=seed_user["account"].id,
        ),
    )
    shown = on_the_card(a_bill("Shown by its line"))
    line = a_bank_line(
        seed_user, an_import(seed_user, visa), amount="-55.00",
        posted_on=due + timedelta(days=3),
    )
    db.session.commit()
    matched(line, shown)
    entered_at(
        paid(a_bill("Pressed that day", account=visa), on=due),
        datetime.combine(due, time(21, 30), tzinfo=DISPLAY_TIMEZONE),
    )
    paid(a_bill("From checking"), on=due)
    bought(
        a_bill("Groceries", is_envelope=True), Decimal("55.00"), due, account=visa,
        description="Kroger",
    )
    db.session.commit()
    return {
        "Pharmacy": due,
        "No date": seed_periods[1].start_date,
        "Dated by him": due + timedelta(days=1),
        "Shown by its line": due,
        _MOVED: due,
        "Pressed that day": due,
        "From checking": due,
        "Kroger": due,
    }


def test_down_and_up(paid_on):
    """Down, each has a day of his.  Up, those the app dated on a card have none."""
    sides = _sides()
    now = {
        name: None if name in _FILLED_IN else day for name, day in paid_on.items()
    }
    assert _he_paid_on() == now, "what the app writes today is what the upgrade leaves"

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _he_paid_on() == paid_on

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _he_paid_on() == {**now, _MOVED: paid_on[_MOVED]}
    assert _sides() == sides
