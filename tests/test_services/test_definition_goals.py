"""Which goals a definition's transfers are for on each day, and what a save leaves them for.

step#7072's task#7660: :mod:`app.services.definition_goals`.  The accounts and the splits are
made up and stored nowhere: account 2's splits are 20 and up, account 3's 30 and up.
"""

from datetime import date

import pytest

from app.models.ended_accounts import TransferEndedAccounts
from app.models.recurrence_rule import RecurrenceRule
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import MoneyAccounts, accounts_of, moved
from app.services.definition_goals import (
    DefinitionSays,
    GoalsChange,
    GoalsShown,
    goals_followed,
    goals_left_by,
    goals_of,
    goals_shown,
)
from app.services.goal_splits import SideGoals
from app.utils.by_day import ByDay

_FEB_9, _FEB_10 = date(2026, 2, 9), date(2026, 2, 10)
_FEB_28, _MAR_1 = date(2026, 2, 28), date(2026, 3, 1)
_MAR_14, _MAR_15 = date(2026, 3, 14), date(2026, 3, 15)

#: The account money leaves, and the two it goes to.
_CHECKING, _SAVINGS, _HOUSE = 1, 2, 3


def _to(account_id):
    """The accounts of a transfer from checking to *account_id*."""
    return MoneyAccounts(from_account_id=_CHECKING, to_account_id=account_id)


def _put_by(account_id, split_id, *ended):
    """A definition into *account_id* for *split_id*, and each earlier (day, account, split)."""
    return TransferTemplate(
        newest_from_account_id=_CHECKING, newest_to_account_id=account_id,
        to_goal_split_id=split_id,
        ended_accounts=[
            TransferEndedAccounts(
                until_day=until_day, from_account_id=_CHECKING, to_account_id=its_account,
                to_goal_split_id=its_split,
            )
            for until_day, its_account, its_split in ended
        ],
    )


def _by_day(newest, *ended):
    """The split of the side money goes to, by day, as :func:`goals_of` answers it."""
    return ByDay(
        SideGoals(to_goal_split_id=newest),
        tuple((day, SideGoals(to_goal_split_id=split)) for day, split in ended),
    )


def _left(definition, stated, *, starts, to=None, typed=None):
    """The goals a save of *stated* leaves, which may send the money *to* another account."""
    before = accounts_of(definition)
    accounts = before if to is None else moved(before, _to(to), typed)
    return goals_left_by(definition, accounts, {
        side: GoalsChange(split_id, starts) for side, split_id in stated.items()
    }, of=accounts.newest)


def _names(split_id):
    """A form's answer for the side the money goes to."""
    return {"to_goal_split_id": split_id}


def test_what_a_definition_names_on_each_day():
    """21 since Mar 1 and 20 until then, whatever order its earlier sets are held in."""
    definition = _put_by(
        _SAVINGS, 21, (_FEB_28, _SAVINGS, 20), (_FEB_9, _SAVINGS, None),
    )

    assert goals_of(definition) == _by_day(21, (_FEB_9, None), (_FEB_28, 20))


def test_a_change_of_goals_alone_is_no_change_of_account():
    """The two sets name one account, so who asks for its accounts sees one stretch."""
    definition = _put_by(_SAVINGS, 21, (_FEB_28, _SAVINGS, 20))

    assert accounts_of(definition) == ByDay(_to(_SAVINGS))


