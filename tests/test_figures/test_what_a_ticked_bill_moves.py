"""What step#6236's module says the page of a bill ticked in a typed balance says.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up bills, and then against
the page itself: what the module makes of the page as it was is what the page says now.
"""

import json
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import transaction_service
from app.services.statement_match import accept_match
from app.utils.dates import display_today
from tests._events import in_balance, matched, paid, payment_of
from tests._test_helpers import (
    add_txn,
    append_balance_assertion,
    create_account_of_type,
    settle_instant_on,
    typed,
)
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.test_figures._expecting import MODULES, amounts, expect
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are the one way a
# test stages a bank line, a scope and an accepted act as the app does.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    an_import,
)

_NOT_OFFERED = MODULES / "a_ticked_bill_is_not_offered_nothing.py"


class _Bills:
    """Bills planned at 45.00 and paid 40.00, the ticked ones in a balance typed three days ago."""

    def __init__(self, seed_user, period):
        """Hold whose they are and the paycheck they are in."""
        self.owner, self.period = seed_user, period
        self.day = display_today() - timedelta(days=3)

    def planned(self, name, amount="45.00"):
        """One unpaid."""
        row = add_txn(db.session, self.owner, self.period, name, amount, due_date=self.day)
        db.session.commit()
        return row

    def paid(self, name):
        """One paid and in no balance."""
        row = self.planned(name)
        paid(row, on=self.day, amount=Decimal("40.00"))
        db.session.commit()
        return row

    def ticked(self, *names, account=None):
        """Some ticked in one balance: 500.00 in checking, or 500.00 owed on *account*, a card
        they are put on first, as Credit does.
        """
        rows = [self.planned(name) for name in names]
        if account is not None:
            for row in rows:
                transaction_service.mark_as_credit(row, day=self.day)
        balance = append_balance_assertion(
            db.session, account or self.owner["account"],
            Decimal("500.00") if account is None else Decimal("-500.00"),
            settle_instant_on(self.day),
        )
        db.session.commit()
        for row in rows:
            in_balance(balance, row if account is None else payment_of(row))
            transaction_service.apply_requested_status(
                row, row.status_id,
                stated=transaction_service.StatedRecord(figure=typed(Decimal("40.00"))),
            )
        db.session.commit()
        assert {payment_of(row).side.in_balance_id for row in rows} == {balance.id}
        return rows

    def line(self, amount, account=None, after=2):
        """One of the bank's lines, *after* that many days: two alike are on two days."""
        account = account or self.owner["account"]
        line = a_bank_line(
            self.owner, an_import(self.owner, account), amount=amount,
            posted_on=self.day + timedelta(days=after), description="THE BANK'S WORDS",
        )
        db.session.commit()
        return line


@pytest.fixture(name="bills")
def _bills(seed_user, seed_periods_today):
    """The bills of this module's cases, in the paycheck of today."""
    return _Bills(seed_user, seed_periods_today[4])


def _page(row):
    """The name of *row*'s page."""
    return f"page/transactions/row-{row.id}/full-edit"


def test_only_a_ticked_bill_with_a_line_loses_its_zero(
    auth_client, bills, seed_user, seed_periods_today, tmp_path,
):
    """Each page asks about the 40.00, its plan of 45.00 and its lines; the box says 40.00, and
    the caption its lines again and the 0.00; then the plan, and what a delete asks.

    *Electric* is ticked, its line 40.00: the 0.00 goes.  So it does from *Hotel*, ticked, whose
    line of 80.00 is Parking's too; and from *Water*, ticked, which the bank took as 25.00 and
    15.00.  What stays: *Parking* and *Gas*, ticked in nothing, keep theirs; *Phone*, ticked, has
    no line and was offered none; *Visa bill*, put on a card and ticked there, was offered none.
    """
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa", anchor_balance=Decimal("0.00"),
        observed_on=seed_periods_today[0].start_date,
    )
    db.session.commit()
    electric, hotel, water, phone = bills.ticked("Electric", "Hotel", "Water", "Phone")
    parking, gas = bills.paid("Parking"), bills.paid("Gas")
    on_the_card, = bills.ticked("Visa bill", account=card)
    matched(bills.line("-40.00"), payment_of(electric))
    matched(bills.line("-80.00"), payment_of(hotel), payment_of(parking))
    matched(bills.line("-40.00", after=1), payment_of(gas))
    matched(bills.line("-40.00", card), payment_of(on_the_card))
    scope = a_scope(seed_user)
    accept_match(a_submission(
        scope, lines=[bills.line("-25.00"), bills.line("-15.00")], transactions=[water],
    ), scope)
    db.session.commit()

    asks, box = "40.00, 45.00", "40.00"
    moves = {
        _page(electric): (amounts(asks, "40.00", box, "40.00"), "45.00, 40.00, -40.00"),
        _page(hotel): (amounts(asks, "80.00", box, "80.00"), "45.00, 40.00"),
        _page(water): (amounts(asks, "25.00, 15.00", box, "25.00, 15.00"),
                       "45.00, 40.00, -25.00, -15.00"),
    }
    kept = {
        _page(parking): amounts(asks, "80.00", box, "80.00, 0.00", "45.00, 40.00"),
        _page(gas): amounts(asks, "40.00", box, "40.00, 0.00", "45.00, 40.00, -40.00"),
        _page(phone): amounts(asks, box, "45.00, 40.00"),
        _page(on_the_card): amounts(asks, "40.00", box, "40.00", "45.00, 40.00, -40.00"),
    }
    now = {**kept, **{page: amounts(*parts) for page, parts in moves.items()}}

    done, written = expect(db, tmp_path, _NOT_OFFERED.read_text(encoding="utf-8"), {
        **kept, "balance/1/x": "500.00",
        **{page: amounts(offered, "0.00", rest) for page, (offered, rest) in moves.items()},
    })

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {**now, "balance/1/x": "500.00"}
    rows = (electric, hotel, water, parking, gas, phone, on_the_card)
    assert {
        _page(row): figures_text(amounts_on(parsed(
            auth_client.get(f"/transactions/{row.id}/full-edit").get_data(as_text=True),
        ))) for row in rows
    } == now
