"""What two steps' modules say the page of a payment matched to a bank line says.

step#6236's takes the 0.00 off the page of a bill ticked in a typed balance.  step#7250's
locks the boxes of every matched payment.  Each is graded as the runner asks it
(:mod:`tests.figures.expect`), on one set of made-up payments, step#7250's on what step#6236's
made of them.  What it makes of that is then held to the page itself.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import transaction_service
from app.services.statement_match import accept_match
from app.utils.dates import display_today
from tests._events import in_balance, matched, paid, payment_of, transferred
from tests._test_helpers import (
    add_txn,
    append_balance_assertion,
    create_account_of_type,
    create_savings_account,
    create_transfer,
    paycheck_holding,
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
_LOCKED = MODULES / "a_matched_items_boxes_are_locked.py"


class _Bills:
    """Bills planned at 45.00 and paid 40.00, the ticked ones in a balance typed three days ago."""

    def __init__(self, seed_user, periods):
        """Hold whose they are, and the paycheck of the balance's day, which they are in."""
        self.owner = seed_user
        self.day = display_today() - timedelta(days=3)
        self.period = paycheck_holding(periods, self.day)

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
    """The bills of this module's cases, in the paycheck of the balance's day."""
    return _Bills(seed_user, seed_periods_today)


@dataclass(frozen=True)
class _Page:
    """One payment's page: where it is, its figure's name, and what step#6236 left it saying."""

    address: str
    figure: str
    said: str


@pytest.fixture(name="pages")
def _pages(bills, seed_user, seed_periods_today) -> "dict[str, _Page]":
    """Each payment's page, by its name, as step#6236 left it.

    Each bill's asks about the 40.00, its plan of 45.00 and its lines; the box says 40.00, and the
    caption its lines again, and the 0.00 where it is offered; then the plan, and what a delete
    asks: the 40.00, and the lines no other item is on.

    *Electric* is ticked, its line 40.00.  *Hotel*, ticked, and *Parking*, not, share a line of
    80.00.  *Water* is ticked, and the bank took it as 25.00 and 15.00.  *Gas* is ticked in
    nothing, its line 40.00.  *Phone* is ticked and has no line.  *Visa bill* was put on a card and
    ticked there, its line 40.00.

    *Savings* is a transfer planned at 75.00 that moved 60.00, matched on both accounts: the
    question says the 60.00 and both lines, the box 60.00, the caption both lines and the 0.00, and
    the page ends with the plan.
    """
    opened = seed_periods_today[0].start_date
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa", anchor_balance=Decimal("0.00"),
        observed_on=opened,
    )
    savings = create_savings_account(
        seed_user, db.session, "Savings", Decimal("500.00"), observed_on=opened,
    )
    db.session.commit()
    held = dict(zip(
        ("Electric", "Hotel", "Water", "Phone"),
        bills.ticked("Electric", "Hotel", "Water", "Phone"), strict=True,
    )) | {"Parking": bills.paid("Parking"), "Gas": bills.paid("Gas")}
    held["Visa bill"], = bills.ticked("Visa bill", account=card)
    matched(bills.line("-40.00"), payment_of(held["Electric"]))
    matched(bills.line("-80.00"), payment_of(held["Hotel"]), payment_of(held["Parking"]))
    matched(bills.line("-40.00", after=1), payment_of(held["Gas"]))
    matched(bills.line("-40.00", card), payment_of(held["Visa bill"]))
    scope = a_scope(seed_user)
    accept_match(a_submission(
        scope, lines=[bills.line("-25.00"), bills.line("-15.00")], transactions=[held["Water"]],
    ), scope)
    moved = create_transfer(
        seed_user, seed_user["account"], savings, bills.period, amount=Decimal("75.00"),
    )
    transferred(moved, on=bills.day, amount=Decimal("60.00"))
    db.session.commit()
    for account, amount in ((seed_user["account"], "-60.00"), (savings, "60.00")):
        matched(bills.line(amount, account), moved)
    db.session.commit()

    asks, box = "40.00, 45.00", "40.00"
    return {
        **{name: _Page(
            f"/transactions/{held[name].id}/full-edit",
            f"page/transactions/row-{held[name].id}/full-edit", amounts(*said),
        ) for name, said in {
            "Electric": (asks, "40.00", box, "40.00", "45.00, 40.00, -40.00"),
            "Hotel": (asks, "80.00", box, "80.00", "45.00, 40.00"),
            "Water": (asks, "25.00, 15.00", box, "25.00, 15.00", "45.00, 40.00, -25.00, -15.00"),
            "Parking": (asks, "80.00", box, "80.00, 0.00", "45.00, 40.00"),
            "Gas": (asks, "40.00", box, "40.00, 0.00", "45.00, 40.00, -40.00"),
            "Phone": (asks, box, "45.00, 40.00"),
            "Visa bill": (asks, "40.00", box, "40.00", "45.00, 40.00, -40.00"),
        }.items()},
        "Savings": _Page(
            f"/transfers/{moved.id}/full-edit", f"page/transfers/transfer-{moved.id}/full-edit",
            amounts("60.00", "60.00, 60.00", "60.00", "60.00, 60.00, 0.00", "75.00"),
        ),
    }


