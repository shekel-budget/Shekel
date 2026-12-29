"""Undoing one match never changes an item matched to another line (step#7252).

$500.00 is sent to Savings.  Savings' bank says $505.00 came in and the two are matched.
Checking's bank took $545.00 in one line: that transfer, and Water, a $40.00 bill.  On that
line the transfer is $505.00, by what savings' line says of it, and Water is the $40.00 left.

Without savings' line the transfer is $500.00 again, and Water would have to be $45.00.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_import import delete_import, lines_posted_on, remove_line
from tests._events import (
    event_of,
    match_on,
    matched,
    paid,
    payment_of,
    transferred,
    unmatched,
)
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_of_type, create_transfer

_REFUSED = (
    "Transfer to Savings shares a line on Checking's bank statement with another item, and "
    "that line adds up only at the $505.00 this match says it moved.  Undo the match on "
    "Checking's statement first.  Nothing was changed."
)


class _Books:
    """The module docstring's accounts, its transfer, its bill and their two bank lines."""

    def __init__(self, seed_user, *, on_savings="505.00", transfer_first=True):
        """Match savings' line for *on_savings*, then checking's, which holds Water too.

        *transfer_first* is whether the transfer was paid before Water: the newest record on
        a line that adds up is the one that takes what the others leave.
        """
        self.seed_user = seed_user
        self.savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        self.water = a_transaction(seed_user, name="Water", amount="40.00", template=False)
        self.day = seed_user["bootstrap_period"].start_date + timedelta(days=2)
        if not transfer_first:
            paid(self.water, on=self.day)
        self.sent = create_transfer(
            seed_user, self.checking, self.savings, seed_user["bootstrap_period"],
            Decimal("500.00"), name="Transfer to Savings",
        )
        transferred(self.sent, on=self.day)
        over = Decimal(on_savings) - 500
        self.savings_line = self._line(self.savings, on_savings)
        matched(self.savings_line, self.sent, difference=over or None)
        db.session.commit()
        if transfer_first:
            paid(self.water, on=self.day)
        self.checking_line = self._line(self.checking, str(-Decimal(on_savings) - 40))
        matched(self.checking_line, self.sent, self.water)
        db.session.commit()

    @property
    def checking(self):
        """The account the money left."""
        return self.seed_user["account"]

    @property
    def owner_id(self):
        """Whose accounts they are."""
        return self.seed_user["user"].id

    def _line(self, account, amount):
        """A line of *account*'s for *amount*, on a statement of its own."""
        return a_bank_line(
            self.seed_user, an_import(self.seed_user, account), amount=amount,
            posted_on=self.day,
        )

    def amounts(self):
        """What the transfer and Water moved, as every page says it, read afresh."""
        db.session.rollback()
        db.session.expire_all()
        return event_of(self.sent).amount, payment_of(self.water).amount


@pytest.fixture(name="books")
def _books(seed_user):
    """The docstring's own case."""
    return _Books(seed_user)


def _undo(books):
    """Press Undo on savings' match."""
    unmatched(match_on(books.savings_line.id))


def _remove_the_line(books):
    """Remove savings' bank line."""
    remove_line(books.savings_line.id, books.owner_id, books.savings.id)


def _delete_the_import(books):
    """Delete the import that brought savings' line in."""
    delete_import(
        books.savings_line.sightings[0].import_id, books.owner_id, books.savings.id,
    )


@pytest.mark.parametrize("end_it", [_undo, _remove_the_line, _delete_the_import])
def test_every_way_to_end_the_match_is_refused(books, end_it):
    """And both amounts, and both matches, stand."""
    with pytest.raises(ValidationError) as refused:
        end_it(books)

    assert str(refused.value) == _REFUSED
    assert books.amounts() == (Decimal("505.00"), Decimal("40.00"))
    assert match_on(books.savings_line.id) is not None
    assert match_on(books.checking_line.id) is not None


def test_the_page_says_so_before_the_press(books):
    """Beside Remove, on savings' line; removing checking's own is not refused."""
    said = {
        account.name: [
            recorded.removal.blocked
            for recorded in lines_posted_on(books.owner_id, account.id, books.day)
        ]
        for account in (books.savings, books.checking)
    }

    assert said == {"Savings": [_REFUSED], "Checking": [None]}


def test_the_shared_line_first_and_then_the_other(books):
    """Checking's undone, savings' line still says $505.00; then each is as it was entered."""
    unmatched(match_on(books.checking_line.id))
    db.session.commit()
    assert books.amounts() == (Decimal("505.00"), Decimal("40.00"))

    unmatched(match_on(books.savings_line.id))
    db.session.commit()
    assert books.amounts() == (Decimal("500.00"), Decimal("40.00"))


@pytest.mark.parametrize("said, amounts", [
    pytest.param(
        {"on_savings": "500.00"}, (Decimal("500.00"), Decimal("40.00")),
        id="savings' line says what was entered",
    ),
    pytest.param(
        {"transfer_first": False}, (Decimal("505.00"), Decimal("40.00")),
        id="the transfer takes what the bill leaves of checking's line",
    ),
])
def test_an_undo_that_changes_no_other_item_is_made(seed_user, said, amounts):
    """The transfer is still read at what checking's bank took for it."""
    books = _Books(seed_user, **said)
    assert books.amounts() == amounts

    unmatched(match_on(books.savings_line.id))
    db.session.commit()

    assert match_on(books.savings_line.id) is None
    assert books.amounts() == amounts
