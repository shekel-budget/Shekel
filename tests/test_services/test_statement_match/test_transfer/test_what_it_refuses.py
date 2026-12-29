"""What the TRANSFER door refuses, each refusal before its first write.

The door is called directly (``_helpers.make``), so no savepoint stands
between a refusal and what it might have written: each case asserts that no
transfer, no definition and no match act exists afterwards, which is what
grades *before the first write* rather than *eventually rolled back*.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.utils.dates import display_today
from tests._made_transfers import a_card, a_savings, a_transfer_line, make_transfer, transfers_of
from tests._plans import day_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    create_account_of_type,
    last_covered_day,
    restate_account_opening,
)

from ._helpers import nothing_written


class TestTheLineAndTheOtherAccount:
    """The line must be this account's and unanswered; the other, the owner's and live."""

    def test_a_line_already_matched_is_refused(self, seed_user):
        """A second press on one line would move the money twice."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)
        make_transfer(seed_user, line, savings)
        db.session.flush()

        with pytest.raises(ValidationError, match="already matched"):
            make_transfer(seed_user, line, savings)

        assert len(transfers_of(seed_user)) == 1

    def test_a_line_on_another_owners_account_is_refused(self, seed_user, second_user):
        """The pass is the one statement of whose lines may be reached."""
        savings = a_savings(seed_user)
        theirs = a_bank_line(
            second_user, an_import(second_user), amount="-500.00",
        )

        with pytest.raises(ValidationError):
            make_transfer(seed_user, theirs, savings)

        assert nothing_written(seed_user)

    def test_another_owners_account_is_not_found(self, seed_user, second_user):
        """A foreign account answers as a missing one: no existence oracle."""
        line = a_transfer_line(seed_user)
        foreign = second_user["account"].id
        missing = foreign + 1_000_000

        with pytest.raises(NotFoundError) as foreign_refusal:
            make_transfer(seed_user, line, foreign)
        with pytest.raises(NotFoundError) as missing_refusal:
            make_transfer(seed_user, line, missing)

        assert str(foreign_refusal.value) == f"Account {foreign} not found."
        assert str(missing_refusal.value) == f"Account {missing} not found."
        assert nothing_written(seed_user)

    def test_the_lines_own_account_is_refused(self, seed_user):
        """A transfer moves money between two accounts."""
        line = a_transfer_line(seed_user)

        with pytest.raises(ValidationError, match="already on"):
            make_transfer(seed_user, line, seed_user["account"])

        assert nothing_written(seed_user)

    def test_an_archived_account_is_refused(self, seed_user):
        """An archived account takes no new money."""
        savings = a_savings(seed_user)
        savings.is_active = False
        line = a_transfer_line(seed_user)

        with pytest.raises(ValidationError, match="Rainy Day is archived"):
            make_transfer(seed_user, line, savings)

        assert nothing_written(seed_user)


class TestTheSource:
    """Never out of a card or a loan (``transfer_service.reject_unmodeled_source``)."""

    def test_money_leaving_a_card_is_refused(self, seed_user):
        """A card's outflow is a purchase on it, never a transfer out."""
        card = a_card(seed_user)
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user, account=card, amount="-40.00")

        with pytest.raises(ValidationError, match="out of a credit card"):
            make_transfer(seed_user, line, savings, account=card)

        assert nothing_written(seed_user)

    def test_money_arriving_from_a_loan_is_refused(self, seed_user):
        """+$500.00 on Checking from a loan would be a disbursement."""
        loan = create_account_of_type(
            seed_user, db.session, "Auto Loan", "Car Loan",
        )
        line = a_transfer_line(seed_user, amount="500.00")

        with pytest.raises(ValidationError, match="out of a loan"):
            make_transfer(seed_user, line, loan)

        assert nothing_written(seed_user)


class TestTheDay:
    """Not ahead of today, inside both accounts' books, and in a saved paycheck."""

    def test_a_day_in_the_future_is_refused(self, seed_user):
        """R-EJ: a settled day is a day money has moved."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user, posted_on=display_today() + timedelta(days=3))

        with pytest.raises(ValidationError, match="has not happened yet"):
            make_transfer(seed_user, line, savings)

        assert nothing_written(seed_user)

    def test_a_day_this_accounts_books_hold_is_refused(self, seed_user):
        """Checking's books opening after the line already hold its money."""
        savings = a_savings(seed_user)
        day = day_of(seed_user, 5)
        line = a_transfer_line(seed_user, posted_on=day)
        restate_account_opening(db.session, seed_user["account"], day)

        with pytest.raises(ValidationError, match="Checking's books open on"):
            make_transfer(seed_user, line, savings)

        assert nothing_written(seed_user)

    def test_a_day_the_other_accounts_books_hold_is_refused_by_its_name(self, seed_user):
        """The other side borrows the day, so the other account's books bound it too.

        The settle refuses this day as well, but after the transfer exists
        and in words about "this account"; the door names the account.
        """
        savings = a_savings(seed_user)
        day = day_of(seed_user, 5)
        line = a_transfer_line(seed_user, posted_on=day)
        opened = day + timedelta(days=1)
        restate_account_opening(db.session, savings, opened)

        with pytest.raises(ValidationError) as refusal:
            make_transfer(seed_user, line, savings)

        assert str(refusal.value) == (
            f"Your bank posted this line on {day.isoformat()}, and Rainy "
            f"Day's books open on {opened.isoformat()}, so money moved to it "
            "by then is already inside what they open with.  If this money "
            "really moved to Rainy Day, its books have to start before "
            f"{day.isoformat()} first.  Nothing was changed."
        )
        assert nothing_written(seed_user)

    def test_a_day_no_saved_paycheck_covers_is_refused(self, seed_user):
        """A line past the last saved paycheck has none to be placed in."""
        savings = a_savings(seed_user)
        beyond = last_covered_day(seed_user["bootstrap_period"]) + timedelta(
            days=400,
        )
        line = a_transfer_line(seed_user, posted_on=beyond)
        # The day must be past, so the paycheck refusal is the one reached.
        assert beyond < display_today()

        with pytest.raises(ValidationError, match="No pay period covers"):
            make_transfer(seed_user, line, savings)

        assert nothing_written(seed_user)

    def test_the_refusals_leave_the_money_where_it_was(self, seed_user):
        """The control: the same press on a day both books hold lands $500.00."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)

        made = make_transfer(seed_user, line, savings)

        assert made.amount == Decimal("-500.00")
        assert len(transfers_of(seed_user)) == 1
