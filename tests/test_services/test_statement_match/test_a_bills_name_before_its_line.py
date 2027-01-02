"""A charge that would start a new item under a bill's name before its bank line (step#8039).

**The example**: Electric is planned at $120.00, and the bank's $50.00 of Jan 19, read on Jan 20,
is put in a new item called Electric.  No bank line explains the bill yet, or all of it, so the
charge could be for it, and recorded beside it $50.00 comes out of Unplanned for planned money.

What is asked of a bill whose every payment has its line is ``test_a_paid_bills_name.py``.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_match import (
    AddPass,
    MintedEnvelopes,
    NewEnvelope,
    PurchaseCreation,
    create_purchase_from_line,
    file_new_swipes,
    review_set,
)
from tests._another_charge import JAN_19, a_line, electric_and_a_statement
from tests._cards import add_card, give_it_its_payment
from tests._electric_in_parts import FIFTY, JAN_17, JAN_20, seventy_paid
from tests._empty import EMPTY_TUPLE
from tests._events import matched, paid, payment_of
from tests._filed_lines import as_shown, turned_down
from tests._ledger_rows import a_purchase
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import add_txn, freeze_today, one_off_row_of

_ASKED = r"it could be the \$120\.00 item you already have\.  Nothing was changed\.  Say first"


@pytest.fixture(name="books")
def _books(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00, not paid, and an import of checking's."""
    freeze_today(monkeypatch, JAN_20)
    return electric_and_a_statement(seed_user, seed_periods)


def _called(books, line, name="Electric"):
    """The ADD of *line* to a new envelope called *name*, with nothing answered."""
    return PurchaseCreation(
        line_id=line.id, reviewed_line=as_shown(line), new_envelope=NewEnvelope(
            name=name, category_id=books.seed_user["categories"]["Groceries"].id,
        ),
    )


def _pressed(books, add, account=None):
    """Press *add* as it is sent; whether an item was made for it."""
    scope = a_scope(books.seed_user, account)
    return create_purchase_from_line(
        add, AddPass.after_the_matches(scope, filed_at_import=False), MintedEnvelopes.none_yet(),
    ).envelope_created


def _asked_about(books, add, account=None):
    """The rows *add* asks about, as ``[(name, figure)]``."""
    held = review_set(a_scope(books.seed_user, account)).held_if_added(add)
    return [] if held is None else [(row.name, abs(row.cash_amount)) for row in held.rows]


def _envelope(books, period, name="Electric"):
    """A one-time envelope called *name* in *period*, open at $80.00, with nothing in it."""
    row = one_off_row_of(
        period, name=name, amount="80.00", is_envelope=True,
        user_id=books.seed_user["user"].id, account_id=books.seed_user["account"].id,
        scenario_id=books.seed_user["scenario"].id,
        transaction_type_id=books.bill.transaction_type_id,
        category_id=books.seed_user["categories"]["Groceries"].id,
    )
    db.session.commit()
    return row


