"""Which paychecks are finished, and everything spent in them known (step#7650, task#7910).

``seed_periods_today`` puts today in paycheck 4 of 10, so 0 to 3 have ended.  What each case
says is which of those the bank's files let count.
"""

from datetime import date, timedelta

import pytest

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.bank_file_coverage import SpendingShown
from app.services.finished_paychecks import paychecks_of_the_year
from tests._cards import add_card
from tests._statement_rows import an_import

_MAR_1, _MAR_5, _MAR_18 = date(2026, 3, 1), date(2026, 3, 5), date(2026, 3, 18)


@pytest.mark.parametrize("covered, answer", [
    pytest.param((), True, id="no account has a file"),
    pytest.param((((_MAR_1, _MAR_18),),), False, id="to its last day"),
    pytest.param((((_MAR_1, date(2026, 3, 22)),),), False, id="4 days past it"),
    pytest.param((((_MAR_1, date(2026, 3, 23)),),), True, id="5 days past it"),
    pytest.param((((_MAR_5, date(2026, 3, 23)),),), True, id="from its first day"),
    pytest.param((((date(2026, 3, 10), date(2026, 3, 23)),),), True, id="begun part way"),
    pytest.param((((date(2026, 3, 23), date(2026, 4, 9)),),), True, id="begun 5 days past"),
    pytest.param((((date(2026, 3, 24), date(2026, 4, 9)),),), True, id="begun after that"),
    pytest.param(
        (((_MAR_1, date(2026, 3, 9)), (date(2026, 3, 11), date(2026, 4, 9))),),
        False, id="but for one day in it",
    ),
    pytest.param(
        (((_MAR_1, date(2026, 3, 20)), (date(2026, 3, 22), date(2026, 4, 9))),),
        False, id="but for one day after it",
    ),
    pytest.param(
        (((_MAR_1, date(2026, 3, 3)), (_MAR_5, date(2026, 4, 9))),),
        True, id="but for the day before it",
    ),
    pytest.param(
        (((_MAR_1, date(2026, 4, 9)),), ((_MAR_1, _MAR_18),)),
        False, id="one account of two",
    ),
])
def test_files_show_all_spent_from_mar_5_to_mar_18(covered, answer):
    """Each account's, every one of those days and the 5 after, from its first covered day on."""
    assert SpendingShown(covered).all_of(_MAR_5, _MAR_18) is answer


def _finished(seed_user, periods):
    """Which of *periods* are finished, by their place in it, read afresh."""
    db.session.commit()
    db.session.expire_all()
    found = paychecks_of_the_year(
        seed_user["account"], BalanceContext.build(seed_user["user"].id),
    ).finished
    places = {period.id: place for place, period in enumerate(periods)}
    return [places[paycheck.period_id] for paycheck in found]


def _days_past_the_third(periods, days):
    """The day *days* after paycheck 2, the third, ends."""
    return periods[3].start_date - timedelta(days=1) + timedelta(days=days)


class TestFinishedPaychecks:
    """The ended ones, each once every account its purchases can be on has shown them."""

    def test_with_no_files_each_that_has_ended(self, seed_user, seed_periods_today):
        """Nothing is waited for, the one still running aside."""
        assert _finished(seed_user, seed_periods_today) == [0, 1, 2, 3]

    @pytest.mark.parametrize("days, finished", [(4, [0, 1]), (5, [0, 1, 2])])
    def test_the_files_of_checking_are_waited_for(
        self, seed_user, seed_periods_today, days, finished,
    ):
        """Files to the 4th day past paycheck 2 leave it out, and to the 5th let it in."""
        an_import(seed_user, declared=(
            seed_periods_today[0].start_date, _days_past_the_third(seed_periods_today, days),
        ))

        assert _finished(seed_user, seed_periods_today) == finished

    def test_one_before_the_files_began_is_not_waited_for(self, seed_user, seed_periods_today):
        """Files of paycheck 2 alone: 0 and 1 were never going to be shown, and 3 is to come."""
        an_import(seed_user, declared=(
            seed_periods_today[2].start_date, _days_past_the_third(seed_periods_today, 5),
        ))

        assert _finished(seed_user, seed_periods_today) == [0, 1, 2]

    def test_a_cards_files_are_waited_for_until_it_is_archived(
        self, seed_user, seed_periods_today,
    ):
        """Checking is shown to today and the card to paycheck 2's end: groceries go on both."""
        card = add_card(seed_user)
        first = seed_periods_today[0].start_date
        an_import(seed_user, declared=(first, seed_periods_today[4].start_date
                                       + timedelta(days=13)))
        an_import(
            seed_user, card, declared=(first, _days_past_the_third(seed_periods_today, 0)),
        )

        assert _finished(seed_user, seed_periods_today) == [0, 1]

        card.is_active = False

        assert _finished(seed_user, seed_periods_today) == [0, 1, 2, 3]

    def test_a_card_with_no_files_is_not_waited_for(self, seed_user, seed_periods_today):
        """Nobody imports it, so waiting would never end."""
        add_card(seed_user)
        an_import(seed_user, declared=(
            seed_periods_today[0].start_date, _days_past_the_third(seed_periods_today, 5),
        ))

        assert _finished(seed_user, seed_periods_today) == [0, 1, 2]