class TestTheSameAccount:
    """A save that leaves the money going where it went."""

    def test_from_a_day(self):
        """20 until Feb 28, and 21 from Mar 1."""
        assert _left(_put_by(_SAVINGS, 20), _names(21), starts=_MAR_1) == _by_day(
            21, (_FEB_28, 20),
        )

    def test_on_every_day(self):
        """A transfer that does not repeat has no days: what is kept of the 20 is nothing."""
        definition = _put_by(_SAVINGS, 20, (_FEB_28, _SAVINGS, 22))

        assert _left(definition, _names(21), starts=None) == _by_day(21)

    def test_none_named_any_more(self):
        """The box emptied from Mar 1: the money is then the goal's with the rest."""
        assert _left(_put_by(_SAVINGS, 20), _names(None), starts=_MAR_1) == _by_day(
            None, (_FEB_28, 20),
        )

    @pytest.mark.parametrize(("stated", "starts", "expected"), [
        # A save that says nothing of them, as a rename.
        ({}, _FEB_10, _by_day(21, (_FEB_28, 20))),
        # Other goals for now: they hold until Mar 1.
        (_names(22), _FEB_10, _by_day(21, (_FEB_9, 20), (_FEB_28, 22))),
        # Brought forward: Mar 1's then change nothing.
        (_names(21), _FEB_10, _by_day(21, (_FEB_9, 20))),
        # Its own day entered, for other goals, and for the ones from before it.
        (_names(22), _MAR_1, _by_day(22, (_FEB_28, 20))),
        (_names(20), _MAR_1, _by_day(20)),
        # Back again from Mar 15.
        (_names(20), _MAR_15, _by_day(20, (_FEB_28, 20), (_MAR_14, 21))),
    ])
    def test_beside_a_change_still_to_come(self, stated, starts, expected):
        """20 now, and 21 waits for Mar 1 (a Decision on the card)."""
        definition = _put_by(_SAVINGS, 21, (_FEB_28, _SAVINGS, 20))

        assert _left(definition, stated, starts=starts) == expected

    def test_a_day_gone_by_reaches_past_a_change_made_since(self):
        """20 until Feb 9 and 21 since.  On Mar 1 its page showed the 21: 22 from Feb 1 replaces
        both, but not the 23 waiting for Mar 15.
        """
        definition = _put_by(
            _SAVINGS, 23, (_FEB_9, _SAVINGS, 20), (_MAR_14, _SAVINGS, 21),
        )

        assert goals_left_by(definition, accounts_of(definition), {
            "to_goal_split_id": GoalsChange(22, date(2026, 2, 1), _MAR_1),
        }, of=_to(_SAVINGS)) == _by_day(23, (date(2026, 1, 31), 20), (_MAR_14, 22))

    def test_before_a_move_still_to_come(self):
        """The house fund's 30 until Feb 28, then savings: 21 from Feb 10 is from Mar 1."""
        definition = _put_by(_SAVINGS, 20, (_FEB_28, _HOUSE, 30))

        assert _left(definition, _names(21), starts=_FEB_10) == _by_day(21, (_FEB_28, 30))

    def test_a_day_on_another_account_keeps_its_own(self):
        """Into the house fund for its 30 until Feb 28: savings' 21 is no split of it."""
        definition = _put_by(_SAVINGS, 20, (_FEB_28, _HOUSE, 30))

        assert _left(definition, _names(21), starts=None) == _by_day(21, (_FEB_28, 30))


class TestAnotherAccount:
    """A save that sends the money elsewhere."""

    @pytest.mark.parametrize(("stated", "since"), [({}, None), (_names(30), 30)])
    def test_from_a_day(self, stated, since):
        """To the house fund from Mar 1: savings' 20 until then, and what is named there since."""
        left = _left(
            _put_by(_SAVINGS, 20), stated, to=_HOUSE, typed=_MAR_1, starts=_MAR_1,
        )

        assert left == _by_day(since, (_FEB_28, 20))

    @pytest.mark.parametrize(("stated", "since"), [({}, None), (_names(30), 30)])
    def test_with_no_day_typed(self, stated, since):
        """Every unpaid transfer moves, so each takes what is named there: the 20 is savings'."""
        left = _left(_put_by(_SAVINGS, 20), stated, to=_HOUSE, starts=_MAR_15)

        assert left == _by_day(since)

    def test_back_to_the_one_it_left(self):
        """It was on the house fund for 30 until Feb 28, so that stretch does not move.

        Sent back on Mar 15 with no day typed, for 31: savings' days since move and take it.
        """
        definition = _put_by(_SAVINGS, 20, (_FEB_28, _HOUSE, 30))

        assert _left(definition, _names(31), to=_HOUSE, starts=_MAR_15) == _by_day(
            31, (_FEB_28, 30),
        )

    def test_the_side_not_changed_keeps_its_goals(self):
        """Out of savings for its 20 and into the house fund for 30, then out of checking."""
        definition = TransferTemplate(
            newest_from_account_id=_SAVINGS, newest_to_account_id=_HOUSE,
            from_goal_split_id=20, to_goal_split_id=30,
        )
        accounts = moved(accounts_of(definition), _to(_HOUSE), None)

        assert goals_left_by(
            definition, accounts, {}, of=accounts.newest,
        ) == ByDay(SideGoals(None, 30))