class TestItIsAskedAbout:
    """Nothing is recorded until he says whether it is for the bill."""

    @pytest.mark.parametrize("typed", ["Electric", " electric ", "ELECTRIC"])
    def test_a_bill_not_paid(self, books, typed):
        """Capitals and spaces make no other name of it."""
        with pytest.raises(ValidationError, match=_ASKED):
            _pressed(books, _called(books, a_line(books), typed))

    def test_a_bill_marked_paid(self, books):
        """It has no bank line, so the charge could be for what he marked."""
        paid(books.bill, on=JAN_17)

        with pytest.raises(ValidationError, match=_ASKED):
            _pressed(books, _called(books, a_line(books)))

    def test_an_envelope_marked_paid_at_one_figure(self, books):
        """It holds no purchase, so what he marked is one payment, as a bill's is."""
        gift = _envelope(books, books.periods[1], "Mother's Day")
        paid(gift, on=JAN_17)
        add = _called(books, a_line(books), "Mother's Day")

        assert _asked_about(books, add) == [("Mother's Day", Decimal("80.00"))]
        with pytest.raises(ValidationError, match=r"it could be the \$80\.00 item"):
            _pressed(books, add)

    def test_what_is_left_of_a_bill_paid_in_part(self, books):
        """$70.00 has its line, and the $20.00 could be for the $50.00 still to come."""
        seventy_paid(books.bill)
        matched(a_line(books, "-70.00", JAN_17), payment_of(books.bill))
        add = _called(books, a_line(books, "-20.00"))

        assert _asked_about(books, add) == [("Electric", FIFTY)]
        with pytest.raises(ValidationError, match=r"it could be the \$50\.00 item"):
            _pressed(books, add)

    def test_one_suggested_for_another_charge(self, books):
        """$120.00 of Jan 17 is suggested as the bill, and the $50.00 could be more of it."""
        a_line(books, "-120.00", JAN_17)
        add = _called(books, a_line(books))

        held = review_set(a_scope(books.seed_user)).held_if_added(add)

        assert [(one.row.name, one.suggested_for.amount) for one in held.others_here] == [
            ("Electric", Decimal("-120.00")),
        ]
        with pytest.raises(ValidationError, match=_ASKED):
            _pressed(books, add)

    def test_one_on_another_account_of_his(self, books):
        """It is planned on Checking, and the charge is on the card."""
        card = add_card(books.seed_user)
        give_it_its_payment(card, books.account, since=date(2026, 12, 31))
        line = a_bank_line(
            books.seed_user, an_import(books.seed_user, account=card), amount="-50.00",
            posted_on=JAN_19, description="POWER CO",
        )
        db.session.commit()

        with pytest.raises(ValidationError, match=_ASKED):
            _pressed(books, _called(books, line), card)

    def test_one_he_made_before_is_picked(self, books):
        """From *Another envelope*, it starts an Electric in this paycheck all the same."""
        before = _envelope(books, books.periods[0])
        line = a_line(books)

        with pytest.raises(ValidationError, match=_ASKED):
            _pressed(books, PurchaseCreation(
                line_id=line.id, reviewed_line=as_shown(line), template_id=before.template_id,
            ))

    def test_a_typed_name_the_paycheck_has_an_envelope_of(self, books):
        """The name could mean either, so it is asked about before it goes in the envelope."""
        _envelope(books, books.periods[1])

        with pytest.raises(ValidationError, match=_ASKED):
            _pressed(books, _called(books, a_line(books)))

    def test_every_bill_of_the_name(self, books):
        """One of this paycheck and one of the next, each near enough to be it."""
        add_txn(db.session, books.seed_user, books.periods[2], "Electric", "95.00")
        db.session.commit()

        assert sorted(_asked_about(books, _called(books, a_line(books)))) == [
            ("Electric", Decimal("95.00")), ("Electric", Decimal("120.00")),
        ]


class TestItIsNotAskedAbout:
    """What the charge could not be for, or what he has said already."""

    def test_another_name(self, books):
        """Electrician is not Electric."""
        assert _pressed(books, _called(books, a_line(books), "Electrician"))

    def test_an_envelope_still_open(self, books):
        """Planned for the next paycheck: what is spent from it is a purchase, and not it."""
        _envelope(books, books.periods[2], "Camping")

        assert _pressed(books, _called(books, a_line(books), "Camping"))

    def test_a_purchase_of_the_name(self, books):
        """$30.00 of chairs are in an envelope already, and the $50.00 is another sum."""
        camping = _envelope(books, books.periods[1], "Camping")
        a_purchase(
            books.seed_user, camping, amount="30.00", description="Chairs", purchased_on=JAN_19,
        )
        db.session.commit()

        assert _pressed(books, _called(books, a_line(books), "Chairs"))

    def test_a_bill_of_a_far_paycheck(self, books):
        """Planned from Feb 13, which is more than two weeks after Jan 19."""
        add_txn(db.session, books.seed_user, books.periods[3], "Water", "40.00")
        db.session.commit()

        assert _pressed(books, _called(books, a_line(books), "Water"))

    def test_an_envelope_of_the_name_he_presses(self, books):
        """Its own button names it, and it is no bill."""
        envelope = _envelope(books, books.periods[1])
        line = a_line(books)

        assert not _pressed(books, PurchaseCreation(
            line_id=line.id, reviewed_line=as_shown(line), transaction_id=envelope.id,
        ))

    def test_the_bill_suggested_for_this_line_once_he_has_said_no(self, books):
        """$120.00 is not Electric, he says; then an Electric he makes is something else."""
        line = a_line(books, "-120.00")
        add = turned_down(a_scope(books.seed_user), _called(books, line))

        assert _pressed(books, add)


def test_a_rule_that_would_start_an_electric_waits(books):
    """At import nobody is there to answer, and the receipt says what it could be."""
    a_rule(
        books.seed_user, "Power Co", envelope_name="Electric",
        category_id=books.seed_user["categories"]["Groceries"].id,
    )
    line = a_line(books, merchant="Power Co")

    filing = file_new_swipes(a_scope(books.seed_user), books.statement.id)

    assert filing.outcome.applied == EMPTY_TUPLE
    (held,) = filing.withheld
    assert held.line.line_id == line.id
    assert held.reason == (
        "your records already hold $120.00 leaving that no bank line explains, called Electric, "
        "so recording it automatically could count the same money twice"
    )
