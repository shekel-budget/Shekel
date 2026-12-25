"""One purchase as its list draws it: the figure's direction, its days, and which marks it bears.

Three facts about a purchase's account are easy to take for one another, so each is asked of
the purchases that tell them apart: whether the account is a card, whether it is a card other
than the one its row lives on, and whether it is the row's account at all.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.routes._render_helpers import fragment_amounts
from app.services import entry_service
from app.services.entry_service import build_entry_lists_dict, spent_on_a_card
from app.services.money_moved import purchases_of
from app.services.movement_account import owner_accounts
from app.services.pay_calendar import FiledRow, calendar_for
from tests._cards import add_card
from tests._events import bought
from tests._test_helpers import capture_sql_statements

# Pylint: ``shekel-private-module-import`` -- the plans the event package's own tests are made on.
# pylint: disable=shekel-private-module-import
from tests.test_events._plans import a_plan, day_of, savings_of


def _list_of(envelope):
    """Return *envelope*'s purchase list as its owner is shown it."""
    db.session.commit()
    period = calendar_for(envelope.user_id).require_period(FiledRow.for_row(envelope))
    return build_entry_lists_dict(
        [envelope], fragment_amounts(envelope).budgets, {period.period_id: period},
        owner_accounts(envelope.user_id), envelope.user_id,
    )[envelope.id]


def _marks(line):
    """Return *line*'s account as the list marks it."""
    return line.account_name, line.account_is_card, line.on_a_card


@pytest.fixture(name="groceries")
def _groceries(app, seed_user):
    """An open $500.00 Groceries envelope on checking."""
    del app
    return a_plan(seed_user, "Groceries", "500.00", is_envelope=True)


class TestALine:
    """What one line says of one purchase."""

    def test_a_purchase_the_bank_has_taken(self, groceries, seed_user):
        """$42.17 at Kroger, bought on the first day and posted two days later."""
        bought(
            groceries, Decimal("42.17"), day_of(seed_user), bank_day=day_of(seed_user, 2),
            description="Kroger",
        )

        (line,) = _list_of(groceries).lines

        assert (line.version, line.name) == (1, "Kroger")
        assert line.amount == Decimal("42.17")
        assert (line.bought_on, line.posted_on) == (day_of(seed_user), day_of(seed_user, 2))
        assert line.account_id == groceries.account_id
        assert not line.out_of_period
        assert not line.removal.frees_a_line

    def test_a_refund_not_yet_posted(self, groceries, seed_user):
        """$12.00 back is -$12.00 in the plan's direction, and no day has been seen for it."""
        bought(groceries, Decimal("-12.00"), day_of(seed_user, 1))

        (line,) = _list_of(groceries).lines

        assert (line.amount, line.posted_on) == (Decimal("-12.00"), None)

    def test_one_made_outside_its_paycheck(self, groceries, seed_user):
        """The day before the payday belongs to the paycheck before; the payday does not."""
        bought(groceries, Decimal("5.00"), day_of(seed_user) - timedelta(days=1))
        bought(groceries, Decimal("6.00"), day_of(seed_user))

        assert [
            (line.amount, line.out_of_period) for line in _list_of(groceries).lines
        ] == [(Decimal("5.00"), True), (Decimal("6.00"), False)]

    def test_one_saved_again(self, groceries, seed_user):
        """The edit door takes the line's id, and the version counts the saves."""
        bought(groceries, Decimal("4.00"), day_of(seed_user), description="Milk")
        (before,) = _list_of(groceries).lines
        entry_service.update_entry(
            before.id, groceries.user_id, description="Milk and eggs",
        )

        (line,) = _list_of(groceries).lines

        assert (line.id, line.name, line.version) == (before.id, "Milk and eggs", 2)


class TestItsAccount:
    """Which account it was paid from, and which of the two card marks it bears."""

    def test_under_an_envelope_on_checking(self, groceries, seed_user):
        """From checking, from Savings and on the Visa: only the Visa's is on a card."""
        savings, visa = savings_of(seed_user), add_card(seed_user)
        for amount, account in (("1.00", None), ("2.00", savings), ("3.00", visa)):
            bought(groceries, Decimal(amount), day_of(seed_user), account=account)

        purchases = _list_of(groceries)

        assert [_marks(line) for line in purchases.lines] == [
            (seed_user["account"].name, False, False),
            ("Savings", False, False),
            ("Visa", True, True),
        ]
        assert spent_on_a_card(purchases_of(groceries)) == Decimal("3.00")

    def test_under_an_envelope_on_the_card_itself(self, app, seed_user):
        """Its money is on a card, and its form draws no tick, so it bears no card mark."""
        del app
        dining = a_plan(
            seed_user, "Dining", "80.00", is_envelope=True, account=add_card(seed_user),
        )
        bought(dining, Decimal("19.50"), day_of(seed_user))

        assert [_marks(line) for line in _list_of(dining).lines] == [("Visa", True, False)]
        assert spent_on_a_card(purchases_of(dining)) == Decimal("0")


@pytest.mark.parametrize("asks", [
    lambda envelope: spent_on_a_card(purchases_of(envelope)), _list_of,
], ids=["the cell's sum", "the list"])
def test_eight_purchases_on_a_card_read_it_as_often_as_one(app, seed_user, asks):
    """The session forgets an account nothing refers to, so a read per purchase is a query each.

    The card is archived, so no list of the owner's accounts holds it, and everything the
    test made is dropped before each count.
    """
    del app
    visa = add_card(seed_user)
    ids = []
    for name, purchases in (("Groceries", 1), ("Dining", 8)):
        envelope = a_plan(seed_user, name, "500.00", is_envelope=True)
        for _ in range(purchases):
            bought(envelope, Decimal("10.00"), day_of(seed_user), account=visa)
        ids.append(envelope.id)
    visa.is_active = False
    db.session.commit()

    counts = []
    for envelope_id in ids:
        db.session.expunge_all()
        envelope = db.session.get(Transaction, envelope_id)
        _answer, statements = capture_sql_statements(lambda row=envelope: asks(row))
        counts.append(len(statements))

    assert counts[0] == counts[1] > 0
