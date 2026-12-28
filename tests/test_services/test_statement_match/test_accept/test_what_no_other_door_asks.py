"""What a match refuses by itself, since it writes nothing on money recorded already.

A purchase or a payment that was there before the match goes through no other door (step#7252),
so what those doors refused of the bank's days is the match's to refuse, before anything is
written.  And what each item reads once the line is joined is asked of each by itself.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_match import accept_match
from app.utils.dates import display_today
from tests._events import event, event_of, match_on, matches, paid
from tests._test_helpers import create_account_of_type, create_settled_transfer
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_purchase,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
)

from ._helpers import _submit


@pytest.fixture(name="day")
def _day(seed_user):
    """The first day of the owner's paycheck."""
    return seed_user["bootstrap_period"].start_date


def _kroger(seed_user, bought_on):
    """A $25.00 purchase of *bought_on* in Groceries, which no bank has shown."""
    envelope = a_transaction(seed_user, name="Groceries", amount="100.00", is_envelope=True)
    return a_purchase(seed_user, envelope, amount="25.00", purchased_on=bought_on)


class TestTheBanksDays:
    """Two that no record can be read by."""

    def test_a_line_posted_after_today_is_refused(self, seed_user, day):
        """A pending line the bank dates tomorrow: its money has not moved."""
        tomorrow = display_today() + timedelta(days=1)
        purchase = _kroger(seed_user, day)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-25.00", posted_on=tomorrow,
        )

        with pytest.raises(ValidationError) as refused:
            _submit(seed_user, lines=[line], entries=[purchase])

        assert tomorrow.isoformat() in str(refused.value)
        assert "has not happened yet" in str(refused.value)
        assert (event(purchase.ref), matches()) == (purchase, ())

    def test_a_purchase_the_bank_says_was_made_after_it_took_the_money_is_refused(
        self, seed_user, day,
    ):
        """Bought day 5 by his word; posted day 2 and made day 3 by the bank's.

        The bank took the money before the day he gives and before the day it gives itself, so
        nothing says when it was bought.  The refusal names the way on, and the way on works:
        put right to day 2, it is matched and reads day 2.
        """
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-25.00",
            posted_on=day + timedelta(days=2), transaction_on=day + timedelta(days=3),
        )
        purchase = _kroger(seed_user, day + timedelta(days=5))

        with pytest.raises(ValidationError) as refused:
            _submit(seed_user, lines=[line], entries=[purchase])

        way_on = (day + timedelta(days=2)).isoformat()
        assert f"Change the day you bought it to {way_on} or earlier" in str(refused.value)
        assert (event(purchase.ref), matches()) == (purchase, ())

        put_right = _kroger(seed_user, day + timedelta(days=2))
        _submit(seed_user, lines=[line], entries=[put_right])

        assert event(put_right.ref).happened_on == day + timedelta(days=2)


class TestWhatEachReadsOnceMatched:
    """One line several items share says what they come to, and nothing of each."""

    def test_a_transfer_reading_two_ways_on_two_shared_lines_is_refused(self, seed_user, day):
        """$50.00 put down for a transfer, which checking's bank then says was $51.50.

        Checking's -$76.50 is the transfer and a $25.00 bill, the $1.50 between them put on
        the transfer.  Savings' +$81.50 is the transfer and a $30.00 gift, and the page adds
        them up to it.  But on Savings' line the gift is what the transfer leaves of it, and
        the transfer's own amount there is the $50.00 put down: the gift would read $31.50.
        """
        savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        transfer = create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
            amount=Decimal("50.00"), settled_on=day,
        )
        water = a_transaction(seed_user, name="Water", amount="25.00", template=False)
        paid(water, on=day)
        scope = a_scope(seed_user)
        agreed = a_submission(
            scope, transfers=[transfer], transactions=[water], residual="-1.50",
            lines=[a_bank_line(
                seed_user, an_import(seed_user), amount="-76.50", posted_on=day,
            )],
        )
        [the_transfer] = [row for row in agreed.rows if row.cash_amount == Decimal("-50.00")]
        accept_match(
            replace(agreed, consent=replace(agreed.consent, on_row=the_transfer)), scope,
        )
        assert event_of(transfer).amount == Decimal("51.50")
        gift = a_transaction(
            seed_user, name="Gift", amount="30.00", income=True, template=False,
            account=savings,
        )
        paid(gift, on=day)
        before = event_of(gift)
        line = a_bank_line(
            seed_user, an_import(seed_user, savings), amount="81.50", posted_on=day,
        )

        db.session.commit()
        scope = a_scope(seed_user, savings)

        with pytest.raises(ValidationError) as refused:
            accept_match(
                a_submission(scope, transfers=[transfer], transactions=[gift], lines=[line]),
                scope,
            )
        db.session.rollback()

        assert "Gift would not read as you reviewed it: +30.00" in str(refused.value)
        assert "+31.50 once matched" in str(refused.value)
        assert match_on(line.id) is None
        assert event_of(gift) == before