def test_goals_of_an_account_it_was_on_before():
    """Named on one transfer due by Feb 28, they are that account's: savings' 20 stands."""
    definition = _put_by(_SAVINGS, 20, (_FEB_28, _HOUSE, 30))

    assert goals_left_by(
        definition, accounts_of(definition), {"to_goal_split_id": GoalsChange(31)},
        of=_to(_HOUSE),
    ) == _by_day(20, (_FEB_28, 31))


class TestWhatItsFormShows:
    """The goals of today, and each change still to come."""

    @staticmethod
    def _shown(definition, today):
        """What the box of the account money goes to shows on *today*, for a repeat."""
        definition.recurrence_rule = RecurrenceRule()
        return goals_shown(definition, "to_goal_split_id", today)

    @pytest.mark.parametrize(("today", "expected"), [
        (_FEB_9, GoalsShown(20, ((_FEB_10, None), (_MAR_1, 21)))),
        (_FEB_10, GoalsShown(None, ((_MAR_1, 21),))),
        (_MAR_1, GoalsShown(21, ())),
    ])
    def test_by_the_day(self, today, expected):
        """20 until Feb 9, none until Feb 28 and 21 since."""
        definition = _put_by(
            _SAVINGS, 21, (_FEB_9, _SAVINGS, 20), (_FEB_28, _SAVINGS, None),
        )

        assert self._shown(definition, today) == expected

    def test_a_move_still_to_come(self):
        """The form is open on savings, where it goes from Mar 1: that day's goals, then Mar 15's.
        """
        definition = _put_by(
            _SAVINGS, 21, (_FEB_9, _HOUSE, 30), (_FEB_28, _HOUSE, 31), (_MAR_14, _SAVINGS, 20),
        )

        assert self._shown(definition, _FEB_9) == GoalsShown(20, ((_MAR_15, 21),))

    def test_a_return_still_to_come(self):
        """It is on savings, away from Feb 10 and back from Mar 15: that day's goals alone.

        The house fund's, which change on Mar 1, are none of the box's.
        """
        definition = _put_by(
            _SAVINGS, 21, (_FEB_9, _SAVINGS, 20), (_FEB_28, _HOUSE, 30), (_MAR_14, _HOUSE, 31),
        )

        assert self._shown(definition, _FEB_9) == GoalsShown(20, ((_MAR_15, 21),))

    def test_one_that_does_not_repeat(self):
        """It has no days: the one set it names is for its one transfer."""
        definition = _put_by(_SAVINGS, 21, (_FEB_28, _SAVINGS, 20))

        assert goals_shown(definition, "to_goal_split_id", _FEB_9) == GoalsShown(21, ())


@pytest.mark.parametrize(("holds", "left_on", "expected"), [
    # It named what its definition did, so it takes what that names now.
    ((_SAVINGS, 20), _SAVINGS, 21),
    # Its owner picked these.
    ((_SAVINGS, 25), _SAVINGS, "its own"),
    # He picked none, where the definition named some.
    ((_SAVINGS, None), _SAVINGS, "its own"),
    # It goes to the definition's account, and what it named was another's.
    ((_HOUSE, 30), _SAVINGS, 21),
    # It stays where he put it, whatever it names there.
    ((_HOUSE, 30), _HOUSE, "its own"),
    ((_HOUSE, None), _HOUSE, "its own"),
])
def test_which_transfers_follow(holds, left_on, expected):
    """Its definition named 20 of savings' goals and names 21 now."""
    account_id, split_id = holds
    xfer = Transfer(
        from_account_id=_CHECKING, to_account_id=account_id, to_goal_split_id=split_id,
    )

    taken = goals_followed(
        xfer, _to(left_on), SideGoals(to_goal_split_id=20),
        DefinitionSays(_to(_SAVINGS), SideGoals(to_goal_split_id=21)),
    )

    assert taken.get("to_goal_split_id", "its own") == expected
    assert taken["from_goal_split_id"] is None
