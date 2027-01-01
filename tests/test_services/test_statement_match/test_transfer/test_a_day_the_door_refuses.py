"""A line has no Transfer where the door would refuse it whatever account is picked.

task#5698 of step#5047.  The adversarial review found TRANSFER offered on a line
its door refuses for any account: a day the bank posts after today, and a day no
saved paycheck holds.  The page asked its question, the press was refused, and
the line came back to invite the same press.  The choice is left out on those
lines now, and a refusal that turns on the account picked (the other account's
books not reaching the line's day) is asked once it is picked.
"""

from datetime import timedelta

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_match import review_set, transfer_question
from app.utils.dates import display_today
from tests._made_transfers import (
    a_savings,
    a_savings_opening_after,
    a_transfer_line,
    make_transfer,
    other_books_refusal,
)
from tests._plans import day_of
from tests._review_pass import a_scope
from tests._test_helpers import last_covered_day

from .._the_page import only_line
from ._helpers import nothing_written


def _door_refusal(seed_user, line, other):
    """Return the TRANSFER door's refusal of *line* named against *other*."""
    with pytest.raises(ValidationError) as refusal:
        make_transfer(seed_user, line, other)
    return str(refusal.value)


class TestALineOfADayTheDoorRefuses:
    """The door's two refusals of the day, whatever account is picked."""

    def test_a_day_still_to_come(self, seed_user):
        """A pending item the bank posts three days from now.

        The seeded paychecks end in 2024, so no saved paycheck holds the day
        either: the door asks the day against today first.
        """
        savings = a_savings(seed_user)
        day = display_today() + timedelta(days=3)
        line = a_transfer_line(seed_user, posted_on=day)
        db.session.flush()
        assert day > last_covered_day(seed_user["bootstrap_period"])

        assert only_line(seed_user).choices.transfer is None
        assert _door_refusal(seed_user, line, savings) == (
            f"Your bank posts this line on {day.isoformat()}, which has not "
            "happened yet.  An item says the day its money moved, so there "
            "is nothing to record until then.  Nothing was changed."
        )
        assert nothing_written(seed_user)

    def test_a_day_no_saved_paycheck_holds(self, seed_user):
        """A line 400 days past the last saved paycheck, and before today."""
        savings = a_savings(seed_user)
        beyond = last_covered_day(seed_user["bootstrap_period"]) + timedelta(
            days=400,
        )
        line = a_transfer_line(seed_user, posted_on=beyond)
        db.session.flush()
        # The day must be past, so the paycheck refusal is the one reached.
        assert beyond < display_today()

        assert only_line(seed_user).choices.transfer is None
        assert _door_refusal(seed_user, line, savings) == (
            f"No pay period covers {beyond.isoformat()}, so there is no "
            "budget for this transfer to belong to.  Extend your pay schedule "
            "to cover that day first.  Nothing was changed."
        )
        assert nothing_written(seed_user)

    def test_a_day_the_door_takes_is_offered(self, seed_user):
        """The control: five days into the seeded paycheck, long past."""
        savings = a_savings(seed_user)
        a_transfer_line(seed_user)
        db.session.flush()

        (end,) = only_line(seed_user).choices.transfer.accounts
        assert end.account_id == savings.id

    def test_the_other_accounts_books_are_asked_once_it_is_picked(self, seed_user):
        """Rainy Day's books open the day after the line.

        The one refusal of a day that turns on the account.  Another account
        may still be the other end, so Transfer is offered; picking Rainy Day
        says why it cannot be that one, before any press, in the door's words
        without *Nothing was changed.*: nothing was pressed.
        """
        day = day_of(seed_user, 5)
        line = a_transfer_line(seed_user, posted_on=day)
        savings, opened = a_savings_opening_after(seed_user, day)
        db.session.flush()
        scope = a_scope(seed_user)
        review = review_set(scope)

        (end,) = only_line(seed_user).choices.transfer.accounts
        assert end.account_id == savings.id
        with pytest.raises(ValidationError) as asked:
            transfer_question(
                scope, review, review.card_subject(line.id).line, savings.id,
            )

        assert str(asked.value) == other_books_refusal(day, opened)
        assert _door_refusal(seed_user, line, savings) == (
            f"{asked.value}  Nothing was changed."
        )
        assert nothing_written(seed_user)