@pytest.fixture(name="becomes")
def _becomes(tmp_path) -> "Callable[..., dict[str, str]]":
    """Ask one step's module what a reading becomes, a balance beside it that must stay."""
    def ask(module, figures):
        done, written = expect(
            db, tmp_path, module.read_text(encoding="utf-8"), {**figures, "balance/1/x": "500.00"},
        )
        assert done.returncode == 0, done.stderr
        said = json.loads(written.read_text(encoding="utf-8"))
        assert said.pop("balance/1/x") == "500.00"
        return said
    return ask




def test_only_a_ticked_bill_with_a_line_loses_its_zero(pages, becomes):
    """The 0.00 goes from *Electric*, *Hotel* and *Water*, each ticked and on a line.

    What stays: *Parking* and *Gas*, ticked in nothing, keep theirs; *Phone* has no line and was
    offered none; *Visa bill*, put on a card, was offered none; nor is a transfer a bill.
    """
    before = {
        "Electric": "40.00, 45.00, 40.00, 40.00, 40.00, 0.00, 45.00, 40.00, -40.00",
        "Hotel": "40.00, 45.00, 80.00, 40.00, 80.00, 0.00, 45.00, 40.00",
        "Water": "40.00, 45.00, 25.00, 15.00, 40.00, 25.00, 15.00, 0.00, 45.00, 40.00, "
                 "-25.00, -15.00",
    }
    assert becomes(_NOT_OFFERED, {
        page.figure: before.get(name, page.said) for name, page in pages.items()
    }) == {page.figure: page.said for page in pages.values()}


def test_a_matched_payments_boxes_are_locked(auth_client, pages, becomes):
    """The 0.00 goes from *Gas* and *Savings*, the last two offered one on a line of their own.

    *Hotel* and *Parking* share a line, so each says its 80.00, the 40.00 and the plan of 45.00,
    and asks nothing.  The others say what they did.
    """
    locked = {
        **{name: page.said for name, page in pages.items()},
        "Gas": "40.00, 45.00, 40.00, 40.00, 40.00, 45.00, 40.00, -40.00",
        "Savings": "60.00, 60.00, 60.00, 60.00, 60.00, 60.00, 75.00",
        "Hotel": "80.00, 40.00, 45.00", "Parking": "80.00, 40.00, 45.00",
    }

    assert becomes(_LOCKED, {page.figure: page.said for page in pages.values()}) == {
        page.figure: locked[name] for name, page in pages.items()
    }
    assert {
        name: figures_text(amounts_on(parsed(
            auth_client.get(page.address).get_data(as_text=True),
        ))) for name, page in pages.items()
    } == locked
