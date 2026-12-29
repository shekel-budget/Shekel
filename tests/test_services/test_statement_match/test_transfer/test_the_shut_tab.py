"""Where TRANSFER is shut because its door refuses the line whatever account is picked.

task#5698 of step#5047.  The adversarial review found TRANSFER drawn open on a
line its door refuses for any account: a day the bank posts after today, and a
day no saved paycheck holds.  The pane asked its question, Apply refused, and
the refused card came back open on TRANSFER to invite the same press.  The
tab is shut on those lines now, in the door's own words, and a refusal that
turns on the account picked (the other account's books not reaching the
line's day) is asked once it is picked.

Each case grades the screen's sentence against the door's for the same line,
which is the claim the fix makes about itself: one spelling, the door's,
with *Nothing was changed.* the only difference, because the tab is drawn
before any press.
"""

from datetime import timedelta

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_match import (
    review_set,
    transfer_question,
    transfer_waits,
)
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

from ._helpers import nothing_written


def _waits(seed_user, line):
    """Return why the page shuts *line*'s TRANSFER, as its card is drawn."""
    review = review_set(a_scope(seed_user))
    subject = review.card_subject(line.id)
    return transfer_waits(review, subject.line, subject.proposal)


def _door_refusal(seed_user, line, other):
    """Return the TRANSFER door's refusal of *line* named against *other*."""
    with pytest.raises(ValidationError) as refusal:
        make_transfer(seed_user, line, other)
    return str(refusal.value)


class TestTheLinesOwnDayShutsTheTab:
    """The door's two refusals of the day, whatever account is picked."""

    def test_a_day_still_to_come_is_shut_in_the_doors_words(self, seed_user):
        """A pending item the bank posts three days from now.

        The seeded paychecks end in 2024, so no saved paycheck holds the day
        either: the door asks the day against today first, and so does the
        tab, so the sentence is the future one.
        """
        savings = a_savings(seed_user)
        day = display_today() + timedelta(days=3)
        line = a_transfer_line(seed_user, posted_on=day)
        db.session.flush()
        assert day > last_covered_day(seed_user["bootstrap_period"])

        waits = _waits(seed_user, line)

        assert waits == (
            f"Your bank posts this line on {day.isoformat()}, which has not "
            "happened yet.  A row records the day its money moved, so there "
            "is nothing to record until then."
        )
        assert _door_refusal(seed_user, line, savings) == (
            f"{waits}  Nothing was changed."
        )
        assert nothing_written(seed_user)

    def test_a_day_no_saved_paycheck_holds_is_shut_in_the_doors_words(self, seed_user):
        """A line 400 days past the last saved paycheck, and before today."""
        savings = a_savings(seed_user)
        beyond = last_covered_day(seed_user["bootstrap_period"]) + timedelta(
            days=400,
        )
        line = a_transfer_line(seed_user, posted_on=beyond)
        db.session.flush()
        # The day must be past, so the paycheck refusal is the one reached.
        assert beyond < display_today()

        waits = _waits(seed_user, line)

        assert waits == (
            f"No pay period covers {beyond.isoformat()}, so there is no "
            "budget for this transfer to belong to.  Extend your pay schedule "
            "to cover that day first."
        )
        assert _door_refusal(seed_user, line, savings) == (
            f"{waits}  Nothing was changed."
        )
        assert nothing_written(seed_user)

    def test_a_day_the_door_takes_leaves_the_tab_open(self, seed_user):
        """The control: five days into the seeded paycheck, long past."""
        a_savings(seed_user)
        line = a_transfer_line(seed_user)
        db.session.flush()

        assert _waits(seed_user, line) is None


class TestTheOtherAccountsBooksAreAskedOnceItIsPicked:
    """The one day refusal that turns on the account: asked by the pane, not the tab."""

    def test_the_pane_asks_the_doors_sentence_and_the_tab_stays_open(self, seed_user):
        """Rainy Day's books open the day after the line.

        Another account may still be the other end, so the tab stays open;
        picking Rainy Day says why it cannot be that one, before Apply, in
        the door's words without *Nothing was changed.*: nothing was pressed.
        """
        day = day_of(seed_user, 5)
        line = a_transfer_line(seed_user, posted_on=day)
        savings, opened = a_savings_opening_after(seed_user, day)
        db.session.flush()
        scope = a_scope(seed_user)
        review = review_set(scope)
        subject = review.card_subject(line.id)

        assert transfer_waits(review, subject.line, subject.proposal) is None
        with pytest.raises(ValidationError) as asked:
            transfer_question(scope, review, subject.line, savings.id)

        assert str(asked.value) == other_books_refusal(day, opened)
        assert _door_refusal(seed_user, line, savings) == (
            f"{asked.value}  Nothing was changed."
        )
        assert nothing_written(seed_user)
